"""Pure parser converting live api.arbvantage.com JSON payloads into domain models."""

from __future__ import annotations

import time
from typing import Any, Literal

from arbai.models import PerpMarketQuote, PositionLeg, TradingAccount
from arbai.strategies.base import (
    discover_compatible_pairs,
    extract_base_asset,
)

_VENUE_MAP: dict[str, str] = {
    "binance": "Binance",
    "bybit": "Bybit",
    "okx": "OKX",
    "bitget": "Bitget",
    "gate": "Gate.io",
    "gateio": "Gate.io",
    "gate.io": "Gate.io",
    "kucoin": "KuCoin",
    "kucoinfutures": "KuCoin",
    "deribit": "Deribit",
    "kraken": "Kraken",
    "krakenfutures": "Kraken",
}

CANDLES_VENUE_SLUG: dict[str, str] = {
    "Binance": "binance",
    "Bitget": "bitget",
    "Bybit": "bybit",
    "Deribit": "deribit",
    "Gate.io": "gateio",
    "Kraken": "krakenfutures",
    "KuCoin": "kucoinfutures",
    "OKX": "okx",
}


_STABLECOIN_ASSETS = {"USD", "USDT", "USDC", "USDE", "FDUSD", "DAI"}


def normalize_venue(raw: str) -> str:
    """Normalizes exchange identifiers across Arbvantage endpoints."""
    key = raw.strip().lower()
    return _VENUE_MAP.get(key, raw.strip().title())


def has_unlisted_spot_balance(detail_wrap: dict[str, Any]) -> bool:
    """Returns True when an account holds spot coins in balances.coins outside positions."""
    detail = detail_wrap.get("account") or detail_wrap
    for pos in detail.get("positions") or []:
        if (
            str(pos.get("instrument_family") or "").lower() == "spot"
            and abs(float(pos.get("signed_quantity") or 0.0)) >= 1e-12
        ):
            return False
    for coin_row in (detail.get("balances") or {}).get("coins") or []:
        coin = str(coin_row.get("coin") or "").upper()
        if not coin or coin in _STABLECOIN_ASSETS:
            continue
        try:
            qty = float(coin_row.get("wallet") or coin_row.get("total") or 0.0)
        except (TypeError, ValueError):
            continue
        if qty > 1e-8:
            return True
    return False


def needs_account_fills(detail_wrap: dict[str, Any]) -> bool:
    """Returns True when /me/fills is needed (unlisted spot wallet or open cycle realized PnL)."""
    if has_unlisted_spot_balance(detail_wrap):
        return True
    detail = detail_wrap.get("account") or detail_wrap
    has_open_pos = any(
        abs(float(pos.get("signed_quantity") or 0.0)) >= 1e-12
        for pos in (detail.get("positions") or [])
    )
    if not has_open_pos:
        return False
    try:
        realized = float(detail.get("realized_pnl_usd") or 0.0)
    except (TypeError, ValueError):
        realized = 0.0
    try:
        platform_fees = float(detail.get("platform_fees_usd") or 0.0)
    except (TypeError, ValueError):
        platform_fees = 0.0
    return abs(realized) > 1e-6 or abs(platform_fees) > 1e-6


