"""Abstract base class and shared entry helpers for deterministic strategy evaluators."""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from typing import Literal

from arbai.models import (
    AccountStrategyConfig,
    EntryOpportunity,
    MarketScannerRow,
    PerpMarketQuote,
    PositionActionEvaluation,
    PositionCapacity,
    PositionLeg,
    TradingAccount,
    WatchdogReport,
)


def extract_base_asset(symbol: str) -> str:
    """Extracts base asset symbol (e.g. 'BTC/USDT' -> 'BTC', 'BTCUSD' -> 'BTC')."""
    upper = symbol.strip().upper()
    if "/" in upper:
        return upper.split("/", 1)[0]
    for suffix in ("-PERP", "USDT", "USDC", "USD"):
        if upper.endswith(suffix) and len(upper) > len(suffix):
            return upper[: -len(suffix)]
    return upper


def get_account_positions(account: TradingAccount) -> list[PositionLeg]:
    """Returns all open legs on an account (falling back to long_leg/short_leg)."""
    if account.positions:
        return list(account.positions)
    return [leg for leg in (account.long_leg, account.short_leg) if leg is not None]


def leg_notional_usd(leg: PositionLeg, price: float | None = None) -> float:
    """Returns USD notional for a leg (uses face value for inverse contracts)."""
    if leg.contract_family == "inverse" and leg.usd_notional is not None:
        return float(leg.usd_notional)
    px = price if price is not None else leg.current_price
    return px * leg.quantity


def pair_id_for(long_leg: PositionLeg, short_leg: PositionLeg) -> str:
    """Builds a deterministic identifier for a (long, short) leg pair."""
    return f"{long_leg.exchange}:{long_leg.symbol}|{short_leg.exchange}:{short_leg.symbol}"


def pair_is_compatible(long_leg: PositionLeg, short_leg: PositionLeg) -> bool:
    """Checks whether a long leg and short leg form a valid same-asset hedge pair."""
    if long_leg.side != "long" or short_leg.side != "short":
        return False
    if extract_base_asset(long_leg.symbol) != extract_base_asset(short_leg.symbol):
        return False
    if long_leg.contract_family == "inverse" and short_leg.contract_family == "inverse":
        return True
    if long_leg.contract_family in ("linear", "spot") and short_leg.contract_family == "linear":
        return True
    return False


def pair_family_group(
    long_leg: PositionLeg, short_leg: PositionLeg
) -> Literal["linear", "spot_perp", "inverse"]:
    """Returns the hedge family group label for a compatible pair."""
    if long_leg.contract_family == "inverse" and short_leg.contract_family == "inverse":
        return "inverse"
    if long_leg.contract_family == "spot":
        return "spot_perp"
    return "linear"


def discover_compatible_pairs(
    positions: list[PositionLeg],
) -> list[tuple[PositionLeg, PositionLeg]]:
    """Discovers all compatible (long, short) hedge pairs among open positions."""
    longs = [p for p in positions if p.side == "long"]
    shorts = [p for p in positions if p.side == "short"]
    pairs: list[tuple[PositionLeg, PositionLeg]] = []
    for long_leg in longs:
        for short_leg in shorts:
            if pair_is_compatible(long_leg, short_leg):
                pairs.append((long_leg, short_leg))
    return pairs


def pair_matched_size(
    long_leg: PositionLeg, short_leg: PositionLeg
) -> tuple[float, float | None]:
    """Returns (matched_base_qty, matched_usd_notional_or_none) for a pair."""
    if long_leg.contract_family == "inverse" and short_leg.contract_family == "inverse":
        matched_usd = min(leg_notional_usd(long_leg), leg_notional_usd(short_leg))
        ref_px = long_leg.current_price if long_leg.current_price > 0 else (short_leg.current_price or 1.0)
        return round(matched_usd / ref_px, 6), round(matched_usd, 2)
    return min(long_leg.quantity, short_leg.quantity), None


def compute_account_total_funding_8h(positions: list[PositionLeg]) -> float:
    """Computes total 8-hour funding USD across all open positions on an account."""
    total = 0.0
    for leg in positions:
        if leg.contract_family == "spot":
            continue
        rate_8h = normalize_rate_to_8h(leg.funding_rate, leg.funding_interval_hours)
        notional = leg_notional_usd(leg)
        total += -notional * rate_8h if leg.side == "long" else +notional * rate_8h
    return total


