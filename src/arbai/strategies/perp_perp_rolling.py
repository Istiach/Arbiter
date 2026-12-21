"""Deterministic Perp-Perp Rolling strategy evaluator (GitBook Lesson 06)."""

from __future__ import annotations

import hashlib
from typing import Literal

from arbai.models import (
    AccountStrategyConfig,
    EntryOpportunity,
    HedgePairSummary,
    MarketScannerRow,
    PerpMarketQuote,
    PositionLeg,
    RollOpportunity,
    TradingAccount,
    WatchdogReport,
)
from arbai.strategies.base import (
    BaseStrategy,
    build_entry_market_rows,
    check_account_hedge_warnings,
    collect_available_coins,
    compute_account_total_funding_8h,
    compute_capacity,
    contracts_for_qty,
    discover_compatible_pairs,
    entry_alert_fingerprint,
    entry_sort_key,
    evaluate_entry_pair,
    evaluate_reduce,
    evaluate_scale_in,
    extract_base_asset,
    get_account_positions,
    leg_notional_usd,
    normalize_rate_to_8h,
    pair_cycle_pnl_share,
    pair_family_group,
    pair_id_for,
    pair_matched_size,
    resolve_entry_coin,
)

_SIGNAL_PRIORITY = {"GO": 0, "WAIT": 1}


def _same_contract(leg: PositionLeg, quote: PerpMarketQuote) -> bool:
    return (
        leg.exchange.strip().lower() == quote.exchange.strip().lower()
        and leg.symbol.strip().upper() == quote.symbol.strip().upper()
    )


