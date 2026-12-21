---
name: arbvantage-rules
description: >-
  Use whenever implementing, modifying, reviewing, or explaining any Arbvantage
  trading strategy, formula, signal, or account rule in ArbAI. Enforces strict
  adherence to docs/arbvantage-gitbook.md with zero invented signals or custom
  heuristics.
---

# Arbvantage Rules (Strict GitBook Adherence)

All trading logic in ArbAI must follow [docs/arbvantage-gitbook.md](../../../docs/arbvantage-gitbook.md) strictly. Never invent custom rules, extra signal modes, or ad-hoc heuristics outside the Arbvantage Academy GitBook.

## Non-Negotiable Rules

1. **Zero Invention**: Implement only strategies, formulas, fees, and signals explicitly defined in `docs/arbvantage-gitbook.md`. Do **not** add custom signal types (such as `DEFENSIVE`), unofficial overrides, or extra heuristics unless the user explicitly asks for and confirms them.
2. **Ask Before Deviating**: If a requirement or edge case is not covered by `docs/arbvantage-gitbook.md`, explain the gap and ask the user for confirmation before coding.
3. **Deterministic Math Only**: Every price gap, fee, funding conversion, and net profit calculation must be deterministic Python covered by unit tests matching the GitBook's worked examples.

## Mandatory Procedure Before Any Strategy Change

1. Read the relevant lesson(s) in `docs/arbvantage-gitbook.md` (Lessons `01`–`06` and `Spread trading quick reference`).
2. Verify every formula and rule directly against the GitBook:
   - **Fees (Academy defaults)**: `0%` maker, `0.03%` taker.
   - **Funding direction & normalization**: Positive rate → longs pay shorts; negative rate → shorts pay longs. Normalize all intervals (`1h`, `4h`, `8h`) to a common 8h basis (`rate * (8 / interval_hours)`).
   - **Roll condition (Lessons 05 & 06)**: Signal **`GO`** only when funding improves **and** the executable price gap covers fees and slippage (meets the configured net profit target). Otherwise **`WAIT`**.
   - **Contract matching**: Confirm same underlying asset and contract family (never mix `linear` and `inverse` contracts when rolling).
   - **Strategy boundaries**:
     - *05 · Spot-perp rolling*: Fixed spot long (`0%` funding); roll only the short perp leg.
     - *06 · Perp-perp rolling*: Both long and short perp legs can roll independently between exchanges.
3. Confirm the UI and API expose only signals and metrics grounded in the GitBook (no invented status badges or undocumented modes).

## Verification

1. Run `.venv\Scripts\pytest.exe -v tests` and confirm all unit tests (including worked examples from `docs/arbvantage-gitbook.md`) pass.
2. Review the diff to confirm no undocumented signal types, custom heuristics, or deviations from `docs/arbvantage-gitbook.md` were introduced.