def pair_cycle_pnl_share(
    positions: list[PositionLeg],
    long_leg: PositionLeg,
    short_leg: PositionLeg,
) -> float:
    """Returns this pair's proportional share of account cycle_realized_pnl_usd."""
    if len(positions) <= 2:
        return 1.0
    groups: dict[tuple[str, str], tuple[float, float]] = {}
    for leg in positions:
        base = extract_base_asset(leg.symbol)
        fg = "inverse" if leg.contract_family == "inverse" else "linear_spot"
        cur_l, cur_s = groups.get((base, fg), (0.0, 0.0))
        notional = leg_notional_usd(leg)
        if leg.side == "long":
            groups[(base, fg)] = (cur_l + notional, cur_s)
        else:
            groups[(base, fg)] = (cur_l, cur_s + notional)
    total_hedged_notional = sum(min(l_n, s_n) for l_n, s_n in groups.values())
    if total_hedged_notional <= 1e-9:
        return 1.0
    matched_qty, matched_usd = pair_matched_size(long_leg, short_leg)
    pair_notional = (
        matched_usd
        if matched_usd is not None
        else matched_qty * (long_leg.current_price if long_leg.current_price > 0 else short_leg.current_price)
    )
    return min(1.0, max(0.0, pair_notional / total_hedged_notional))


def check_account_hedge_warnings(
    positions: list[PositionLeg], *, spot_label: bool = False
) -> list[str]:
    """Checks net long vs short balance per (base_asset, family_group)."""
    if not positions:
        return []
    groups: dict[tuple[str, str], list[PositionLeg]] = {}
    for leg in positions:
        base = extract_base_asset(leg.symbol)
        fg = "inverse" if leg.contract_family == "inverse" else "linear_spot"
        groups.setdefault((base, fg), []).append(leg)

    warnings: list[str] = []
    if len(groups) == 1 and len(positions) == 2:
        (_base, fg), legs = next(iter(groups.items()))
        longs = [p for p in legs if p.side == "long"]
        shorts = [p for p in legs if p.side == "short"]
        if len(longs) == 1 and len(shorts) == 1:
            l_leg, s_leg = longs[0], shorts[0]
            if fg == "inverse":
                l_usd = leg_notional_usd(l_leg)
                s_usd = leg_notional_usd(s_leg)
                if abs(l_usd - s_usd) > 1.0:
                    warnings.append(
                        f"Rozídený hedge ({_base} Inverse): Long ${l_usd:,.0f} vs Short ${s_usd:,.0f}."
                    )
            else:
                if abs(l_leg.quantity - s_leg.quantity) > 1e-8:
                    matched = min(l_leg.quantity, s_leg.quantity)
                    lbl = "Spot" if spot_label else "Long"
                    warnings.append(
                        f"Rozídený hedge: {lbl} {l_leg.quantity:g} vs Short {s_leg.quantity:g}. "
                        f"Výpočty používajú spárované množstvo {matched:g}."
                    )
            return warnings

    for (base, fg), legs in sorted(groups.items()):
        if fg == "inverse":
            total_l_usd = sum(leg_notional_usd(p) for p in legs if p.side == "long")
            total_s_usd = sum(leg_notional_usd(p) for p in legs if p.side == "short")
            if abs(total_l_usd - total_s_usd) > 1.0:
                warnings.append(
                    f"Rozídený hedge ({base} Inverse): Long ${total_l_usd:,.0f} vs Short ${total_s_usd:,.0f}."
                )
        else:
            total_l = sum(p.quantity for p in legs if p.side == "long")
            total_s = sum(p.quantity for p in legs if p.side == "short")
            if abs(total_l - total_s) > 1e-8:
                warnings.append(
                    f"Rozídený hedge ({base}): Long {total_l:g} vs Short {total_s:g} {base}."
                )
    return warnings


def contracts_for_qty(qty: float, multiplier: float) -> float | None:
    """Converts base-coin quantity to contract count when multiplier != 1."""
    if multiplier <= 0 or abs(multiplier - 1.0) <= 1e-9:
        return None
    return round(qty / multiplier, 4)