class PerpPerpRollingStrategy(BaseStrategy):
    """Evaluates roll candidates for a paired perp-perp hedge."""

    name = "perp-perp-rolling"

    def evaluate(
        self,
        account: TradingAccount,
        markets: list[PerpMarketQuote],
        config: AccountStrategyConfig,
        *,
        source_mode: str,
        updated_at: str,
        next_refresh_at: str,
        warnings: list[str] | None = None,
    ) -> WatchdogReport:
        all_warnings = list(warnings or [])
        positions = get_account_positions(account)
        available_coins = collect_available_coins(markets)

        if not positions:
            selected_coin = resolve_entry_coin(config.entry_coin, available_coins)
            entry_opps, entry_warnings = self.evaluate_entries(
                selected_coin,
                markets,
                config,
                remaining_capacity_usd=config.max_side_notional_usd,
            )
            all_warnings.extend(entry_warnings)
            market_rows = build_entry_market_rows(markets, selected_coin)
            ref_price = (
                entry_opps[0].long_price
                if entry_opps
                else (market_rows[0].price if market_rows else None)
            )
            capacity = compute_capacity(
                account,
                ref_price=ref_price,
                base_asset=selected_coin,
                max_side_notional_usd=config.max_side_notional_usd,
            )
            return WatchdogReport(
                account=account,
                config=config,
                report_mode="entry",
                selected_coin=selected_coin,
                available_coins=available_coins,
                available_pairs=[],
                selected_pair_id=None,
                account_total_funding_8h_usd=0.0,
                account_total_funding_24h_usd=0.0,
                any_pair_has_go=any(o.signal == "GO" for o in entry_opps[:3]),
                source_mode=source_mode,
                updated_at=updated_at,
                next_refresh_at=next_refresh_at,
                current_long_funding_8h_usd=0.0,
                current_short_funding_8h_usd=0.0,
                current_combined_funding_8h_usd=0.0,
                current_combined_funding_24h_usd=0.0,
                capacity=capacity,
                top_opportunities=[],
                entry_opportunities=entry_opps[:3],
                all_entry_opportunities=entry_opps,
                market_rows=market_rows,
                alert_fingerprint=entry_alert_fingerprint(
                    self.name, selected_coin, entry_opps[:3]
                ),
                warnings=all_warnings,
            )

        pairs = discover_compatible_pairs(positions)
        total_funding_8h = compute_account_total_funding_8h(positions)
        total_funding_24h = total_funding_8h * 3.0

        if not pairs:
            long_leg = next((p for p in positions if p.side == "long"), None)
            short_leg = next((p for p in positions if p.side == "short"), None)
            all_warnings.append(
                "Účet nemá otvorené obe nohy (long aj short) pre Perp-Perp Rolling."
            )
            scanner_markets = [
                q for q in markets if q.contract_family in ("spot", "linear", "inverse")
            ]
            market_rows = [
                MarketScannerRow(
                    exchange=q.exchange,
                    symbol=q.symbol,
                    quote_currency=q.quote_currency,
                    contract_family=q.contract_family,
                    price=q.price,
                    bid=q.bid,
                    ask=q.ask,
                    price_source=q.price_source,
                    funding_rate_8h=normalize_rate_to_8h(
                        q.funding_rate, q.funding_interval_hours
                    ),
                    funding_interval_hours=q.funding_interval_hours,
                    countdown_sec=q.next_funding_countdown_sec,
                    is_current_long=long_leg is not None and _same_contract(long_leg, q),
                    is_current_short=short_leg is not None
                    and _same_contract(short_leg, q),
                )
                for q in sorted(scanner_markets, key=lambda m: m.price, reverse=True)
            ]
            present_leg = long_leg or short_leg
            partial_asset = extract_base_asset(present_leg.symbol)
            partial_cap = compute_capacity(
                account,
                ref_price=present_leg.current_price,
                base_asset=partial_asset,
                max_side_notional_usd=config.max_side_notional_usd,
            )
            return WatchdogReport(
                account=account.model_copy(
                    update={"long_leg": long_leg, "short_leg": short_leg, "positions": positions}
                ),
                config=config,
                report_mode="partial",
                available_coins=available_coins,
                available_pairs=[],
                selected_pair_id=None,
                account_total_funding_8h_usd=round(total_funding_8h, 2),
                account_total_funding_24h_usd=round(total_funding_24h, 2),
                any_pair_has_go=False,
                source_mode=source_mode,
                updated_at=updated_at,
                next_refresh_at=next_refresh_at,
                current_long_funding_8h_usd=0.0,
                current_short_funding_8h_usd=0.0,
                current_combined_funding_8h_usd=0.0,
                current_combined_funding_24h_usd=0.0,
                capacity=partial_cap,
                top_opportunities=[],
                market_rows=market_rows,
                alert_fingerprint="no-hedge",
                warnings=all_warnings,
            )

        all_warnings.extend(check_account_hedge_warnings(positions, spot_label=False))
        is_multi_pair = len(pairs) > 1

        pair_results: list[tuple[str, HedgePairSummary, dict]] = []
        for l_leg, s_leg in pairs:
            pid = pair_id_for(l_leg, s_leg)
            res = self._evaluate_pair(
                account=account,
                positions=positions,
                long_leg=l_leg,
                short_leg=s_leg,
                markets=markets,
                config=config,
                is_multi_pair=is_multi_pair,
            )
            matched_qty, matched_usd = pair_matched_size(l_leg, s_leg)
            top_sig: Literal["GO", "WAIT"] = (
                "GO"
                if (res["top_opportunities"] and res["top_opportunities"][0].signal == "GO")
                else "WAIT"
            )
            summary = HedgePairSummary(
                pair_id=pid,
                base_asset=res["target_asset"],
                family_group=pair_family_group(l_leg, s_leg),
                long_exchange=l_leg.exchange,
                long_symbol=l_leg.symbol,
                long_family=l_leg.contract_family,
                long_qty=l_leg.quantity,
                long_usd_notional=l_leg.usd_notional,
                short_exchange=s_leg.exchange,
                short_symbol=s_leg.symbol,
                short_family=s_leg.contract_family,
                short_qty=s_leg.quantity,
                short_usd_notional=s_leg.usd_notional,
                matched_qty=matched_qty,
                matched_usd_notional=matched_usd,
                combined_funding_8h_usd=round(res["cur_combined_8h_usd"], 2),
                top_signal=top_sig,
                is_selected=False,
            )
            pair_results.append((pid, summary, res))

        preferred_pid = config.selected_pair_id
        selected_idx = 0
        if preferred_pid:
            for idx, (pid, _summary, _res) in enumerate(pair_results):
                if pid == preferred_pid:
                    selected_idx = idx
                    break

        available_pairs = [
            summary.model_copy(update={"is_selected": idx == selected_idx})
            for idx, (_pid, summary, _res) in enumerate(pair_results)
        ]
        sel_pid, _sel_summary, sel_res = pair_results[selected_idx]
        any_pair_has_go = any(p.top_signal == "GO" for p in available_pairs)

        if is_multi_pair:
            all_go_tokens = [
                f"{pid}:{o.id}:{o.signal}"
                for pid, _s, r in pair_results
                for o in r["top_opportunities"]
                if o.signal == "GO"
            ]
            fp_raw = "|".join(all_go_tokens) if all_go_tokens else "WAIT"
        else:
            active_alerts = [
                f"{o.id}:{o.signal}"
                for o in sel_res["top_opportunities"]
                if o.signal == "GO"
            ]
            fp_raw = "|".join(active_alerts) if active_alerts else "WAIT"
        alert_fingerprint = hashlib.sha1(fp_raw.encode("utf-8")).hexdigest()[:12]

        entry_coin = resolve_entry_coin(config.entry_coin, available_coins)
        open_opps, _open_warnings = self.evaluate_entries(
            entry_coin,
            markets,
            config,
            remaining_capacity_usd=sel_res["capacity"].remaining_side_notional_usd,
        )

        return WatchdogReport(
            account=account.model_copy(
                update={
                    "long_leg": sel_res["long_leg"],
                    "short_leg": sel_res["short_leg"],
                    "positions": positions,
                }
            ),
            config=config,
            report_mode="roll",
            selected_coin=sel_res["target_asset"],
            available_coins=available_coins,
            available_pairs=available_pairs,
            selected_pair_id=sel_pid,
            account_total_funding_8h_usd=round(total_funding_8h, 2),
            account_total_funding_24h_usd=round(total_funding_24h, 2),
            any_pair_has_go=any_pair_has_go,
            source_mode=source_mode,
            updated_at=updated_at,
            next_refresh_at=next_refresh_at,
            current_long_funding_8h_usd=round(sel_res["cur_long_funding_8h_usd"], 2),
            current_short_funding_8h_usd=round(sel_res["cur_short_funding_8h_usd"], 2),
            current_combined_funding_8h_usd=round(sel_res["cur_combined_8h_usd"], 2),
            current_combined_funding_24h_usd=round(sel_res["cur_combined_24h_usd"], 2),
            capacity=sel_res["capacity"],
            scale_in=sel_res["scale_in"],
            reduce=sel_res["reduce"],
            top_opportunities=sel_res["top_opportunities"],
            all_roll_opportunities=sel_res["sorted_candidates"],
            entry_opportunities=open_opps[:3],
            all_entry_opportunities=open_opps,
            market_rows=sel_res["market_rows"],
            alert_fingerprint=alert_fingerprint,
            warnings=all_warnings,
        )

    def _evaluate_pair(
        self,
        *,
        account: TradingAccount,
        positions: list[PositionLeg],
        long_leg: PositionLeg,
        short_leg: PositionLeg,
        markets: list[PerpMarketQuote],
        config: AccountStrategyConfig,
        is_multi_pair: bool,
    ) -> dict:
        qty, matched_usd = pair_matched_size(long_leg, short_leg)
        is_inverse = (
            long_leg.contract_family == "inverse"
            and short_leg.contract_family == "inverse"
        )
        long_is_spot = long_leg.contract_family == "spot"

        cur_long_rate_8h = (
            0.0
            if long_is_spot
            else normalize_rate_to_8h(
                long_leg.funding_rate, long_leg.funding_interval_hours
            )
        )
        cur_short_rate_8h = normalize_rate_to_8h(
            short_leg.funding_rate, short_leg.funding_interval_hours
        )
        if is_inverse and matched_usd is not None:
            long_notional = matched_usd if is_multi_pair else leg_notional_usd(long_leg)
            short_notional = matched_usd if is_multi_pair else leg_notional_usd(short_leg)
        else:
            long_notional = (
                long_leg.current_price * (qty if is_multi_pair else long_leg.quantity)
            )
            short_notional = (
                short_leg.current_price * (qty if is_multi_pair else short_leg.quantity)
            )

        cur_long_funding_8h_usd = 0.0 if long_is_spot else -long_notional * cur_long_rate_8h
        cur_short_funding_8h_usd = +short_notional * cur_short_rate_8h
        cur_combined_8h_usd = cur_long_funding_8h_usd + cur_short_funding_8h_usd
        cur_combined_24h_usd = cur_combined_8h_usd * 3.0

        target_asset = extract_base_asset(long_leg.symbol)
        if is_inverse:
            asset_markets = [
                q
                for q in markets
                if q.base_asset.strip().upper() == target_asset
                and q.contract_family == "inverse"
            ]
        elif long_is_spot:
            asset_markets = [
                q
                for q in markets
                if q.base_asset.strip().upper() == target_asset
                and q.contract_family == "linear"
            ]
        else:
            same_family = long_leg.contract_family == short_leg.contract_family
            asset_markets = [
                q
                for q in markets
                if q.base_asset.strip().upper() == target_asset
                and (not same_family or q.contract_family == long_leg.contract_family)
            ]

        candidates: list[RollOpportunity] = []
        row_short_map: dict[tuple[str, str], RollOpportunity] = {}
        row_long_map: dict[tuple[str, str], RollOpportunity] = {}

        short_quote_ccy = short_leg.quote_currency.strip().upper()
        long_quote_ccy = long_leg.quote_currency.strip().upper()

        for quote in asset_markets:
            key = (quote.exchange, quote.symbol)
            is_cur_long = _same_contract(long_leg, quote)
            is_cur_short = _same_contract(short_leg, quote)
            if is_cur_long or is_cur_short:
                continue

            cand_quote_ccy = quote.quote_currency.strip().upper()
            if cand_quote_ccy == short_quote_ccy:
                short_opp = self._evaluate_leg_candidate(
                    leg_to_roll="short",
                    old_leg=short_leg,
                    cand=quote,
                    qty=qty,
                    usd_notional=matched_usd if is_inverse else None,
                    cfg=config,
                    cur_long_rate_8h=cur_long_rate_8h,
                    cur_short_rate_8h=cur_short_rate_8h,
                    cur_long_funding_8h=cur_long_funding_8h_usd,
                    cur_short_funding_8h=cur_short_funding_8h_usd,
                    cur_combined_8h=cur_combined_8h_usd,
                )
                candidates.append(short_opp)
                row_short_map[key] = short_opp

            if not long_is_spot and cand_quote_ccy == long_quote_ccy:
                long_opp = self._evaluate_leg_candidate(
                    leg_to_roll="long",
                    old_leg=long_leg,
                    cand=quote,
                    qty=qty,
                    usd_notional=matched_usd if is_inverse else None,
                    cfg=config,
                    cur_long_rate_8h=cur_long_rate_8h,
                    cur_short_rate_8h=cur_short_rate_8h,
                    cur_long_funding_8h=cur_long_funding_8h_usd,
                    cur_short_funding_8h=cur_short_funding_8h_usd,
                    cur_combined_8h=cur_combined_8h_usd,
                )
                candidates.append(long_opp)
                row_long_map[key] = long_opp

        sorted_candidates = sorted(
            candidates, key=lambda o: self._sort_key(o, config.rank_by)
        )
        top_opportunities = sorted_candidates[:3]

        scanner_markets = [
            q
            for q in markets
            if q.base_asset.strip().upper() == target_asset
            and q.contract_family in ("spot", "linear", "inverse")
        ]
        market_rows: list[MarketScannerRow] = []
        for quote in sorted(scanner_markets, key=lambda m: m.price, reverse=True):
            key = (quote.exchange, quote.symbol)
            s_opp = row_short_map.get(key)
            l_opp = row_long_map.get(key)
            market_rows.append(
                MarketScannerRow(
                    exchange=quote.exchange,
                    symbol=quote.symbol,
                    quote_currency=quote.quote_currency,
                    contract_family=quote.contract_family,
                    price=quote.price,
                    bid=quote.bid,
                    ask=quote.ask,
                    price_source=quote.price_source,
                    funding_rate_8h=normalize_rate_to_8h(
                        quote.funding_rate, quote.funding_interval_hours
                    ),
                    funding_interval_hours=quote.funding_interval_hours,
                    countdown_sec=quote.next_funding_countdown_sec,
                    is_current_long=_same_contract(long_leg, quote),
                    is_current_short=_same_contract(short_leg, quote),
                    short_roll_net_usd=(
                        round(s_opp.net_profit_maker_taker_usd, 2) if s_opp else None
                    ),
                    short_roll_signal=s_opp.signal if s_opp else None,
                    long_roll_net_usd=(
                        round(l_opp.net_profit_maker_taker_usd, 2) if l_opp else None
                    ),
                    long_roll_signal=l_opp.signal if l_opp else None,
                )
            )

        capacity = compute_capacity(
            account,
            ref_price=long_leg.current_price,
            base_asset=target_asset,
            max_side_notional_usd=config.max_side_notional_usd,
        )
        cycle_share = pair_cycle_pnl_share(positions, long_leg, short_leg)
        pair_cycle_rpnl = account.cycle_realized_pnl_usd * cycle_share
        scale_in_eval = evaluate_scale_in(
            base_asset=target_asset,
            long_leg=long_leg,
            short_leg=short_leg,
            long_is_spot=long_is_spot,
            matched_qty=qty,
            cur_long_rate_8h=cur_long_rate_8h,
            cur_short_rate_8h=cur_short_rate_8h,
            cur_combined_8h_usd=cur_combined_8h_usd,
            capacity=capacity,
            config=config,
            cycle_realized_pnl_usd=pair_cycle_rpnl,
        )
        reduce_eval = evaluate_reduce(
            base_asset=target_asset,
            long_leg=long_leg,
            short_leg=short_leg,
            long_is_spot=long_is_spot,
            matched_qty=qty,
            cur_combined_8h_usd=cur_combined_8h_usd,
            config=config,
            cycle_realized_pnl_usd=pair_cycle_rpnl,
        )
        return {
            "long_leg": long_leg,
            "short_leg": short_leg,
            "target_asset": target_asset,
            "cur_long_funding_8h_usd": cur_long_funding_8h_usd,
            "cur_short_funding_8h_usd": cur_short_funding_8h_usd,
            "cur_combined_8h_usd": cur_combined_8h_usd,
            "cur_combined_24h_usd": cur_combined_24h_usd,
            "capacity": capacity,
            "scale_in": scale_in_eval,
            "reduce": reduce_eval,
            "top_opportunities": top_opportunities,
            "sorted_candidates": sorted_candidates,
            "market_rows": market_rows,
        }

    def evaluate_entries(
        self,
        coin: str,
        markets: list[PerpMarketQuote],
        config: AccountStrategyConfig,
        *,
        remaining_capacity_usd: float | None = None,
    ) -> tuple[list[EntryOpportunity], list[str]]:
        target = coin.strip().upper()
        linear_perps = [
            q
            for q in markets
            if q.base_asset.strip().upper() == target and q.contract_family == "linear"
        ]
        inverse_perps = [
            q
            for q in markets
            if q.base_asset.strip().upper() == target and q.contract_family == "inverse"
        ]
        if len(linear_perps) < 2 and len(inverse_perps) < 2:
            return (
                [],
                [
                    f"Nedostatok perp trhov pre {target} na otvorenie Perp-Perp pozície."
                ],
            )

        candidates: list[EntryOpportunity] = []
        for group in (linear_perps, inverse_perps):
            if len(group) < 2:
                continue
            for long_q in group:
                long_quote_ccy = long_q.quote_currency.strip().upper()
                for short_q in group:
                    if (long_q.exchange, long_q.symbol) == (
                        short_q.exchange,
                        short_q.symbol,
                    ):
                        continue
                    if short_q.quote_currency.strip().upper() != long_quote_ccy:
                        continue
                    candidates.append(
                        evaluate_entry_pair(
                            strategy_name=self.name,
                            coin=target,
                            long_q=long_q,
                            short_q=short_q,
                            config=config,
                            long_is_spot=False,
                            remaining_capacity_usd=remaining_capacity_usd,
                        )
                    )

        sorted_candidates = sorted(
            candidates, key=lambda o: entry_sort_key(o, config.rank_by)
        )
        return sorted_candidates, []

    def _evaluate_leg_candidate(
        self,
        *,
        leg_to_roll: Literal["short", "long"],
        old_leg: PositionLeg,
        cand: PerpMarketQuote,
        qty: float,
        usd_notional: float | None = None,
        cfg: AccountStrategyConfig,
        cur_long_rate_8h: float,
        cur_short_rate_8h: float,
        cur_long_funding_8h: float,
        cur_short_funding_8h: float,
        cur_combined_8h: float,
    ) -> RollOpportunity:
        cand_rate_8h = normalize_rate_to_8h(
            cand.funding_rate, cand.funding_interval_hours
        )
        is_inverse = usd_notional is not None

        if leg_to_roll == "short":
            close_price = (
                old_leg.bid if old_leg.bid is not None else old_leg.current_price
            )
            open_price = cand.bid if cand.bid is not None else cand.price
            gross_gap_per_unit = open_price - close_price
            old_leg_rate_8h = cur_short_rate_8h
            cur_leg_funding_8h = cur_short_funding_8h
            new_notional = usd_notional if is_inverse else (open_price * qty)
            new_short_funding_8h = +new_notional * cand_rate_8h
            new_combined_8h = new_short_funding_8h + cur_long_funding_8h
            funding_delta_8h = new_combined_8h - cur_combined_8h
            funding_improves = (cand_rate_8h > cur_short_rate_8h) and (
                funding_delta_8h > 0
            )
        else:
            close_price = (
                old_leg.ask if old_leg.ask is not None else old_leg.current_price
            )
            open_price = cand.ask if cand.ask is not None else cand.price
            gross_gap_per_unit = close_price - open_price
            old_leg_rate_8h = cur_long_rate_8h
            cur_leg_funding_8h = cur_long_funding_8h
            new_notional = usd_notional if is_inverse else (open_price * qty)
            new_long_funding_8h = -new_notional * cand_rate_8h
            new_combined_8h = cur_short_funding_8h + new_long_funding_8h
            funding_delta_8h = new_combined_8h - cur_combined_8h
            funding_improves = (cand_rate_8h < cur_long_rate_8h) and (
                funding_delta_8h > 0
            )

        if is_inverse and usd_notional is not None:
            eff_qty = usd_notional / close_price if close_price > 0 else qty
            gross_gap_usd = gross_gap_per_unit * eff_qty
            maker_taker_fee_usd = usd_notional * (
                cfg.maker_fee_rate + cfg.taker_fee_rate
            )
            taker_taker_fee_usd = usd_notional * (
                cfg.taker_fee_rate + cfg.taker_fee_rate
            )
            slippage_usd = usd_notional * (cfg.slippage_bps / 10000.0)
        else:
            gross_gap_usd = gross_gap_per_unit * qty
            maker_taker_fee_usd = (close_price * qty * cfg.maker_fee_rate) + (
                open_price * qty * cfg.taker_fee_rate
            )
            taker_taker_fee_usd = (close_price * qty * cfg.taker_fee_rate) + (
                open_price * qty * cfg.taker_fee_rate
            )
            slippage_usd = open_price * qty * (cfg.slippage_bps / 10000.0)

        net_mt = gross_gap_usd - maker_taker_fee_usd - slippage_usd
        net_tt = gross_gap_usd - taker_taker_fee_usd - slippage_usd
        funding_delta_24h = funding_delta_8h * 3.0

        if cfg.min_net_roll_profit_usd <= 0:
            meets_profit_target = net_mt > 0
            missing_usd_to_go = 0.0 if meets_profit_target else max(0.0, -net_mt)
        else:
            meets_profit_target = net_mt >= cfg.min_net_roll_profit_usd
            missing_usd_to_go = max(0.0, cfg.min_net_roll_profit_usd - net_mt)

        if funding_improves and meets_profit_target:
            signal: Literal["GO", "WAIT"] = "GO"
            missing_usd_to_go = 0.0
            reason = (
                f"Funding sa zlepší o +${funding_delta_8h:.2f}/8h a cenový gap "
                f"pokryje poplatky aj slippage s čistým ziskom +${net_mt:.2f}."
            )
        else:
            signal = "WAIT"
            if not funding_improves:
                reason = (
                    f"Funding sa nezlepší (rozdiel {funding_delta_8h:+.2f}/8h); "
                    f"čistý výsledok ceny po poplatkoch je ${net_mt:+.2f}."
                )
            elif net_mt <= 0:
                target_note = (
                    f", ${missing_usd_to_go:.2f} na GO"
                    if cfg.min_net_roll_profit_usd > 0
                    else ""
                )
                reason = (
                    f"Funding sa zlepší o +${funding_delta_8h:.2f}/8h, ale cenový gap po poplatkoch "
                    f"(${net_mt:+.2f}) nepokryje náklady rollu (chýba ${abs(net_mt):.2f} na pokrytie nákladov{target_note})."
                )
            else:
                reason = (
                    f"Funding sa zlepší o +${funding_delta_8h:.2f}/8h, ale cenový gap po poplatkoch "
                    f"(${net_mt:+.2f}) nedosahuje cieľ ${cfg.min_net_roll_profit_usd:.2f} "
                    f"(chýba ${missing_usd_to_go:.2f})."
                )

        if old_leg.price_source == "live_book" and cand.price_source == "live_book":
            opp_price_source: Literal["live_book", "mark", "candle"] = "live_book"
        elif "candle" in (old_leg.price_source, cand.price_source):
            opp_price_source = "candle"
        else:
            opp_price_source = "mark"

        opp_id = f"{leg_to_roll}:{old_leg.exchange}->{cand.exchange}:{cand.symbol}"
        return RollOpportunity(
            id=opp_id,
            leg_to_roll=leg_to_roll,
            signal=signal,
            close_exchange=old_leg.exchange,
            close_symbol=old_leg.symbol,
            close_price=round(close_price, 4),
            open_exchange=cand.exchange,
            open_symbol=cand.symbol,
            open_price=round(open_price, 4),
            quantity=qty,
            close_contracts=contracts_for_qty(qty, old_leg.contract_multiplier),
            open_contracts=contracts_for_qty(qty, cand.contract_multiplier),
            gross_gap_usd=round(gross_gap_usd, 2),
            gross_gap_per_unit=round(gross_gap_per_unit, 4),
            maker_taker_fee_usd=round(maker_taker_fee_usd, 2),
            taker_taker_fee_usd=round(taker_taker_fee_usd, 2),
            slippage_usd=round(slippage_usd, 2),
            net_profit_maker_taker_usd=round(net_mt, 2),
            net_profit_taker_taker_usd=round(net_tt, 2),
            old_combined_funding_8h_usd=round(cur_combined_8h, 2),
            new_combined_funding_8h_usd=round(new_combined_8h, 2),
            funding_delta_8h_usd=round(funding_delta_8h, 2),
            funding_delta_24h_usd=round(funding_delta_24h, 2),
            old_leg_rate_8h=old_leg_rate_8h,
            new_leg_rate_8h=cand_rate_8h,
            new_interval_hours=cand.funding_interval_hours,
            new_countdown_sec=cand.next_funding_countdown_sec,
            funding_improves=funding_improves,
            break_even_periods=None,
            break_even_hours=None,
            missing_usd_to_go=round(missing_usd_to_go, 2),
            price_source=opp_price_source,
            reason=reason,
        )

    @staticmethod
    def _sort_key(
        opp: RollOpportunity,
        rank_by: Literal["profit", "funding", "funding_7d"] = "profit",
    ) -> tuple[int, float, float]:
        prio = _SIGNAL_PRIORITY[opp.signal]
        if rank_by in ("funding", "funding_7d"):
            return (prio, -opp.funding_delta_8h_usd, -opp.net_profit_maker_taker_usd)
        return (prio, -opp.net_profit_maker_taker_usd, -opp.funding_delta_8h_usd)
