"""Lightweight JSONL cycle history logger and diagnostic summarizer for ArbAI."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from arbai.models import PositionActionEvaluation, PositionLeg, WatchdogReport

_DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl$")


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_leg(leg: PositionLeg | None) -> str | None:
    if leg is None:
        return None
    rate_pct = leg.funding_rate * 100.0
    return f"{leg.exchange} {leg.symbol} @ {leg.current_price:.2f} ({rate_pct:+.4f}%)"


def _serialize_position_action(
    action: PositionActionEvaluation | None,
) -> dict[str, Any] | None:
    if action is None:
        return None
    return {
        "signal": action.signal,
        "action_type": action.action_type,
        "execution_mode": action.execution_mode,
        "base_asset": action.base_asset,
        "delta_qty": action.delta_qty,
        "gross_usd": action.gross_usd,
        "net_usd": action.net_usd,
        "delta_funding_8h_usd": action.delta_funding_8h_usd,
        "opening_spread_per_unit": action.opening_spread_per_unit,
        "current_spread_per_unit": action.current_spread_per_unit,
        "exceeds_capacity": action.exceeds_capacity,
        "reason": action.reason,
    }


def _serialize_account_report(report: WatchdogReport) -> dict[str, Any]:
    acc = report.account
    if report.report_mode == "entry":
        candidates = [
            {
                "signal": o.signal,
                "action": f"entry: {o.long_exchange} + {o.short_exchange} ({o.base_asset})",
                "gross_gap_usd": o.gross_gap_usd,
                "net_usd": o.net_entry_maker_taker_usd,
                "funding_8h_usd": o.combined_funding_8h_usd,
                "reason": o.reason,
            }
            for o in report.entry_opportunities[:3]
        ]
    else:
        candidates = [
            {
                "signal": o.signal,
                "action": f"{o.leg_to_roll}: {o.close_exchange} -> {o.open_exchange} ({o.open_symbol})",
                "gross_gap_usd": o.gross_gap_usd,
                "net_usd": o.net_profit_maker_taker_usd,
                "funding_delta_8h_usd": o.funding_delta_8h_usd,
                "funding_improves": o.funding_improves,
                "reason": o.reason,
            }
            for o in report.top_opportunities[:3]
        ]

    go_count = sum(1 for c in candidates if c["signal"] == "GO")
    top_signal = "GO" if go_count > 0 else "WAIT"
    return {
        "account_id": acc.account_id,
        "name": acc.name,
        "strategy": report.config.strategy,
        "report_mode": report.report_mode,
        "equity": acc.equity,
        "open_pnl": acc.open_pnl,
        "combined_funding_8h_usd": report.current_combined_funding_8h_usd,
        "long_leg": _format_leg(acc.long_leg),
        "short_leg": _format_leg(acc.short_leg),
        "top_signal": top_signal,
        "go_count": go_count,
        "top_candidates": candidates,
        "scale_in": _serialize_position_action(report.scale_in),
        "reduce": _serialize_position_action(report.reduce),
    }


class HistoryLogger:
    """Appends one compact JSONL line per Watchdog refresh cycle and prunes old logs."""

    def __init__(
        self,
        history_dir: Path | str = Path("data/history"),
        *,
        retention_days: int = 30,
    ) -> None:
        self.history_dir = Path(history_dir)
        self.retention_days = max(1, int(retention_days))
        self._last_pruned_date: str | None = None

    def record_cycle(
        self,
        *,
        ts: datetime,
        source_mode: str,
        duration_ms: int,
        accounts_count: int,
        markets_count: int,
        warnings: list[str],
        reports: dict[str, WatchdogReport],
        error: str | None = None,
    ) -> Path | None:
        """Writes one cycle record to YYYY-MM-DD.jsonl; never raises on I/O errors."""
        try:
            utc_ts = _to_utc(ts)
            day_str = utc_ts.strftime("%Y-%m-%d")
            self.history_dir.mkdir(parents=True, exist_ok=True)
            log_path = self.history_dir / f"{day_str}.jsonl"

            record = {
                "ts": utc_ts.isoformat(),
                "source_mode": source_mode,
                "duration_ms": int(duration_ms),
                "accounts_count": int(accounts_count),
                "markets_count": int(markets_count),
                "warnings": list(warnings),
                "error": error,
                "accounts": [
                    _serialize_account_report(rep) for rep in reports.values()
                ],
            }
            line = json.dumps(record, ensure_ascii=False) + "\n"
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)

            if self._last_pruned_date != day_str:
                self._prune_old_files(utc_ts)
                self._last_pruned_date = day_str
            return log_path
        except Exception:
            return None

    def _prune_old_files(self, now_utc: datetime) -> None:
        cutoff_date = (_to_utc(now_utc) - timedelta(days=self.retention_days)).date()
        if not self.history_dir.exists():
            return
        for path in self.history_dir.iterdir():
            if not path.is_file():
                continue
            match = _DATE_FILE_RE.match(path.name)
            if not match:
                continue
            try:
                file_date = datetime.strptime(match.group(1), "%Y-%m-%d").date()
            except ValueError:
                continue
            if file_date < cutoff_date:
                try:
                    path.unlink()
                except OSError:
                    pass


def _parse_ts(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return _to_utc(datetime.fromisoformat(raw))
    except ValueError:
        return None


def _candidate_rank_tuple(cand: dict[str, Any]) -> tuple[int, float, float]:
    is_go = 0 if cand.get("signal") == "GO" else 1
    net_usd = float(cand.get("net_usd") or 0.0)
    funding_val = float(
        cand.get("funding_delta_8h_usd")
        if "funding_delta_8h_usd" in cand
        else cand.get("funding_8h_usd") or 0.0
    )
    return (is_go, -net_usd, -funding_val)


def _action_rank_tuple(snap: dict[str, Any]) -> tuple[int, float, float]:
    is_go = 0 if snap.get("signal") == "GO" else 1
    net_usd = float(snap.get("net_usd") or 0.0)
    delta_f = float(snap.get("delta_funding_8h_usd") or 0.0)
    return (is_go, -net_usd, -delta_f)


def summarize_history(
    history_dir: Path | str,
    *,
    hours: float = 24.0,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Aggregates cycle health, GO events, warnings, and per-account stats over a window."""
    dir_path = Path(history_dir)
    utc_now = _to_utc(now or datetime.now(timezone.utc))
    cutoff = utc_now - timedelta(hours=hours)
    start_date = cutoff.date() - timedelta(days=1)
    end_date = utc_now.date() + timedelta(days=1)

    records: list[tuple[datetime, dict[str, Any]]] = []
    if dir_path.exists():
        for path in sorted(dir_path.iterdir()):
            if not path.is_file():
                continue
            match = _DATE_FILE_RE.match(path.name)
            if not match:
                continue
            try:
                file_date = datetime.strptime(match.group(1), "%Y-%m-%d").date()
            except ValueError:
                continue
            if file_date < start_date or file_date > end_date:
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rec_ts = _parse_ts(rec.get("ts"))
                if rec_ts is None or rec_ts < cutoff or rec_ts > utc_now + timedelta(minutes=1):
                    continue
                records.append((rec_ts, rec))

    records.sort(key=lambda item: item[0])

    total_checks = len(records)
    ok_checks = 0
    warning_checks = 0
    failed_checks = 0
    duration_sum = 0
    go_events: list[dict[str, Any]] = []
    scale_in_go_events: list[dict[str, Any]] = []
    reduce_go_events: list[dict[str, Any]] = []
    warning_stats: dict[str, dict[str, Any]] = {}
    per_account: dict[str, dict[str, Any]] = {}

    for rec_ts, rec in records:
        ts_str = rec.get("ts") or rec_ts.isoformat()
        duration_sum += int(rec.get("duration_ms") or 0)
        error = rec.get("error")
        warnings = [str(w) for w in (rec.get("warnings") or []) if w]
        accounts_count = int(rec.get("accounts_count") or 0)

        if error or accounts_count == 0:
            failed_checks += 1
        elif warnings:
            warning_checks += 1
        else:
            ok_checks += 1

        messages_to_track = ([str(error)] if error else []) + warnings
        for msg in messages_to_track:
            entry = warning_stats.setdefault(
                msg, {"message": msg, "count": 0, "last_ts": ts_str}
            )
            entry["count"] += 1
            entry["last_ts"] = ts_str

        for acc in rec.get("accounts") or []:
            acc_id = str(acc.get("account_id") or "")
            if not acc_id:
                continue
            acc_summary = per_account.setdefault(
                acc_id,
                {
                    "name": acc.get("name") or acc_id,
                    "strategy": acc.get("strategy") or "",
                    "checks": 0,
                    "go_checks": 0,
                    "best_net_usd": None,
                    "best_candidate": None,
                    "max_gross_gap_usd": None,
                    "min_combined_funding_8h_usd": None,
                    "max_combined_funding_8h_usd": None,
                    "scale_in_go_checks": 0,
                    "best_scale_in": None,
                    "reduce_go_checks": 0,
                    "best_reduce": None,
                },
            )
            acc_summary["name"] = acc.get("name") or acc_summary["name"]
            acc_summary["strategy"] = acc.get("strategy") or acc_summary["strategy"]
            acc_summary["checks"] += 1
            if int(acc.get("go_count") or 0) > 0 or acc.get("top_signal") == "GO":
                acc_summary["go_checks"] += 1

            comb_funding = acc.get("combined_funding_8h_usd")
            if comb_funding is not None:
                cf = float(comb_funding)
                if (
                    acc_summary["min_combined_funding_8h_usd"] is None
                    or cf < acc_summary["min_combined_funding_8h_usd"]
                ):
                    acc_summary["min_combined_funding_8h_usd"] = cf
                if (
                    acc_summary["max_combined_funding_8h_usd"] is None
                    or cf > acc_summary["max_combined_funding_8h_usd"]
                ):
                    acc_summary["max_combined_funding_8h_usd"] = cf

            for cand in acc.get("top_candidates") or []:
                gross_gap = float(cand.get("gross_gap_usd") or 0.0)
                net_usd = float(cand.get("net_usd") or 0.0)
                if (
                    acc_summary["max_gross_gap_usd"] is None
                    or gross_gap > acc_summary["max_gross_gap_usd"]
                ):
                    acc_summary["max_gross_gap_usd"] = gross_gap

                if acc_summary["best_net_usd"] is None or net_usd > acc_summary["best_net_usd"]:
                    acc_summary["best_net_usd"] = net_usd

                cand_snapshot = {
                    "ts": ts_str,
                    "signal": cand.get("signal"),
                    "action": cand.get("action"),
                    "gross_gap_usd": gross_gap,
                    "net_usd": net_usd,
                    "reason": cand.get("reason") or "",
                }
                if "funding_delta_8h_usd" in cand:
                    cand_snapshot["funding_delta_8h_usd"] = cand["funding_delta_8h_usd"]
                if "funding_8h_usd" in cand:
                    cand_snapshot["funding_8h_usd"] = cand["funding_8h_usd"]

                prev_best = acc_summary["best_candidate"]
                if prev_best is None or _candidate_rank_tuple(cand_snapshot) < _candidate_rank_tuple(
                    prev_best
                ):
                    acc_summary["best_candidate"] = cand_snapshot

                if cand.get("signal") == "GO":
                    ev = {
                        "ts": ts_str,
                        "account_id": acc_id,
                        "strategy": acc.get("strategy") or "",
                        "report_mode": acc.get("report_mode") or "roll",
                        "action": cand.get("action"),
                        "gross_gap_usd": gross_gap,
                        "net_usd": net_usd,
                        "reason": cand.get("reason") or "",
                    }
                    if "funding_delta_8h_usd" in cand:
                        ev["funding_delta_8h_usd"] = cand["funding_delta_8h_usd"]
                    if "funding_8h_usd" in cand:
                        ev["funding_8h_usd"] = cand["funding_8h_usd"]
                    go_events.append(ev)

            for field_name, best_key, go_count_key, events_list in (
                ("scale_in", "best_scale_in", "scale_in_go_checks", scale_in_go_events),
                ("reduce", "best_reduce", "reduce_go_checks", reduce_go_events),
            ):
                act = acc.get(field_name)
                if not isinstance(act, dict):
                    continue
                act_snap = {
                    "ts": ts_str,
                    "signal": act.get("signal"),
                    "action_type": act.get("action_type") or field_name,
                    "execution_mode": act.get("execution_mode"),
                    "base_asset": act.get("base_asset"),
                    "delta_qty": float(act.get("delta_qty") or 0.0),
                    "gross_usd": float(act.get("gross_usd") or 0.0),
                    "net_usd": float(act.get("net_usd") or 0.0),
                    "delta_funding_8h_usd": float(act.get("delta_funding_8h_usd") or 0.0),
                    "opening_spread_per_unit": act.get("opening_spread_per_unit"),
                    "current_spread_per_unit": act.get("current_spread_per_unit"),
                    "exceeds_capacity": bool(act.get("exceeds_capacity")),
                    "reason": act.get("reason") or "",
                }
                prev_best_act = acc_summary[best_key]
                if prev_best_act is None or _action_rank_tuple(act_snap) < _action_rank_tuple(
                    prev_best_act
                ):
                    acc_summary[best_key] = act_snap

                if act_snap.get("signal") == "GO":
                    acc_summary[go_count_key] += 1
                    events_list.append(
                        {
                            "ts": ts_str,
                            "account_id": acc_id,
                            "strategy": acc.get("strategy") or "",
                            **{k: v for k, v in act_snap.items() if k != "ts"},
                        }
                    )

    recent_warnings = sorted(
        warning_stats.values(),
        key=lambda item: (-int(item["count"]), str(item["last_ts"])),
    )

    return {
        "hours": hours,
        "total_checks": total_checks,
        "ok_checks": ok_checks,
        "warning_checks": warning_checks,
        "failed_checks": failed_checks,
        "avg_duration_ms": round(duration_sum / total_checks) if total_checks else 0,
        "first_ts": records[0][1].get("ts") if records else None,
        "last_ts": records[-1][1].get("ts") if records else None,
        "go_events": go_events,
        "scale_in_go_events": scale_in_go_events,
        "reduce_go_events": reduce_go_events,
        "recent_warnings": recent_warnings,
        "per_account": per_account,
    }