def _compute_cycle_realized_pnl(fills: list[dict[str, Any]]) -> float:
    """Sums net realized PnL (price PnL + fees) from single-leg rolls in the open cycle.

    Paired opening/closing fills discard their own fees/PnL because evaluate_reduce deducts
    flat entry + exit M-T fees directly. Any carried roll PnL+fees scale proportionally on
    paired partial reductions and reset to 0 when all legs return flat.
    """
    if not fills:
        return 0.0
    ordered = sorted(
        fills,
        key=lambda f: (str(f.get("occurred_at") or ""), str(f.get("fill_id") or "")),
    )
    qty_by_leg: dict[tuple[str, str], float] = {}
    hedged_qty = 0.0
    carry_rpnl = 0.0
    pend_l_open = 0.0
    pend_l_open_fee = 0.0
    pend_s_open = 0.0
    pend_s_open_fee = 0.0
    pend_l_close_qty = 0.0
    pend_l_close_rpnl = 0.0
    pend_s_close_qty = 0.0
    pend_s_close_rpnl = 0.0

    def _scale_carry_for_paired_reduce(paired: float) -> None:
        nonlocal hedged_qty, carry_rpnl
        total_l = sum(q for q in qty_by_leg.values() if q > 0)
        total_s = sum(-q for q in qty_by_leg.values() if q < 0)
        prev_h = (
            hedged_qty
            if hedged_qty >= paired - 1e-9
            else max(hedged_qty, min(total_l, total_s) + paired)
        )
        new_h = max(0.0, prev_h - paired)
        carry_rpnl = carry_rpnl * (new_h / prev_h) if prev_h > 1e-9 else 0.0
        hedged_qty = new_h

    for fill in ordered:
        venue = normalize_venue(str(fill.get("venue") or ""))
        symbol = str(fill.get("symbol") or "")
        side = str(fill.get("side") or "").lower()
        if side not in ("buy", "sell"):
            continue
        try:
            sz = abs(float(fill.get("size") or fill.get("wallet_change") or 0.0))
            rpnl = float(fill.get("realized_pnl_usd") or 0.0)
            fee = -abs(float(fill.get("platform_fee_usd") or 0.0))
        except (TypeError, ValueError):
            continue
        if sz <= 1e-12:
            continue

        key = (venue, symbol)
        prev_q = qty_by_leg.get(key, 0.0)
        delta = sz if side == "buy" else -sz
        qty_by_leg[key] = prev_q + delta

        # Split into closing portion (inherits fill rpnl + proportional fee) and opening portion.
        is_long_close = prev_q > 1e-12 and delta < 0
        is_short_close = prev_q < -1e-12 and delta > 0
        if is_long_close or is_short_close:
            close_sz = min(abs(prev_q), sz)
            open_sz = sz - close_sz
        else:
            close_sz = 0.0
            open_sz = sz

        close_fee = fee * (close_sz / sz) if close_sz > 1e-12 else 0.0
        open_fee = fee - close_fee
        close_net = rpnl + close_fee

        if close_sz > 1e-12:
            if is_long_close:
                rolled = min(close_sz, pend_l_open)
                if rolled > 1e-12:
                    close_frac = rolled / close_sz
                    open_frac = rolled / pend_l_open
                    carry_rpnl += close_net * close_frac + pend_l_open_fee * open_frac
                    close_net -= close_net * close_frac
                    pend_l_open_fee -= pend_l_open_fee * open_frac
                    close_sz -= rolled
                    pend_l_open -= rolled
                paired = min(close_sz, pend_s_close_qty)
                if paired > 1e-12:
                    pend_s_close_rpnl = (
                        pend_s_close_rpnl
                        * max(0.0, (pend_s_close_qty - paired) / pend_s_close_qty)
                        if pend_s_close_qty > paired + 1e-12
                        else 0.0
                    )
                    pend_s_close_qty = max(0.0, pend_s_close_qty - paired)
                    close_net = (
                        close_net * max(0.0, (close_sz - paired) / close_sz)
                        if close_sz > paired + 1e-12
                        else 0.0
                    )
                    close_sz = max(0.0, close_sz - paired)
                    _scale_carry_for_paired_reduce(paired)
                if close_sz > 1e-12:
                    pend_l_close_qty += close_sz
                    pend_l_close_rpnl += close_net
            else:
                rolled = min(close_sz, pend_s_open)
                if rolled > 1e-12:
                    close_frac = rolled / close_sz
                    open_frac = rolled / pend_s_open
                    carry_rpnl += close_net * close_frac + pend_s_open_fee * open_frac
                    close_net -= close_net * close_frac
                    pend_s_open_fee -= pend_s_open_fee * open_frac
                    close_sz -= rolled
                    pend_s_open -= rolled
                paired = min(close_sz, pend_l_close_qty)
                if paired > 1e-12:
                    pend_l_close_rpnl = (
                        pend_l_close_rpnl
                        * max(0.0, (pend_l_close_qty - paired) / pend_l_close_qty)
                        if pend_l_close_qty > paired + 1e-12
                        else 0.0
                    )
                    pend_l_close_qty = max(0.0, pend_l_close_qty - paired)
                    close_net = (
                        close_net * max(0.0, (close_sz - paired) / close_sz)
                        if close_sz > paired + 1e-12
                        else 0.0
                    )
                    close_sz = max(0.0, close_sz - paired)
                    _scale_carry_for_paired_reduce(paired)
                if close_sz > 1e-12:
                    pend_s_close_qty += close_sz
                    pend_s_close_rpnl += close_net

        if open_sz > 1e-12:
            is_long_open = delta > 0
            if is_long_open:
                rolled = min(open_sz, pend_l_close_qty)
                if rolled > 1e-12:
                    close_frac = rolled / pend_l_close_qty
                    open_frac = rolled / open_sz
                    carry_rpnl += pend_l_close_rpnl * close_frac + open_fee * open_frac
                    pend_l_close_rpnl -= pend_l_close_rpnl * close_frac
                    open_fee -= open_fee * open_frac
                    pend_l_close_qty -= rolled
                    open_sz -= rolled
                paired = min(open_sz, pend_s_open)
                if paired > 1e-12:
                    # Paired open/scale-in fees are discarded here because evaluate_reduce
                    # already deducts flat entry_fee_usd for the current open legs.
                    pend_s_open_fee = (
                        pend_s_open_fee
                        * max(0.0, (pend_s_open - paired) / pend_s_open)
                        if pend_s_open > paired + 1e-12
                        else 0.0
                    )
                    open_fee = (
                        open_fee * max(0.0, (open_sz - paired) / open_sz)
                        if open_sz > paired + 1e-12
                        else 0.0
                    )
                    hedged_qty += paired
                    pend_s_open = max(0.0, pend_s_open - paired)
                    open_sz = max(0.0, open_sz - paired)
                if open_sz > 1e-12:
                    pend_l_open += open_sz
                    pend_l_open_fee += open_fee
            else:
                rolled = min(open_sz, pend_s_close_qty)
                if rolled > 1e-12:
                    close_frac = rolled / pend_s_close_qty
                    open_frac = rolled / open_sz
                    carry_rpnl += pend_s_close_rpnl * close_frac + open_fee * open_frac
                    pend_s_close_rpnl -= pend_s_close_rpnl * close_frac
                    open_fee -= open_fee * open_frac
                    pend_s_close_qty -= rolled
                    open_sz -= rolled
                paired = min(open_sz, pend_l_open)
                if paired > 1e-12:
                    pend_l_open_fee = (
                        pend_l_open_fee
                        * max(0.0, (pend_l_open - paired) / pend_l_open)
                        if pend_l_open > paired + 1e-12
                        else 0.0
                    )
                    open_fee = (
                        open_fee * max(0.0, (open_sz - paired) / open_sz)
                        if open_sz > paired + 1e-12
                        else 0.0
                    )
                    hedged_qty += paired
                    pend_l_open = max(0.0, pend_l_open - paired)
                    open_sz = max(0.0, open_sz - paired)
                if open_sz > 1e-12:
                    pend_s_open += open_sz
                    pend_s_open_fee += open_fee

        if qty_by_leg and all(abs(q) < 1e-4 for q in qty_by_leg.values()):
            qty_by_leg.clear()
            hedged_qty = 0.0
            carry_rpnl = 0.0
            pend_l_open = 0.0
            pend_l_open_fee = 0.0
            pend_s_open = 0.0
            pend_s_open_fee = 0.0
            pend_l_close_qty = 0.0
            pend_l_close_rpnl = 0.0
            pend_s_close_qty = 0.0
            pend_s_close_rpnl = 0.0

    return round(carry_rpnl, 4)


