"""Background watchdog service managing refresh cycles and strategy evaluation."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from arbai.config import ConfigStore
from arbai.history import HistoryLogger
from arbai.models import (
    AccountStrategyConfig,
    PerpMarketQuote,
    TradingAccount,
    WatchdogReport,
)
from arbai.sources import ArbvantageDataSource, McpDataSource, PlaywrightDataSource
from arbai.strategies import STRATEGY_LABELS, get_strategy
from arbai.strategies.base import collect_available_coins


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class WatchdogService:
    """Periodically polls Arbvantage and evaluates account strategies."""

    def __init__(
        self,
        config_store: ConfigStore | None = None,
        data_source: ArbvantageDataSource | None = None,
        history_logger: HistoryLogger | None = None,
        mcp_source: McpDataSource | None = None,
        *,
        defer_initial_refresh: bool = True,
    ) -> None:
        self.config_store = config_store or ConfigStore()
        self._custom_source = data_source
        self._playwright_source = PlaywrightDataSource()
        self._mcp_source = mcp_source or McpDataSource()
        self.mcp_source = self._mcp_source
        if data_source is not None:
            self.data_source = data_source
        else:
            self.data_source = self._select_managed_source(
                self.config_store.config.data_source
            )
        self.history_logger = history_logger or HistoryLogger()
        self.defer_initial_refresh = defer_initial_refresh

        self._lock = asyncio.Lock()
        self._wake_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._is_loading = False

        self._accounts: list[TradingAccount] = []
        self._markets: list[PerpMarketQuote] = []
        self._warnings: list[str] = []
        self._last_updated: datetime | None = None
        self._next_refresh_at: datetime | None = None
        self._reports: dict[str, WatchdogReport] = {}

    async def start(self) -> None:
        """Performs initial refresh and starts the background polling loop."""
        self._running = True
        if self.defer_initial_refresh:
            self._is_loading = True
        else:
            await self.refresh_now()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(
                self._loop(initial_refresh=self.defer_initial_refresh),
                name="arbai-watchdog-loop",
            )

    async def stop(self) -> None:
        """Stops the background polling loop."""
        self._running = False
        self._wake_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self, *, initial_refresh: bool = False) -> None:
        if initial_refresh and self._running:
            await self.refresh_now()
        while self._running:
            interval = self.config_store.config.refresh_interval_sec
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
            if not self._running:
                break
            await self.refresh_now()

    async def refresh_now(self) -> None:
        """Fetches fresh data from the data source and recomputes reports."""
        async with self._lock:
            self._is_loading = True
            started = time.perf_counter()
            try:
                try:
                    accounts, markets, warnings = await self.data_source.fetch_snapshot()
                except Exception as exc:
                    now = _utc_now()
                    next_at = now + timedelta(
                        seconds=self.config_store.config.refresh_interval_sec
                    )
                    error_msg = f"Neočakávaná chyba pri obnove dát: {exc}"
                    self._warnings = [error_msg]
                    self._last_updated = now
                    self._next_refresh_at = next_at
                    duration_ms = int((time.perf_counter() - started) * 1000)
                    self.history_logger.record_cycle(
                        ts=now,
                        source_mode=self.data_source.source_name,
                        duration_ms=duration_ms,
                        accounts_count=0,
                        markets_count=0,
                        warnings=self._warnings,
                        reports={},
                        error=error_msg,
                    )
                    return

                now = _utc_now()
                next_at = now + timedelta(
                    seconds=self.config_store.config.refresh_interval_sec
                )
                self._accounts = accounts
                self._markets = markets
                self._warnings = warnings
                self._last_updated = now
                self._next_refresh_at = next_at
                self.config_store.ensure_accounts([a.account_id for a in accounts])
                self._recompute_reports()
                duration_ms = int((time.perf_counter() - started) * 1000)
                self.history_logger.record_cycle(
                    ts=now,
                    source_mode=self.data_source.source_name,
                    duration_ms=duration_ms,
                    accounts_count=len(accounts),
                    markets_count=len(markets),
                    warnings=warnings,
                    reports=self._reports,
                )
            finally:
                self._is_loading = False

    def _recompute_reports(self) -> None:
        updated_str = (
            self._last_updated.isoformat() if self._last_updated else _utc_now().isoformat()
        )
        next_str = (
            self._next_refresh_at.isoformat()
            if self._next_refresh_at
            else (
                _utc_now()
                + timedelta(seconds=self.config_store.config.refresh_interval_sec)
            ).isoformat()
        )
        stale_markets = sorted(
            {
                f"{m.exchange.strip().lower()}|{m.symbol.strip().lower()}"
                for m in self._markets
                if m.is_stale
            }
        )
        new_reports: dict[str, WatchdogReport] = {}
        for account in self._accounts:
            acc_cfg = self.config_store.get_account_config(account.account_id)
            strategy = get_strategy(acc_cfg.strategy)
            report = strategy.evaluate(
                account=account,
                markets=self._markets,
                config=acc_cfg,
                source_mode=self.data_source.source_name,
                updated_at=updated_str,
                next_refresh_at=next_str,
                warnings=self._warnings,
            )
            report = report.model_copy(update={"stale_markets": stale_markets})
            new_reports[account.account_id] = report
        self._reports = new_reports

    def get_status(self) -> dict[str, Any]:
        """Returns global watchdog status and discovered account summaries."""
        cfg = self.config_store.config
        account_summaries = []
        for account in self._accounts:
            report = self._reports.get(account.account_id)
            acc_cfg = self.config_store.get_account_config(account.account_id)
            if report and report.report_mode == "entry":
                top_signal = (
                    report.entry_opportunities[0].signal
                    if report.entry_opportunities
                    else "WAIT"
                )
            elif report and report.any_pair_has_go:
                top_signal = "GO"
            elif report and report.top_opportunities:
                top_signal = report.top_opportunities[0].signal
            else:
                top_signal = "WAIT"

            has_multi_pairs = bool(report and len(report.available_pairs) > 1)
            account_summaries.append(
                {
                    "account_id": account.account_id,
                    "name": account.name,
                    "strategy": acc_cfg.strategy,
                    "report_mode": report.report_mode if report else "roll",
                    "entry_coin": acc_cfg.entry_coin,
                    "equity": account.equity,
                    "open_pnl": account.open_pnl,
                    "top_signal": top_signal,
                    "combined_funding_8h_usd": (
                        report.account_total_funding_8h_usd
                        if has_multi_pairs and report
                        else (report.current_combined_funding_8h_usd if report else 0.0)
                    ),
                    "has_hedge": bool(
                        (account.long_leg and account.short_leg)
                        or (report and report.available_pairs)
                    ),
                }
            )
        return {
            "source_mode": self.data_source.source_name,
            "data_source": cfg.data_source,
            "mcp_auth": self.mcp_source.get_auth_status(),
            "refresh_interval_sec": cfg.refresh_interval_sec,
            "audio_alerts_enabled": cfg.audio_alerts_enabled,
            "is_loading": self._is_loading,
            "last_updated": (
                self._last_updated.isoformat() if self._last_updated else None
            ),
            "next_refresh_at": (
                self._next_refresh_at.isoformat() if self._next_refresh_at else None
            ),
            "available_strategies": [
                {"id": k, "label": v} for k, v in STRATEGY_LABELS.items()
            ],
            "available_coins": collect_available_coins(self._markets),
            "accounts": account_summaries,
            "warnings": self._warnings,
        }

    def get_report(self, account_id: str) -> WatchdogReport:
        """Returns the latest WatchdogReport for the given account_id."""
        if account_id not in self._reports:
            raise KeyError(f"Unknown account_id: {account_id}")
        return self._reports[account_id]

    async def update_account_config(
        self, account_id: str, new_cfg: AccountStrategyConfig
    ) -> WatchdogReport:
        """Updates account strategy config and recomputes its report immediately."""
        async with self._lock:
            self.config_store.update_account_config(account_id, new_cfg)
            self._recompute_reports()
        return self.get_report(account_id)

    def _select_managed_source(
        self, data_source: Literal["playwright", "mcp"]
    ) -> ArbvantageDataSource:
        if data_source == "mcp":
            return self._mcp_source
        return self._playwright_source

    async def update_global_settings(
        self,
        *,
        data_source: Literal["playwright", "mcp"] | None = None,
        refresh_interval_sec: int | None = None,
        audio_alerts_enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Updates global settings and wakes the refresh loop."""
        self.config_store.update_global(
            data_source=data_source,
            refresh_interval_sec=refresh_interval_sec,
            audio_alerts_enabled=audio_alerts_enabled,
        )
        async with self._lock:
            if self._custom_source is None and data_source is not None:
                self.data_source = self._select_managed_source(data_source)
            if self._last_updated is not None:
                self._next_refresh_at = self._last_updated + timedelta(
                    seconds=self.config_store.config.refresh_interval_sec
                )
            self._recompute_reports()
        self._wake_event.set()
        return self.get_status()