def compute_capacity(
    account: TradingAccount,
    *,
    ref_price: float | None,
    base_asset: str | None,
    max_side_notional_usd: float = 200000.0,
) -> PositionCapacity:
    """Computes per-side position capacity from manual limit and all open legs."""
    max_side = max(0.0, float(max_side_notional_usd))
    positions = get_account_positions(account)
    long_notional = sum(
        leg_notional_usd(p) for p in positions if p.side == "long"
    )
    short_notional = sum(
        leg_notional_usd(p) for p in positions if p.side == "short"
    )
    used_side = max(long_notional, short_notional)
    remaining = max(0.0, max_side - used_side)
    used_pct = round((used_side / max_side) * 100.0, 1) if max_side > 0 else 0.0
    remaining_qty = (
        round(remaining / ref_price, 6) if (ref_price is not None and ref_price > 0) else None
    )
    effective_lev = round(max_side / account.equity, 2) if account.equity > 0 else 0.0
    return PositionCapacity(
        leverage_per_side=effective_lev,
        max_side_notional_usd=round(max_side, 2),
        used_side_notional_usd=round(used_side, 2),
        remaining_side_notional_usd=round(remaining, 2),
        used_pct=used_pct,
        remaining_coin_qty=remaining_qty,
        base_asset=base_asset,
    )


def normalize_rate_to_8h(rate: float, interval_hours: float) -> float:
    """Converts a funding rate for a given settlement interval to an 8-hour equivalent."""
    if interval_hours <= 0:
        raise ValueError("funding_interval_hours must be positive")
    return rate * (8.0 / interval_hours)


def collect_available_coins(markets: list[PerpMarketQuote]) -> list[str]:
    """Returns sorted unique base assets available for trading."""
    linear_coins = {
        q.base_asset.strip().upper()
        for q in markets
        if q.contract_family == "linear" and q.base_asset.strip()
    }
    if linear_coins:
        return sorted(linear_coins)
    fallback_coins = {
        q.base_asset.strip().upper()
        for q in markets
        if q.contract_family != "spot" and q.base_asset.strip()
    }
    return sorted(fallback_coins)


def resolve_entry_coin(preferred: str, available_coins: list[str]) -> str:
    """Resolves the active coin for Entry Mode from config preference and available markets."""
    norm = (preferred or "").strip().upper()
    if norm and (not available_coins or norm in available_coins):
        return norm
    if available_coins:
        return available_coins[0]
    return norm or "BTC"


def build_entry_market_rows(
    markets: list[PerpMarketQuote], coin: str
) -> list[MarketScannerRow]:
    """Builds scanner rows (spot + linear + inverse) for a single coin when no hedge is open."""
    target = coin.strip().upper()
    coin_markets = [
        q
        for q in markets
        if q.base_asset.strip().upper() == target
        and q.contract_family in ("spot", "linear", "inverse")
    ]
    return [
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
            is_current_long=False,
            is_current_short=False,
        )
        for q in sorted(coin_markets, key=lambda m: m.price, reverse=True)
    ]