def _reconstruct_spot_from_fills(
    fills: list[dict[str, Any]], coin: str
) -> tuple[str | None, str | None, str | None, float | None]:
    """Computes spot venue, symbol, quote asset, and avg entry price from chronological fills."""
    relevant = [
        f
        for f in fills
        if str(f.get("instrument_family") or "").lower() == "spot"
        and (
            str(f.get("wallet_coin") or "").upper() == coin
            or str(f.get("symbol") or "").upper().startswith(f"{coin}/")
        )
    ]
    if not relevant:
        return None, None, None, None

    relevant.sort(key=lambda f: (str(f.get("occurred_at") or ""), str(f.get("fill_id") or "")))

    net_qty = 0.0
    total_cost = 0.0
    last_venue: str | None = None
    last_symbol: str | None = None
    last_quote: str | None = None

    for fill in relevant:
        side = str(fill.get("side") or "").lower()
        try:
            qty = abs(float(fill.get("size") or fill.get("wallet_change") or 0.0))
            price = float(fill.get("price") or 0.0)
            notional = abs(float(fill.get("notional") or 0.0))
        except (TypeError, ValueError):
            continue
        if qty <= 1e-12 or price <= 0:
            continue
        cost = notional if notional > 0 else qty * price
        if side == "buy":
            total_cost += cost
            net_qty += qty
            raw_venue = str(fill.get("venue") or "").strip()
            last_venue = normalize_venue(raw_venue) if raw_venue else last_venue
            last_symbol = str(fill.get("symbol") or last_symbol or "")
            raw_quote = str(fill.get("quote_asset") or "").upper()
            if not raw_quote and last_symbol and "/" in last_symbol:
                raw_quote = last_symbol.split("/")[1].split(":")[0].upper()
            last_quote = raw_quote or last_quote
        elif side == "sell":
            if net_qty > 1e-12:
                avg_px = total_cost / net_qty
                net_qty = max(0.0, net_qty - qty)
                total_cost = net_qty * avg_px if net_qty > 1e-9 else 0.0
            if net_qty <= 1e-9:
                net_qty = 0.0
                total_cost = 0.0

    if net_qty <= 1e-9 or total_cost <= 0 or not last_venue or not last_symbol:
        return None, None, None, None
    return last_venue, last_symbol, last_quote, total_cost / net_qty


