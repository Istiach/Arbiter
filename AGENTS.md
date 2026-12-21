# ArbAI Workspace Rules

## Project Knowledge Base
- `docs/arbvantage-gitbook.md` contains the full local snapshot of the Arbvantage Academy GitBook (`https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw`).
- Reference `docs/arbvantage-gitbook.md` whenever working on Arbvantage rules, fee structures, funded account limits, or spread-trading logic.
- **Strict GitBook adherence**: Follow the `.agents/skills/arbvantage-rules/SKILL.md` skill and implement all trading strategies, formulas, and signals strictly according to `docs/arbvantage-gitbook.md`. Do not invent custom signal types, heuristics, or extra rules outside the Arbvantage GitBook unless the user explicitly asks for them.

## Weekly / On-Demand GitBook Sync
- When starting a work session in this repository, read the metadata header (first ~30 lines) of `docs/arbvantage-gitbook.md` to check `Last Checked`.
- If **7 or more days** have passed since `Last Checked` (or whenever the user explicitly asks to check or update the GitBook):
  1. Use the `browser` subagent to open `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw`, check the left sidebar for any added, renamed, or removed pages, and extract the current content of all pages.
  2. Diff the live content against `docs/arbvantage-gitbook.md`.
  3. Update `docs/arbvantage-gitbook.md` with any changed content, set `Last Checked` to today's date (`YYYY-MM-DD`), set `Next Scheduled Check` to +7 days, and append an entry to `Change Log` (recording either the specific changes or "No content changes detected").
  4. Briefly report the result to the user (highlight exact changes if any, or confirm that the GitBook is unchanged).

## Arbvantage Terminology (1:1)
- Arbvantage (platform UI incl. Roll tool) and `docs/arbvantage-gitbook.md` are the source of truth for naming, signs and deltas.
- All Arbiter UI labels must use Arbvantage naming 1:1: `Buying delta BID − BID` / `Buying delta ASK − ASK` (= Buy price − Sell price, "or lower"), `Selling delta BID − BID` / `Selling delta ASK − ASK` (= Sell price − Buy price, "or higher"), `Roll at`, `Clip`, `Hedge`, `POST`.
- Which delta Arbvantage shows (verified from live Roll tool screenshots across Acc 17, 18, 20, 21; single source of truth in `src/arbai/static/delta_rules.js`): `POST` Buy (`BUY BID`) + `Hedge` Sell — Entry / Scale-in (both Perp–Perp and Spot–Perp) and Roll SHORT = `Selling delta BID − BID` (`Sell − Buy`, `or higher`); Perp–Perp Reduce and Roll LONG (`POST` Sell `SELL ASK` + `Hedge` Buy) = `Buying delta ASK − ASK` (`Buy − Sell`, `or lower`); Spot–Perp Reduce (`POST` Sell Spot `SELL ASK` + `Hedge` Buy Perp) = `Selling delta ASK − ASK` (`Sell − Buy`, `or higher`).
- The BID/ASK side follows the POST (maker) leg: POST BUY BID → BID − BID, POST SELL ASK → ASK − ASK.
- Profit-signed values (+ = good) must be explicitly labelled `(zisk)` so they are never confused with price-signed deltas.