def evaluate_entry_pair(
    *,
    strategy_name: str,
    coin: str,
    long_q: PerpMarketQuote,
    short_q: PerpMarketQuote,
    config: AccountStrategyConfig,
    long_is_spot: bool,
    remaining_capacity_usd: float | None = None,
) -> EntryOpportunity:
    """Evaluates a candidate (long, short) pair for opening a new hedge."""
    long_price = long_q.bid if long_q.bid is not None else long_q.price
    short_price = short_q.bid if short_q.bid is not None else short_q.price
    is_inverse = (
        not long_is_spot
        and long_q.contract_family == "inverse"
        and short_q.contract_family == "inverse"
    )
    entry_family: Literal["linear", "inverse", "spot_perp"] = (
        "spot_perp" if long_is_spot else ("inverse" if is_inverse else "linear")
    )

    if config.entry_size_unit == "coin":
        qty = max(1e-6, float(config.entry_size_coin))
        notional = qty * long_price
    else:
        notional = max(100.0, float(config.entry_notional_usd))
        qty = notional / long_price

    gross_gap_per_unit = short_price - long_price
    gross_gap_usd = gross_gap_per_unit * qty
    if is_inverse:
        maker_taker_fee_usd = notional * (
            config.maker_fee_rate + config.taker_fee_rate
        )
        taker_taker_fee_usd = notional * (2.0 * config.taker_fee_rate)
        slippage_usd = notional * (config.slippage_bps / 10000.0)
    else:
        maker_taker_fee_usd = (long_price * qty * config.maker_fee_rate) + (
            short_price * qty * config.taker_fee_rate
        )
        taker_taker_fee_usd = (long_price * qty * config.taker_fee_rate) + (
            short_price * qty * config.taker_fee_rate
        )
        slippage_usd = short_price * qty * (config.slippage_bps / 10000.0)

    net_entry_mt = gross_gap_usd - maker_taker_fee_usd - slippage_usd
    net_entry_tt = gross_gap_usd - taker_taker_fee_usd - slippage_usd

    long_rate_8h = (
        0.0
        if long_is_spot
        else normalize_rate_to_8h(long_q.funding_rate, long_q.funding_interval_hours)
    )
    short_rate_8h = normalize_rate_to_8h(
        short_q.funding_rate, short_q.funding_interval_hours
    )
    if is_inverse:
        long_funding_8h = -notional * long_rate_8h
        short_funding_8h = +notional * short_rate_8h
    else:
        long_funding_8h = 0.0 if long_is_spot else -(long_price * qty) * long_rate_8h
        short_funding_8h = +(short_price * qty) * short_rate_8h
    combined_8h = long_funding_8h + short_funding_8h
    combined_24h = combined_8h * 3.0
    funding_gap_8h = short_rate_8h - long_rate_8h

    exceeds_capacity = (
        remaining_capacity_usd is not None
        and notional > remaining_capacity_usd + 1e-6
    )

    if exceeds_capacity:
        signal: Literal["GO", "WAIT"] = "WAIT"
        reason = (
            f"Otvorenie (${notional:,.0f}) presiahne voľnú kapacitu na stranu "
            f"(${remaining_capacity_usd:,.0f})."
        )
    elif combined_8h > 0 and net_entry_mt > 0:
        signal = "GO"
        reason = (
            f"Kladný funding +${combined_8h:.2f}/8h (+${combined_24h:.2f}/24h) "
            f"a vstupný gap po poplatkoch a slippage pridáva +${net_entry_mt:.2f}."
        )
    elif combined_8h <= 0:
        signal = "WAIT"
        reason = (
            f"Očakávaný čistý funding nie je kladný (${combined_8h:+.2f}/8h); "
            f"vstup po poplatkoch je ${net_entry_mt:+.2f}."
        )
    else:
        signal = "WAIT"
        reason = (
            f"Funding je kladný (+${combined_8h:.2f}/8h), ale vstup po poplatkoch "
            f"a slippage nie je v zisku (${net_entry_mt:+.2f})."
        )

    if long_q.price_source == "live_book" and short_q.price_source == "live_book":
        opp_price_source: Literal["live_book", "mark", "candle"] = "live_book"
    elif "candle" in (long_q.price_source, short_q.price_source):
        opp_price_source = "candle"
    else:
        opp_price_source = "mark"

    opp_id = (
        f"entry:{strategy_name}:{coin}:"
        f"{long_q.exchange}:{long_q.symbol}->{short_q.exchange}:{short_q.symbol}"
    )
    return EntryOpportunity(
        id=opp_id,
        strategy=strategy_name,
        base_asset=coin,
        contract_family=entry_family,
        exceeds_capacity=exceeds_capacity,
        signal=signal,
        long_exchange=long_q.exchange,
        long_symbol=long_q.symbol,
        long_is_spot=long_is_spot,
        long_price=round(long_price, 4),
        long_contract_multiplier=long_q.contract_multiplier,
        long_contracts=contracts_for_qty(qty, long_q.contract_multiplier),
        long_rate_8h=long_rate_8h,
        long_interval_hours=long_q.funding_interval_hours,
        long_countdown_sec=long_q.next_funding_countdown_sec,
        short_exchange=short_q.exchange,
        short_symbol=short_q.symbol,
        short_price=round(short_price, 4),
        short_contract_multiplier=short_q.contract_multiplier,
        short_contracts=contracts_for_qty(qty, short_q.contract_multiplier),
        short_rate_8h=short_rate_8h,
        short_interval_hours=short_q.funding_interval_hours,
        short_countdown_sec=short_q.next_funding_countdown_sec,
        quantity=round(qty, 6),
        notional_usd=round(notional, 2),
        gross_gap_usd=round(gross_gap_usd, 2),
        gross_gap_per_unit=round(gross_gap_per_unit, 4),
        maker_taker_fee_usd=round(maker_taker_fee_usd, 2),
        taker_taker_fee_usd=round(taker_taker_fee_usd, 2),
        slippage_usd=round(slippage_usd, 2),
        net_entry_maker_taker_usd=round(net_entry_mt, 2),
        net_entry_taker_taker_usd=round(net_entry_tt, 2),
        long_funding_8h_usd=round(long_funding_8h, 2),
        short_funding_8h_usd=round(short_funding_8h, 2),
        combined_funding_8h_usd=round(combined_8h, 2),
        combined_funding_24h_usd=round(combined_24h, 2),
        funding_gap_8h=funding_gap_8h,
        break_even_periods=None,
        break_even_hours=None,
        price_source=opp_price_source,
        reason=reason,
    )


