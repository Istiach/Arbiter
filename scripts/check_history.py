"""Prints a concise Slovak diagnostic summary of ArbAI Watchdog history logs."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from arbai.history import summarize_history


def _fmt_funding(cand: dict) -> str:
    if "funding_delta_8h_usd" in cand:
        return f"delta {float(cand['funding_delta_8h_usd']):+.2f}$/8h"
    if "funding_8h_usd" in cand:
        return f"funding {float(cand['funding_8h_usd']):+.2f}$/8h"
    return ""


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Zobrazí diagnostické zhrnutie histórie checkov ArbAI Strážneho psa."
    )
    parser.add_argument(
        "--hours",
        type=float,
        default=24.0,
        help="Časové okno v hodinách (predvolene 24).",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=Path("data/history"),
        help="Adresár s JSONL súbormi histórie (predvolene data/history).",
    )
    args = parser.parse_args()

    summary = summarize_history(args.dir, hours=args.hours)
    hours_label = f"{args.hours:g}"

    print(f"=== ArbAI História (posledných {hours_label}h) ===")
    if summary["total_checks"] == 0:
        print(f"Zatiaľ nie sú žiadne záznamy v `{args.dir}` za posledných {hours_label}h.")
        return

    print(
        f"Checky: {summary['total_checks']} spolu | "
        f"OK: {summary['ok_checks']} | "
        f"Varovania: {summary['warning_checks']} | "
        f"Chyby: {summary['failed_checks']} | "
        f"Priemer: {summary['avg_duration_ms']} ms"
    )
    print(f"Rozsah (UTC): {summary['first_ts']} -> {summary['last_ts']}")

    print("\n--- GO signály ---")
    go_events = summary["go_events"]
    scale_in_events = summary.get("scale_in_go_events") or []
    reduce_events = summary.get("reduce_go_events") or []
    if not go_events and not scale_in_events and not reduce_events:
        print(f"Žiadny GO signál za posledných {hours_label}h.")
    else:
        for ev in go_events:
            f_str = _fmt_funding(ev)
            print(
                f"[{ev['ts']}] účet {ev['account_id']} ({ev['strategy']}) | "
                f"{ev['action']} | gap {ev['gross_gap_usd']:+.2f}$ | "
                f"čistý {ev['net_usd']:+.2f}$ | {f_str}"
            )
        for label, events in (
            ("NAVÝŠENIE", scale_in_events),
            ("REDUKCIA", reduce_events),
        ):
            for ev in events:
                qty = float(ev.get("delta_qty") or 0.0)
                asset = ev.get("base_asset") or ""
                print(
                    f"[{ev['ts']}] účet {ev['account_id']} | {label} ({qty:g} {asset}) | "
                    f"čistý {float(ev['net_usd']):+.2f}$ | "
                    f"delta {float(ev['delta_funding_8h_usd']):+.2f}$/8h"
                )

    print("\n--- Prehľad podľa účtu ---")
    for acc_id, acc in summary["per_account"].items():
        min_f = acc["min_combined_funding_8h_usd"]
        max_f = acc["max_combined_funding_8h_usd"]
        f_range = (
            f"{min_f:+.2f}$ .. {max_f:+.2f}$/8h"
            if min_f is not None and max_f is not None
            else "--"
        )
        print(
            f"Účet {acc_id} ({acc['name']} · {acc['strategy']}): "
            f"{acc['checks']} checkov, GO checkov: {acc['go_checks']}, "
            f"8h funding: {f_range}"
        )
        best = acc["best_candidate"]
        if best:
            f_str = _fmt_funding(best)
            print(
                f"  Najbližší kandidát: [{best['signal']}] {best['action']} @ {best['ts']} | "
                f"gap {best['gross_gap_usd']:+.2f}$ | čistý {best['net_usd']:+.2f}$ | {f_str}"
            )
            if best.get("reason"):
                print(f"  Dôvod: {best['reason']}")

        for label, best_key, go_key in (
            ("Navýšenie", "best_scale_in", "scale_in_go_checks"),
            ("Redukcia", "best_reduce", "reduce_go_checks"),
        ):
            best_act = acc.get(best_key)
            if not best_act:
                continue
            sig = best_act.get("signal") or "WAIT"
            if (
                best_key == "best_scale_in"
                and best_act.get("exceeds_capacity")
                and float(best_act.get("delta_funding_8h_usd") or 0) > 0
                and float(best_act.get("net_usd") or 0) > 0
            ):
                sig = "BLOCKED"
            op = best_act.get("opening_spread_per_unit")
            cur = best_act.get("current_spread_per_unit")
            spread_txt = (
                f"spread {float(op):+.2f}->{float(cur):+.2f}$"
                if op is not None and cur is not None
                else f"spread {float(cur):+.2f}$"
                if cur is not None
                else ""
            )
            print(
                f"  {label}: [{sig}] {float(best_act.get('delta_qty') or 0):g} {best_act.get('base_asset') or ''} "
                f"@ {best_act['ts']} | {spread_txt} | čistý {float(best_act['net_usd']):+.2f}$ | "
                f"delta {float(best_act['delta_funding_8h_usd']):+.2f}$/8h (GO: {acc.get(go_key, 0)}x)"
            )

    if summary["recent_warnings"]:
        print("\n--- Varovania a chyby ---")
        for w in summary["recent_warnings"]:
            print(f"[{w['count']}x] (naposledy {w['last_ts']}) {w['message']}")


if __name__ == "__main__":
    main()