def _reconstruct_spot_leg_from_balances(
    *,
    detail: dict[str, Any],
    short_leg: PositionLeg | None,
    fills: list[dict[str, Any]],
    by_venue_symbol: dict[tuple[str, str], dict[str, Any]],
    quote_by_key: dict[tuple[str, str], PerpMarketQuote],
    live_ws: dict[tuple[str, str], dict[str, Any]],
) -> PositionLeg | None:
    """Builds a spot long PositionLeg from Arbvantage's balances.coins + fills/WS."""
    coins = (detail.get("balances") or {}).get("coins") or []
    if not coins:
        return None

    preferred_base = (
        short_leg.symbol.split("/")[0].upper()
        if short_leg is not None and "/" in short_leg.symbol
        else None
    )

    candidates: list[tuple[bool, float, str, float, float]] = []
    for row in coins:
        coin = str(row.get("coin") or "").upper()
        if not coin or coin in _STABLECOIN_ASSETS:
            continue
        try:
            qty = float(row.get("wallet") or row.get("total") or 0.0)
            val_usd = float(row.get("value_usd") or 0.0)
            bal_px = float(row.get("price_usd") or 0.0)
        except (TypeError, ValueError):
            continue
        if qty > 1e-8:
            candidates.append((coin == preferred_base, val_usd, coin, qty, bal_px))

    if not candidates:
        return None

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    _, _, coin, qty, bal_px = candidates[0]

    venue, symbol, quote_currency, entry_price = _reconstruct_spot_from_fills(fills, coin)

    if not quote_currency or entry_price is None:
        neg_stables: list[tuple[int, float, str, float]] = []
        for row in coins:
            sc = str(row.get("coin") or "").upper()
            if sc not in _STABLECOIN_ASSETS:
                continue
            try:
                w = float(row.get("wallet") or row.get("total") or 0.0)
            except (TypeError, ValueError):
                continue
            if w < -1.0:
                prio = 2 if sc in ("USD", "USDC") else 1
                neg_stables.append((prio, abs(w), sc, abs(w)))
        if neg_stables:
            neg_stables.sort(key=lambda item: (item[0], item[1]), reverse=True)
            _, _, inferred_quote, abs_debt = neg_stables[0]
            quote_currency = quote_currency or inferred_quote
            if entry_price is None and qty > 0:
                entry_price = abs_debt / qty

    quote_currency = (quote_currency or "USD").upper()
    if entry_price is None or entry_price <= 0:
        entry_price = bal_px if bal_px > 0 else 0.0

    if not venue or not symbol:
        for (cat_venue, cat_sym), inst in by_venue_symbol.items():
            if (
                str(inst.get("family") or "").lower() == "spot"
                and str(inst.get("base_asset") or "").upper() == coin
                and str(inst.get("quote_asset") or "").upper() == quote_currency
            ):
                venue, symbol = cat_venue, cat_sym
                break
        if not venue or not symbol:
            venue = venue or "Spot Wallet"
            symbol = symbol or f"{coin}/{quote_currency}"

    bid: float | None = None
    ask: float | None = None
    current_price: float | None = None
    price_source: Literal["live_book", "mark", "candle"] = "mark"

    spot_ws = live_ws.get((venue, symbol))
    if spot_ws is not None and spot_ws.get("market_type") in ("spot", None):
        try:
            ws_bid = float(spot_ws.get("bid") or 0.0)
            ws_ask = float(spot_ws.get("ask") or 0.0)
            if ws_bid > 0 and ws_ask > 0:
                bid = ws_bid
                ask = ws_ask
                current_price = (ws_bid + ws_ask) / 2.0
                price_source = "live_book"
        except (TypeError, ValueError):
            bid = None
            ask = None
            current_price = None

    if current_price is None:
        spot_q = quote_by_key.get((venue, symbol))
        if spot_q is not None and spot_q.price > 0:
            bid = spot_q.bid
            ask = spot_q.ask
            current_price = spot_q.price
            price_source = spot_q.price_source

    if current_price is None or current_price <= 0:
        current_price = bal_px if bal_px > 0 else entry_price

    if entry_price <= 0:
        entry_price = current_price

    return PositionLeg(
        exchange=venue,
        symbol=symbol,
        quote_currency=quote_currency,
        contract_family="spot",
        contract_multiplier=1.0,
        side="long",
        quantity=round(qty, 10),
        entry_price=entry_price,
        current_price=current_price,
        bid=bid,
        ask=ask,
        price_source=price_source,
        funding_rate=0.0,
        funding_interval_hours=8.0,
        next_funding_countdown_sec=0,
    )