def entry_sort_key(
    opp: EntryOpportunity,
    rank_by: Literal["profit", "funding", "funding_7d"] = "profit",
) -> tuple[int, float, float]:
    """Ranks GO entries first, then by net entry profit (default) or 8h funding."""
    prio = 0 if opp.signal == "GO" else 1
    if rank_by in ("funding", "funding_7d"):
        return (prio, -opp.combined_funding_8h_usd, -opp.net_entry_maker_taker_usd)
    return (prio, -opp.net_entry_maker_taker_usd, -opp.combined_funding_8h_usd)


def entry_alert_fingerprint(
    strategy_name: str, coin: str, entry_opps: list[EntryOpportunity]
) -> str:
    """Computes deterministic alert fingerprint for Entry Mode GO opportunities."""
    active_go = [f"{o.id}:{o.signal}" for o in entry_opps if o.signal == "GO"]
    if not active_go:
        return "entry-wait"
    raw = f"entry:{strategy_name}|{coin}|" + "|".join(active_go)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _fmt_signed_usd(value: float) -> str:
    """Formats a USD amount with explicit leading sign ($0.00 for zero)."""
    rounded = round(value, 2)
    if abs(rounded) < 0.005:
        return "$0.00"
    if rounded < 0:
        return f"-${abs(rounded):.2f}"
    return f"+${rounded:.2f}"


def _effective_opening_spread(
    long_entry: float,
    short_entry: float,
    matched_qty: float,
    cycle_realized_pnl_usd: float,
) -> float:
    """Adjusts raw leg entry spread by any realized PnL from intermediate leg rolls."""
    raw = long_entry - short_entry
    if matched_qty > 0 and abs(cycle_realized_pnl_usd) > 1e-9:
        return raw - (cycle_realized_pnl_usd / matched_qty)
    return raw


