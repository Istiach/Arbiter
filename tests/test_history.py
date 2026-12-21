"""Tests for JSONL cycle history logging, summarization, retention, and error capture."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from arbai.config import ConfigStore
from arbai.history import HistoryLogger, summarize_history
from arbai.models import (
    AccountStrategyConfig,
    PerpMarketQuote,
    PositionLeg,
    TradingAccount,
)
from arbai.sources.base import ArbvantageDataSource
from arbai.strategies import PerpPerpRollingStrategy
from arbai.watchdog import WatchdogService


def _make_roll_report(*, okx_price: float, updated_at: str):
    acc = TradingAccount(
        account_id="303",
        name="Test #303",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Kraken",
            symbol="BTC/USD:USD",
            quote_currency="USD",
            side="long",
            quantity=1.0,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange="Bybit",
            symbol="BTC/USDT:USDT",
            quote_currency="USDT",
            side="short",
            quantity=1.0,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.000050,
            funding_interval_hours=8.0,
        ),
    )
    markets = [
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=okx_price,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
    ]
    return PerpPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(account_id="303", slippage_bps=0.0),
        source_mode="live",
        updated_at=updated_at,
        next_refresh_at=updated_at,
    )


def _make_entry_report(*, updated_at: str):
    acc = TradingAccount(
        account_id="308",
        name="Test #308",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
    )
    markets = [
        PerpMarketQuote(
            exchange="Kraken",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60000.0,
            bid=60000.0,
            ask=60000.0,
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60040.0,
            bid=60040.0,
            ask=60040.0,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
    ]
    return PerpPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(
            account_id="308", entry_notional_usd=60000.0, slippage_bps=0.0
        ),
        source_mode="live",
        updated_at=updated_at,
        next_refresh_at=updated_at,
    )


def test_record_cycle_and_summarize_history(tmp_path: Path) -> None:
    history_dir = tmp_path / "history"
    logger = HistoryLogger(history_dir, retention_days=30)
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)

    # 1) Old record outside 24h window -> excluded from summary
    ts_old = now - timedelta(hours=30)
    rep_old = _make_roll_report(okx_price=60040.0, updated_at=ts_old.isoformat())
    logger.record_cycle(
        ts=ts_old,
        source_mode="live",
        duration_ms=400,
        accounts_count=1,
        markets_count=1,
        warnings=[],
        reports={"303": rep_old},
    )

    # 2) Clean OK cycle with Roll GO + Entry GO
    ts_1 = now - timedelta(hours=2)
    rep_go = _make_roll_report(okx_price=60040.0, updated_at=ts_1.isoformat())
    rep_entry = _make_entry_report(updated_at=ts_1.isoformat())
    logger.record_cycle(
        ts=ts_1,
        source_mode="live",
        duration_ms=500,
        accounts_count=2,
        markets_count=10,
        warnings=[],
        reports={"303": rep_go, "308": rep_entry},
    )

    # 3) Warning cycle with Roll WAIT
    ts_2 = now - timedelta(hours=1)
    rep_wait = _make_roll_report(okx_price=60005.0, updated_at=ts_2.isoformat())
    logger.record_cycle(
        ts=ts_2,
        source_mode="live",
        duration_ms=700,
        accounts_count=1,
        markets_count=10,
        warnings=["Chýba cena pre ETH"],
        reports={"303": rep_wait},
    )

    # 4) Failed cycle (error)
    ts_3 = now - timedelta(minutes=10)
    logger.record_cycle(
        ts=ts_3,
        source_mode="live",
        duration_ms=900,
        accounts_count=0,
        markets_count=0,
        warnings=["Timeout"],
        reports={},
        error="Timeout",
    )

    # Malformed line should be skipped gracefully
    today_file = history_dir / "2026-12-16.jsonl"
    with today_file.open("a", encoding="utf-8") as fh:
        fh.write("{not-valid-json\n")

    summary = summarize_history(history_dir, hours=24, now=now)
    assert summary["total_checks"] == 3
    assert summary["ok_checks"] == 1
    assert summary["warning_checks"] == 1
    assert summary["failed_checks"] == 1
    assert summary["avg_duration_ms"] == 700
    assert len(summary["go_events"]) == 2
    assert summary["go_events"][0]["account_id"] == "303"
    assert summary["go_events"][1]["account_id"] == "308"
    assert summary["go_events"][1]["report_mode"] == "entry"

    acc_303 = summary["per_account"]["303"]
    assert acc_303["checks"] == 2
    assert acc_303["go_checks"] == 1
    assert acc_303["best_net_usd"] == pytest.approx(21.99)
    assert acc_303["best_candidate"]["signal"] == "GO"
    assert summary["recent_warnings"][0]["message"] == "Timeout"
    assert summary["recent_warnings"][0]["count"] == 2


def test_history_logger_prunes_old_files(tmp_path: Path) -> None:
    history_dir = tmp_path / "history"
    history_dir.mkdir(parents=True)
    old_file = history_dir / "2026-11-01.jsonl"
    recent_file = history_dir / "2026-12-15.jsonl"
    old_file.write_text(json.dumps({"ts": "2026-11-01T00:00:00+00:00"}) + "\n", encoding="utf-8")
    recent_file.write_text(json.dumps({"ts": "2026-12-15T00:00:00+00:00"}) + "\n", encoding="utf-8")

    logger = HistoryLogger(history_dir, retention_days=30)
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
    logger.record_cycle(
        ts=now,
        source_mode="live",
        duration_ms=100,
        accounts_count=0,
        markets_count=0,
        warnings=[],
        reports={},
    )

    assert not old_file.exists()
    assert recent_file.exists()
    assert (history_dir / "2026-12-16.jsonl").exists()


class _FlakyDataSource(ArbvantageDataSource):
    source_name = "live"

    def __init__(self) -> None:
        self.calls = 0

    async def fetch_snapshot(self):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("Simulovaný pád siete")
        acc = TradingAccount(
            account_id="303",
            name="Test #303",
            equity=10000.0,
            balance=10000.0,
            open_pnl=0.0,
        )
        return [acc], [], []


def test_watchdog_catches_unexpected_exception_and_logs_history(tmp_path: Path) -> None:
    store = ConfigStore(tmp_path / "config.json")
    logger = HistoryLogger(tmp_path / "history")
    src = _FlakyDataSource()
    service = WatchdogService(
        config_store=store,
        data_source=src,
        history_logger=logger,
        defer_initial_refresh=False,
    )

    asyncio.run(service.refresh_now())
    status_after_err = service.get_status()
    assert any("Simulovaný pád siete" in w for w in status_after_err["warnings"])

    asyncio.run(service.refresh_now())
    status_after_ok = service.get_status()
    assert status_after_ok["warnings"] == []
    assert len(status_after_ok["accounts"]) == 1

    summary = summarize_history(tmp_path / "history", hours=24)
    assert summary["total_checks"] == 2
    assert summary["failed_checks"] == 1
    assert summary["ok_checks"] == 1
    assert any("Simulovaný pád siete" in w["message"] for w in summary["recent_warnings"])


def test_history_tracks_scale_in_and_reduce_go_and_best(tmp_path: Path) -> None:
    history_dir = tmp_path / "history"
    logger = HistoryLogger(history_dir, retention_days=30)
    now = datetime(2026, 12, 17, 9, 0, 0, tzinfo=timezone.utc)

    def _eval(short_bid: float, ts: datetime):
        acc = TradingAccount(
            account_id="308",
            name="Test #308",
            equity=10000.0,
            balance=10000.0,
            open_pnl=0.0,
            long_leg=PositionLeg(
                exchange="Kraken",
                symbol="BTC/USD:USD",
                quote_currency="USD",
                side="long",
                quantity=1.0,
                entry_price=60000.0,
                current_price=60000.5,
                bid=60000.0,
                ask=60001.0,
                funding_rate=0.0,
                funding_interval_hours=8.0,
            ),
            short_leg=PositionLeg(
                exchange="Bybit",
                symbol="BTC/USDT:USDT",
                quote_currency="USDT",
                side="short",
                quantity=1.0,
                entry_price=60050.0,
                current_price=short_bid,
                bid=short_bid,
                ask=short_bid + 1.0,
                funding_rate=0.000100,
                funding_interval_hours=8.0,
            ),
        )
        markets = [
            PerpMarketQuote(
                exchange="OKX",
                symbol="BTC/USDT:USDT",
                base_asset="BTC",
                quote_currency="USDT",
                price=short_bid,
                bid=short_bid,
                ask=short_bid + 1.0,
                funding_rate=0.000050,
                funding_interval_hours=8.0,
            )
        ]
        return PerpPerpRollingStrategy().evaluate(
            acc,
            markets,
            AccountStrategyConfig(
                account_id="308",
                maker_fee_rate=0.0,
                taker_fee_rate=0.0003,
                slippage_bps=0.0,
                scale_size_unit="coin",
                scale_in_size=0.5,
                reduce_size=0.5,
            ),
            source_mode="live",
            updated_at=ts.isoformat(),
            next_refresh_at=ts.isoformat(),
        )

    # Cycle 1: narrowed spread -> Reduce GO (+1.99 after entry+exit 0.03% Maker-Taker fees), Scale-in WAIT (-4.00)
    ts_1 = now - timedelta(minutes=20)
    logger.record_cycle(
        ts=ts_1,
        source_mode="live",
        duration_ms=300,
        accounts_count=1,
        markets_count=1,
        warnings=[],
        reports={"308": _eval(60010.0, ts_1)},
    )

    # Cycle 2: widened spread -> Scale-in GO (+20.99), Reduce WAIT (-4.50)
    ts_2 = now - timedelta(minutes=10)
    log_path = logger.record_cycle(
        ts=ts_2,
        source_mode="live",
        duration_ms=350,
        accounts_count=1,
        markets_count=1,
        warnings=[],
        reports={"308": _eval(60060.0, ts_2)},
    )
    assert log_path is not None

    # Append a legacy record without scale_in/reduce keys to verify compatibility
    legacy_line = json.dumps(
        {
            "ts": (now - timedelta(minutes=30)).isoformat(),
            "source_mode": "live",
            "duration_ms": 200,
            "accounts_count": 1,
            "markets_count": 1,
            "warnings": [],
            "error": None,
            "accounts": [
                {
                    "account_id": "308",
                    "name": "Test #308",
                    "strategy": "perp-perp-rolling",
                    "report_mode": "roll",
                    "equity": 10000.0,
                    "open_pnl": 0.0,
                    "combined_funding_8h_usd": 3.0,
                    "top_signal": "WAIT",
                    "go_count": 0,
                    "top_candidates": [],
                }
            ],
        }
    )
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(legacy_line + "\n")

    summary = summarize_history(history_dir, hours=24, now=now)
    assert summary["total_checks"] == 3
    assert len(summary["scale_in_go_events"]) == 1
    assert summary["scale_in_go_events"][0]["account_id"] == "308"
    assert summary["scale_in_go_events"][0]["net_usd"] == pytest.approx(20.99, abs=0.02)

    assert len(summary["reduce_go_events"]) == 1
    assert summary["reduce_go_events"][0]["account_id"] == "308"
    assert summary["reduce_go_events"][0]["net_usd"] == pytest.approx(1.99, abs=0.02)

    acc_308 = summary["per_account"]["308"]
    assert acc_308["scale_in_go_checks"] == 1
    assert acc_308["reduce_go_checks"] == 1
    assert acc_308["best_scale_in"]["signal"] == "GO"
    assert acc_308["best_scale_in"]["current_spread_per_unit"] == pytest.approx(-60.0)
    assert acc_308["best_reduce"]["signal"] == "GO"
    assert acc_308["best_reduce"]["opening_spread_per_unit"] == pytest.approx(-50.0)
    assert acc_308["best_reduce"]["current_spread_per_unit"] == pytest.approx(-10.0)