def parse_arbvantage_payloads(
    *,
    me_accounts_body: dict[str, Any],
    catalog_body: dict[str, Any],
    account_details_by_id: dict[str, dict[str, Any]],
    funding_rates_body: dict[str, Any],
    fallback_prices: dict[tuple[str, str], float] | None = None,
    ws_quotes: dict[tuple[str, str], dict[str, Any]] | None = None,
    account_fills_by_id: dict[str, list[dict[str, Any]]] | None = None,
    now_epoch_sec: float | None = None,
) -> tuple[list[TradingAccount], list[PerpMarketQuote], list[str]]:
    """Parses Arbvantage API responses into TradingAccount and PerpMarketQuote lists."""
    now_sec = float(now_epoch_sec if now_epoch_sec is not None else time.time())
    fb_prices = fallback_prices or {}
    live_ws = ws_quotes or {}
    fills_by_id = account_fills_by_id or {}
    warnings: list[str] = []

    by_inst_id: dict[str, dict[str, Any]] = {}
    by_venue_symbol: dict[tuple[str, str], dict[str, Any]] = {}
    disabled_perps: set[tuple[str, str]] = set()
    for inst in catalog_body.get("instruments") or []:
        inst_id = inst.get("canonical_instrument_id")
        if inst_id:
            by_inst_id[inst_id] = inst
        venue = normalize_venue(str(inst.get("venue") or ""))
        symbol = str(inst.get("symbol") or "")
        if venue and symbol:
            by_venue_symbol[(venue, symbol)] = inst
        family = str(inst.get("family") or "")
        is_enabled_perp = (
            bool(inst.get("enabled", True))
            and family in ("linear", "inverse")
            and inst.get("expiry_at") is None
        )
        if venue and symbol and not is_enabled_perp and family in ("linear", "inverse"):
            disabled_perps.add((venue, symbol))

    markets: list[PerpMarketQuote] = []
    quote_by_key: dict[tuple[str, str], PerpMarketQuote] = {}
    skipped_no_price: list[tuple[str, str]] = []

    for rate in funding_rates_body.get("rates") or []:
        venue = normalize_venue(str(rate.get("exchange") or ""))
        symbol = str(rate.get("symbol") or "")
        if not venue or not symbol or (venue, symbol) in disabled_perps:
            continue

        base_asset = str(rate.get("base") or "").upper()
        family: Literal["linear", "inverse"] = (
            "inverse" if rate.get("inverse") else "linear"
        )

        ws = live_ws.get((venue, symbol))
        if ws is not None and ws.get("market_type") == "spot":
            ws = None
        bid: float | None = None
        ask: float | None = None
        price: float | None = None
        price_source: Literal["live_book", "mark", "candle"] = "mark"
        funding_rate = float(rate.get("funding_rate") or 0.0)
        next_ms: Any = rate.get("next_funding_at")

        if ws is not None:
            try:
                ws_bid = float(ws.get("bid") or 0.0)
                ws_ask = float(ws.get("ask") or 0.0)
                if ws_bid > 0 and ws_ask > 0:
                    bid = ws_bid
                    ask = ws_ask
                    price = (ws_bid + ws_ask) / 2.0
                    price_source = "live_book"
                    if ws.get("funding_rate") is not None:
                        funding_rate = float(ws["funding_rate"])
                    if ws.get("next_funding_ts") is not None:
                        next_ms = ws["next_funding_ts"]
            except (TypeError, ValueError):
                bid = None
                ask = None
                price = None

        if price is None:
            raw_price = rate.get("mark_price")
            if raw_price is not None:
                try:
                    parsed = float(raw_price)
                    if parsed > 0:
                        price = parsed
                        price_source = "mark"
                except (TypeError, ValueError):
                    price = None

        if price is None:
            fb_px = fb_prices.get((venue, symbol))
            if fb_px is not None and fb_px > 0:
                price = float(fb_px)
                price_source = "candle"

        if price is None or price <= 0:
            if family == "linear":
                skipped_no_price.append((base_asset, f"{venue} {symbol}"))
            continue

        countdown_sec = 0
        if next_ms is not None:
            try:
                countdown_sec = max(0, int((float(next_ms) / 1000.0) - now_sec))
            except (TypeError, ValueError):
                countdown_sec = 0

        inst_meta = by_venue_symbol.get((venue, symbol)) or {}
        try:
            perp_mult = float(inst_meta.get("contract_multiplier") or 1.0)
        except (TypeError, ValueError):
            perp_mult = 1.0
        if perp_mult <= 0:
            perp_mult = 1.0

        quote = PerpMarketQuote(
            exchange=venue,
            symbol=symbol,
            base_asset=base_asset,
            quote_currency=str(rate.get("quote") or "").upper(),
            contract_family=family,
            contract_multiplier=perp_mult,
            price=price,
            bid=bid,
            ask=ask,
            price_source=price_source,
            funding_rate=funding_rate,
            funding_interval_hours=float(rate.get("interval_hours") or 8.0),
            next_funding_countdown_sec=countdown_sec,
        )
        markets.append(quote)
        quote_by_key[(venue, symbol)] = quote

    # Emit enabled spot market quotes for Spot-Perp entry evaluation
    for inst in catalog_body.get("instruments") or []:
        if str(inst.get("family") or "").lower() != "spot":
            continue
        if not bool(inst.get("enabled", True)):
            continue
        venue = normalize_venue(str(inst.get("venue") or ""))
        symbol = str(inst.get("symbol") or "")
        base_asset = str(inst.get("base_asset") or "").upper()
        quote_ccy = str(inst.get("quote_asset") or "").upper()
        if not venue or not symbol or not base_asset or (venue, symbol) in quote_by_key:
            continue

        spot_bid: float | None = None
        spot_ask: float | None = None
        spot_price: float | None = None
        spot_price_source: Literal["live_book", "mark", "candle"] = "candle"

        ws = live_ws.get((venue, symbol))
        if ws is not None and ws.get("market_type") in ("spot", None):
            try:
                ws_bid = float(ws.get("bid") or 0.0)
                ws_ask = float(ws.get("ask") or 0.0)
                if ws_bid > 0 and ws_ask > 0:
                    spot_bid = ws_bid
                    spot_ask = ws_ask
                    spot_price = (ws_bid + ws_ask) / 2.0
                    spot_price_source = "live_book"
            except (TypeError, ValueError):
                spot_bid = None
                spot_ask = None
                spot_price = None

        if spot_price is None:
            fb_px = fb_prices.get((venue, symbol))
            if fb_px is not None and fb_px > 0:
                spot_price = float(fb_px)
                spot_price_source = "candle"

        if spot_price is None or spot_price <= 0:
            continue

        try:
            spot_mult = float(inst.get("contract_multiplier") or 1.0)
        except (TypeError, ValueError):
            spot_mult = 1.0
        if spot_mult <= 0:
            spot_mult = 1.0

        spot_quote = PerpMarketQuote(
            exchange=venue,
            symbol=symbol,
            base_asset=base_asset,
            quote_currency=quote_ccy,
            contract_family="spot",
            contract_multiplier=spot_mult,
            price=spot_price,
            bid=spot_bid,
            ask=spot_ask,
            price_source=spot_price_source,
            funding_rate=0.0,
            funding_interval_hours=8.0,
            next_funding_countdown_sec=0,
        )
        markets.append(spot_quote)
        quote_by_key[(venue, symbol)] = spot_quote

    raw_accounts = me_accounts_body.get("accounts") or []
    active_items = [
        item
        for item in raw_accounts
        if str((item.get("account") or {}).get("status") or "").upper() == "ACTIVE"
    ]
    selected_items = active_items if active_items else raw_accounts

    accounts: list[TradingAccount] = []
    for item in selected_items:
        acc_meta = item.get("account") or {}
        account_id = str(acc_meta.get("account_id") or "")
        if not account_id:
            continue

        detail_wrap = account_details_by_id.get(account_id) or {}
        detail = detail_wrap.get("account") or detail_wrap

        run_id = acc_meta.get("run_id")
        run_suffix = f" (Run {run_id})" if run_id is not None else ""
        name = f"Arbvantage #{account_id}{run_suffix}"

        equity = float(
            detail.get("equity_usd") or acc_meta.get("equity_usd") or 0.0
        )
        balance = float(item.get("balance_usd") or equity)
        open_pnl = float(
            detail.get("unrealized_pnl_usd") or item.get("profit_usd") or 0.0
        )

        all_positions: list[PositionLeg] = []

        for pos in detail.get("positions") or []:
            signed_qty = float(pos.get("signed_quantity") or 0.0)
            if abs(signed_qty) < 1e-12:
                continue

            inst = by_inst_id.get(str(pos.get("canonical_instrument_id") or ""))
            venue = normalize_venue(
                str((inst or {}).get("venue") or pos.get("venue") or "Unknown")
            )
            symbol = str((inst or {}).get("symbol") or pos.get("symbol") or "UNKNOWN")
            if inst is None:
                inst = by_venue_symbol.get((venue, symbol), {})

            raw_mult = (
                inst.get("contract_multiplier")
                or pos.get("contract_multiplier")
                or 1.0
            )
            try:
                contract_multiplier = float(raw_mult)
            except (TypeError, ValueError):
                contract_multiplier = 1.0
            if contract_multiplier <= 0:
                contract_multiplier = 1.0

            quote_currency = str(
                inst.get("quote_asset")
                or (symbol.split("/")[1].split(":")[0] if "/" in symbol else "USD")
            ).upper()
            raw_family = str(
                inst.get("family") or pos.get("instrument_family") or "linear"
            ).lower()
            if raw_family == "inverse":
                family: Literal["linear", "inverse", "spot"] = "inverse"
            elif raw_family == "spot":
                family = "spot"
            else:
                family = "linear"

            side: Literal["long", "short"] = "long" if signed_qty > 0 else "short"
            entry_price = float(pos.get("average_entry_price") or 0.0)
            usd_notional: float | None = None

            if family == "inverse":
                raw_notional = abs(signed_qty * contract_multiplier)
                if raw_notional < 1e-9:
                    continue
                live_quote = quote_by_key.get((venue, symbol))
                if live_quote is not None:
                    current_price = live_quote.price
                    bid = live_quote.bid
                    ask = live_quote.ask
                    price_source = live_quote.price_source
                    funding_rate = live_quote.funding_rate
                    interval_hours = live_quote.funding_interval_hours
                    countdown_sec = live_quote.next_funding_countdown_sec
                else:
                    unrealized = float(pos.get("unrealized_pnl_usd") or 0.0)
                    derived = entry_price
                    if entry_price > 0 and raw_notional > 0 and abs(unrealized) < raw_notional * 0.9:
                        denom = (
                            1.0 - (unrealized / raw_notional)
                            if side == "long"
                            else 1.0 + (unrealized / raw_notional)
                        )
                        if denom > 0.05:
                            derived = entry_price / denom
                    current_price = derived if derived > 0 else entry_price
                    bid = None
                    ask = None
                    price_source = "mark"
                    funding_rate = 0.0
                    interval_hours = 8.0
                    countdown_sec = 0
                ref_px = current_price if current_price > 0 else (entry_price or 1.0)
                leg_qty = round(raw_notional / ref_px, 6)
                usd_notional = round(raw_notional, 2)
            else:
                signed_base_qty = round(signed_qty * contract_multiplier, 10)
                if abs(signed_base_qty) < 1e-12:
                    continue
                leg_qty = abs(signed_base_qty)
                if family == "spot":
                    funding_rate = 0.0
                    interval_hours = 8.0
                    countdown_sec = 0
                    bid = None
                    ask = None
                    current_price = None
                    price_source = "mark"
                    spot_ws = live_ws.get((venue, symbol))
                    if spot_ws is not None and spot_ws.get("market_type") in ("spot", None):
                        try:
                            ws_bid = float(spot_ws.get("bid") or 0.0)
                            ws_ask = float(spot_ws.get("ask") or 0.0)
                            if ws_bid > 0 and ws_ask > 0:
                                bid = ws_bid
                                ask = ws_ask
                                current_price = (ws_bid + ws_ask) / 2.0
                                price_source = "live_book"
                        except (TypeError, ValueError):
                            bid = None
                            ask = None
                            current_price = None
                    if current_price is None:
                        unrealized = float(pos.get("unrealized_pnl_usd") or 0.0)
                        derived = entry_price + (unrealized / signed_base_qty)
                        current_price = derived if derived > 0 else entry_price
                else:
                    live_quote = quote_by_key.get((venue, symbol))
                    if live_quote is not None:
                        current_price = live_quote.price
                        bid = live_quote.bid
                        ask = live_quote.ask
                        price_source = live_quote.price_source
                        funding_rate = live_quote.funding_rate
                        interval_hours = live_quote.funding_interval_hours
                        countdown_sec = live_quote.next_funding_countdown_sec
                    else:
                        unrealized = float(pos.get("unrealized_pnl_usd") or 0.0)
                        derived = entry_price + (unrealized / signed_base_qty)
                        current_price = derived if derived > 0 else entry_price
                        bid = None
                        ask = None
                        price_source = "mark"
                        funding_rate = 0.0
                        interval_hours = 8.0
                        countdown_sec = 0

            leg = PositionLeg(
                exchange=venue,
                symbol=symbol,
                quote_currency=quote_currency,
                contract_family=family,
                contract_multiplier=contract_multiplier,
                side=side,
                quantity=leg_qty,
                usd_notional=usd_notional,
                entry_price=entry_price,
                current_price=current_price,
                bid=bid,
                ask=ask,
                price_source=price_source,
                funding_rate=funding_rate,
                funding_interval_hours=interval_hours,
                next_funding_countdown_sec=countdown_sec,
            )
            all_positions.append(leg)

        has_spot_long = any(
            p.side == "long" and p.contract_family == "spot" for p in all_positions
        )
        if not has_spot_long:
            short_hint = next((p for p in all_positions if p.side == "short"), None)
            reconstructed = _reconstruct_spot_leg_from_balances(
                detail=detail,
                short_leg=short_hint,
                fills=fills_by_id.get(account_id) or [],
                by_venue_symbol=by_venue_symbol,
                quote_by_key=quote_by_key,
                live_ws=live_ws,
            )
            if reconstructed is not None:
                all_positions.append(reconstructed)

        compat_pairs = discover_compatible_pairs(all_positions)
        if compat_pairs:
            long_leg: PositionLeg | None = compat_pairs[0][0]
            short_leg: PositionLeg | None = compat_pairs[0][1]
        else:
            long_leg = next((p for p in all_positions if p.side == "long"), None)
            short_leg = next((p for p in all_positions if p.side == "short"), None)

        cycle_rpnl = (
            _compute_cycle_realized_pnl(fills_by_id.get(account_id) or [])
            if all_positions
            else 0.0
        )

        accounts.append(
            TradingAccount(
                account_id=account_id,
                name=name,
                equity=round(equity, 2),
                balance=round(balance, 2),
                open_pnl=round(open_pnl, 2),
                cycle_realized_pnl_usd=cycle_rpnl,
                long_leg=long_leg,
                short_leg=short_leg,
                positions=all_positions,
            )
        )

    active_bases: set[str] = set()
    for acc in accounts:
        for leg in acc.positions:
            active_bases.add(extract_base_asset(leg.symbol))

    relevant_skipped = sorted(
        {
            label
            for base_asset, label in skipped_no_price
            if base_asset in active_bases
        }
    )
    if relevant_skipped:
        warnings.append(
            "Bez aktuálnej ceny (vynechané zo skenera): "
            + ", ".join(relevant_skipped)
        )

    return accounts, markets, warnings