def evaluate_scale_in(
    *,
    base_asset: str,
    long_leg: PositionLeg,
    short_leg: PositionLeg,
    long_is_spot: bool,
    matched_qty: float,
    cur_long_rate_8h: float,
    cur_short_rate_8h: float,
    cur_combined_8h_usd: float,
    capacity: PositionCapacity,
    config: AccountStrategyConfig,
    cycle_realized_pnl_usd: float = 0.0,
) -> PositionActionEvaluation:
    """Evaluates scaling into the currently open paired position."""
    long_price = long_leg.bid if long_leg.bid is not None else long_leg.current_price
    short_price = short_leg.bid if short_leg.bid is not None else short_leg.current_price
    is_inverse = (
        long_leg.contract_family == "inverse"
        and short_leg.contract_family == "inverse"
    )

    if config.scale_size_unit == "usd":
        delta_notional = max(100.0, float(config.scale_in_size))
        delta_qty = delta_notional / long_price
    else:
        delta_qty = max(1e-6, float(config.scale_in_size))
        delta_notional = delta_qty * long_price

    if is_inverse:
        gross_usd = (short_price - long_price) * delta_qty
        maker_taker_fee_usd = delta_notional * (
            config.maker_fee_rate + config.taker_fee_rate
        )
        slippage_usd = delta_notional * (config.slippage_bps / 10000.0)
        delta_long_f = -delta_notional * cur_long_rate_8h
        delta_short_f = +delta_notional * cur_short_rate_8h
    else:
        gross_usd = (short_price - long_price) * delta_qty
        maker_taker_fee_usd = (long_price * delta_qty * config.maker_fee_rate) + (
            short_price * delta_qty * config.taker_fee_rate
        )
        slippage_usd = short_price * delta_qty * (config.slippage_bps / 10000.0)
        delta_long_f = (
            0.0 if long_is_spot else -(long_price * delta_qty) * cur_long_rate_8h
        )
        delta_short_f = +(short_price * delta_qty) * cur_short_rate_8h

    net_usd = gross_usd - maker_taker_fee_usd - slippage_usd
    delta_funding_8h = delta_long_f + delta_short_f
    resulting_funding_8h = cur_combined_8h_usd + delta_funding_8h
    resulting_funding_24h = resulting_funding_8h * 3.0

    resulting_qty = matched_qty + delta_qty
    pair_side_notional = (
        max(long_price, short_price) * resulting_qty
    )
    if capacity.used_side_notional_usd > max(long_price, short_price) * matched_qty * 1.05:
        resulting_side_notional = capacity.used_side_notional_usd + delta_notional
    else:
        resulting_side_notional = pair_side_notional
    exceeds_capacity = resulting_side_notional > capacity.max_side_notional_usd + 1e-6
    missing_usd_to_go = 0.0 if net_usd > 0 else abs(net_usd)

    if exceeds_capacity:
        signal: Literal["GO", "WAIT"] = "WAIT"
        reason = (
            f"Navýšenie presiahne limit na stranu (${resulting_side_notional:,.0f} > "
            f"${capacity.max_side_notional_usd:,.0f}); zostáva voľných "
            f"${capacity.remaining_side_notional_usd:,.0f}."
        )
    elif delta_funding_8h > 0 and net_usd > 0:
        signal = "GO"
        missing_usd_to_go = 0.0
        reason = (
            f"Pridaný funding je kladný (+${delta_funding_8h:.2f}/8h) a vstupný gap "
            f"po poplatkoch a slippage pridáva +${net_usd:.2f}."
        )
    elif delta_funding_8h <= 0:
        signal = "WAIT"
        reason = (
            f"Pridaný funding nie je kladný (${delta_funding_8h:+.2f}/8h); "
            f"vstup po poplatkoch je ${net_usd:+.2f}."
        )
    else:
        signal = "WAIT"
        reason = (
            f"Pridaný funding je kladný (+${delta_funding_8h:.2f}/8h), ale vstup "
            f"po poplatkoch a slippage nie je v zisku (${net_usd:+.2f}, chýba ${missing_usd_to_go:.2f})."
        )

    net_rounded = round(net_usd, 2)
    if net_rounded == 0:
        net_rounded = 0.0

    opening_spread = _effective_opening_spread(
        long_leg.entry_price,
        short_leg.entry_price,
        matched_qty,
        cycle_realized_pnl_usd,
    )
    current_spread = long_price - short_price
    projected_opening_spread = (
        ((opening_spread * matched_qty) + (current_spread * delta_qty)) / resulting_qty
        if resulting_qty > 0
        else current_spread
    )

    return PositionActionEvaluation(
        action_type="scale_in",
        execution_mode="maker-taker",
        signal=signal,
        base_asset=base_asset,
        long_exchange=long_leg.exchange,
        long_symbol=long_leg.symbol,
        long_is_spot=long_is_spot,
        long_price=round(long_price, 4),
        long_contract_multiplier=long_leg.contract_multiplier,
        long_contracts=contracts_for_qty(delta_qty, long_leg.contract_multiplier),
        short_exchange=short_leg.exchange,
        short_symbol=short_leg.symbol,
        short_price=round(short_price, 4),
        short_contract_multiplier=short_leg.contract_multiplier,
        short_contracts=contracts_for_qty(delta_qty, short_leg.contract_multiplier),
        current_qty=round(matched_qty, 6),
        delta_qty=round(delta_qty, 6),
        delta_notional_usd=round(delta_notional, 2),
        resulting_qty=round(resulting_qty, 6),
        resulting_side_notional_usd=round(resulting_side_notional, 2),
        exceeds_capacity=exceeds_capacity,
        opening_spread_per_unit=round(opening_spread, 4),
        current_spread_per_unit=round(current_spread, 4),
        projected_opening_spread_per_unit=round(projected_opening_spread, 4),
        gross_usd=round(gross_usd, 2),
        maker_taker_fee_usd=round(maker_taker_fee_usd, 2),
        slippage_usd=round(slippage_usd, 2),
        net_usd=net_rounded,
        missing_usd_to_go=round(missing_usd_to_go, 2),
        current_funding_8h_usd=round(cur_combined_8h_usd, 2),
        delta_funding_8h_usd=round(delta_funding_8h, 2),
        resulting_funding_8h_usd=round(resulting_funding_8h, 2),
        resulting_funding_24h_usd=round(resulting_funding_24h, 2),
        reason=reason,
    )


def evaluate_reduce(
    *,
    base_asset: str,
    long_leg: PositionLeg,
    short_leg: PositionLeg,
    long_is_spot: bool,
    matched_qty: float,
    cur_combined_8h_usd: float,
    config: AccountStrategyConfig,
    cycle_realized_pnl_usd: float = 0.0,
) -> PositionActionEvaluation:
    """Evaluates reducing or closing the currently open paired position (Maker-Taker)."""
    long_exit = long_leg.ask if long_leg.ask is not None else long_leg.current_price
    short_exit = short_leg.ask if short_leg.ask is not None else short_leg.current_price
    is_inverse = (
        long_leg.contract_family == "inverse"
        and short_leg.contract_family == "inverse"
    )

    if is_inverse:
        matched_usd = min(leg_notional_usd(long_leg), leg_notional_usd(short_leg))
        if config.scale_size_unit == "usd":
            raw_usd = max(100.0, float(config.reduce_size))
        else:
            raw_usd = max(1e-6, float(config.reduce_size)) * long_exit
        delta_notional = min(matched_usd, raw_usd)
        delta_qty = delta_notional / long_exit
        entry_fee_usd = delta_notional * (
            config.maker_fee_rate + config.taker_fee_rate
        )
        exit_fee_usd = delta_notional * (
            config.maker_fee_rate + config.taker_fee_rate
        )
        slippage_usd = delta_notional * (config.slippage_bps / 10000.0)
    else:
        if config.scale_size_unit == "usd":
            raw_qty = max(100.0, float(config.reduce_size)) / long_exit
        else:
            raw_qty = max(1e-6, float(config.reduce_size))
        delta_qty = min(matched_qty, raw_qty)
        delta_notional = delta_qty * long_exit
        entry_fee_usd = (long_leg.entry_price * delta_qty * config.maker_fee_rate) + (
            short_leg.entry_price * delta_qty * config.taker_fee_rate
        )
        exit_fee_usd = (long_exit * delta_qty * config.maker_fee_rate) + (
            short_exit * delta_qty * config.taker_fee_rate
        )
        slippage_usd = short_exit * delta_qty * (config.slippage_bps / 10000.0)

    # Arbvantage convention: Δ = Market A (Long/bought) − Market B (Short/sold),
    # adjusted for any realized PnL carried from rolling one leg mid-cycle.
    opening_spread = _effective_opening_spread(
        long_leg.entry_price,
        short_leg.entry_price,
        matched_qty,
        cycle_realized_pnl_usd,
    )
    closing_spread = long_exit - short_exit
    gross_usd = (closing_spread - opening_spread) * delta_qty
    fee_usd = entry_fee_usd + exit_fee_usd
    net_usd = gross_usd - fee_usd - slippage_usd

    ratio = (delta_qty / matched_qty) if matched_qty > 0 else 0.0
    delta_funding_8h = -(cur_combined_8h_usd * ratio)
    resulting_funding_8h = cur_combined_8h_usd + delta_funding_8h
    resulting_funding_24h = resulting_funding_8h * 3.0

    resulting_qty = max(0.0, matched_qty - delta_qty)
    resulting_side_notional = max(long_exit, short_exit) * resulting_qty

    if net_usd >= -1e-9:
        signal: Literal["GO", "WAIT"] = "GO"
        missing_usd_to_go = 0.0
        if net_usd > 0.005:
            if long_is_spot:
                reason = (
                    f"Selling delta (ASK − ASK) redukcie je {_fmt_signed_usd(closing_spread)} "
                    f"(vstup {_fmt_signed_usd(opening_spread)}) a redukcia po poplatkoch a slippage (Maker–Taker) "
                    f"uzamkne zisk +${net_usd:.2f}."
                )
            else:
                reason = (
                    f"Buying delta (ASK − ASK) redukcie je {_fmt_signed_usd(-closing_spread)} "
                    f"(vstup {_fmt_signed_usd(opening_spread)}) a redukcia po poplatkoch a slippage (Maker–Taker) "
                    f"uzamkne zisk +${net_usd:.2f}."
                )
        else:
            reason = (
                f"Redukcia je na break-even ({_fmt_signed_usd(net_usd)}) po poplatkoch a slippage (Maker–Taker)."
            )
    else:
        signal = "WAIT"
        missing_usd_to_go = abs(net_usd)
        needed_per_unit = missing_usd_to_go / delta_qty if delta_qty > 0 else 0.0
        target_spread = closing_spread + needed_per_unit
        if long_is_spot:
            reason = (
                f"Redukcia (Maker–Taker) by teraz bola v strate ({_fmt_signed_usd(net_usd)}); "
                f"Selling delta (ASK − ASK = {_fmt_signed_usd(closing_spread)}) musí stúpnuť o "
                f"${needed_per_unit:.2f}/unit — Roll at {_fmt_signed_usd(target_spread)} or higher pre break-even "
                f"(chýba ${missing_usd_to_go:.2f})."
            )
        else:
            reason = (
                f"Redukcia (Maker–Taker) by teraz bola v strate ({_fmt_signed_usd(net_usd)}); "
                f"Buying delta (ASK − ASK = {_fmt_signed_usd(-closing_spread)}) musí klesnúť o "
                f"${needed_per_unit:.2f}/unit — Roll at {_fmt_signed_usd(-target_spread)} or lower pre break-even "
                f"(chýba ${missing_usd_to_go:.2f})."
            )

    net_rounded = round(net_usd, 2)
    if net_rounded == 0:
        net_rounded = 0.0

    return PositionActionEvaluation(
        action_type="reduce",
        execution_mode="maker-taker",
        signal=signal,
        base_asset=base_asset,
        long_exchange=long_leg.exchange,
        long_symbol=long_leg.symbol,
        long_is_spot=long_is_spot,
        long_price=round(long_exit, 4),
        long_contract_multiplier=long_leg.contract_multiplier,
        long_contracts=contracts_for_qty(delta_qty, long_leg.contract_multiplier),
        short_exchange=short_leg.exchange,
        short_symbol=short_leg.symbol,
        short_price=round(short_exit, 4),
        short_contract_multiplier=short_leg.contract_multiplier,
        short_contracts=contracts_for_qty(delta_qty, short_leg.contract_multiplier),
        current_qty=round(matched_qty, 6),
        delta_qty=round(delta_qty, 6),
        delta_notional_usd=round(delta_notional, 2),
        resulting_qty=round(resulting_qty, 6),
        resulting_side_notional_usd=round(resulting_side_notional, 2),
        exceeds_capacity=False,
        opening_spread_per_unit=round(opening_spread, 4),
        current_spread_per_unit=round(closing_spread, 4),
        gross_usd=round(gross_usd, 2),
        maker_taker_fee_usd=round(fee_usd, 2),
        slippage_usd=round(slippage_usd, 2),
        net_usd=net_rounded,
        missing_usd_to_go=round(missing_usd_to_go, 2),
        current_funding_8h_usd=round(cur_combined_8h_usd, 2),
        delta_funding_8h_usd=round(delta_funding_8h, 2),
        resulting_funding_8h_usd=round(resulting_funding_8h, 2),
        resulting_funding_24h_usd=round(resulting_funding_24h, 2),
        reason=reason,
    )


class BaseStrategy(ABC):
    """Base interface for all ArbAI spread trading strategies."""

    name: str

    @abstractmethod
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
        """Evaluates an account against live markets and returns a WatchdogReport."""

    @abstractmethod
    def evaluate_entries(
        self,
        coin: str,
        markets: list[PerpMarketQuote],
        config: AccountStrategyConfig,
    ) -> tuple[list[EntryOpportunity], list[str]]:
        """Evaluates all candidate opening pairs (sorted) for the given coin and strategy."""
