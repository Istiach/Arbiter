"""Unit tests for 20x capacity, Scale-In, Reduce, and coin/USD/contract sizing."""

from __future__ import annotations

import pytest

from arbai.models import (
    AccountStrategyConfig,
    PerpMarketQuote,
    PositionLeg,
    TradingAccount,
)
from arbai.sources.arbvantage_parser import (
    _compute_cycle_realized_pnl,
    parse_arbvantage_payloads,
)
from arbai.strategies.base import compute_capacity, evaluate_reduce, evaluate_scale_in
from arbai.strategies.perp_perp_rolling import PerpPerpRollingStrategy


def _paired_account(
    *,
    equity: float = 10000.0,
    qty: float = 1.0,
    long_entry: float = 45000.0,
    long_bid: float = 45000.0,
    long_ask: float = 45001.0,
    long_rate: float = -0.000050,
    short_entry: float = 45050.0,
    short_bid: float = 45060.0,
    short_ask: float = 45061.0,
    short_rate: float = 0.000100,
    short_mult: float = 0.001,
) -> TradingAccount:
    return TradingAccount(
        account_id="303",
        name="Test #303",
        equity=equity,
        balance=equity,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Deribit",
            symbol="BTC/USDC",
            quote_currency="USDC",
            contract_family="spot",
            contract_multiplier=1.0,
            side="long",
            quantity=qty,
            entry_price=long_entry,
            current_price=(long_bid + long_ask) / 2.0,
            bid=long_bid,
            ask=long_ask,
            price_source="live_book",
            funding_rate=long_rate,
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange="KuCoin",
            symbol="BTC/USDT:USDT",
            quote_currency="USDT",
            contract_family="linear",
            contract_multiplier=short_mult,
            side="short",
            quantity=qty,
            entry_price=short_entry,
            current_price=(short_bid + short_ask) / 2.0,
            bid=short_bid,
            ask=short_ask,
            price_source="live_book",
            funding_rate=short_rate,
            funding_interval_hours=8.0,
        ),
    )


def test_compute_capacity_20x_per_side() -> None:
    acc = _paired_account(equity=10000.0, qty=1.0, long_bid=45000.0, long_ask=45000.0, short_bid=45000.0, short_ask=45000.0)
    cap = compute_capacity(acc, ref_price=45000.0, base_asset="BTC")

    assert cap.leverage_per_side == 20.0
    assert cap.max_side_notional_usd == pytest.approx(200000.0)
    assert cap.used_side_notional_usd == pytest.approx(45000.0)
    assert cap.remaining_side_notional_usd == pytest.approx(155000.0)
    assert cap.used_pct == pytest.approx(22.5)
    assert cap.remaining_coin_qty == pytest.approx(155000.0 / 45000.0, abs=1e-4)

    # Custom manual limit (e.g. $120,000 per side)
    cap_custom = compute_capacity(
        acc, ref_price=45000.0, base_asset="BTC", max_side_notional_usd=120000.0
    )
    assert cap_custom.leverage_per_side == pytest.approx(12.0)
    assert cap_custom.max_side_notional_usd == pytest.approx(120000.0)
    assert cap_custom.remaining_side_notional_usd == pytest.approx(75000.0)
    assert cap_custom.used_pct == pytest.approx(37.5)


def test_scale_in_go_wait_and_capacity_limit() -> None:
    # Gap +$60/BTC -> 0.5 BTC = +$30 gross, taker fee ~$6.76 -> net +$23.24 > 0, funding +$2.25 -> GO
    acc = _paired_account(
        equity=10000.0,
        qty=1.0,
        long_bid=45000.0,
        long_ask=45001.0,
        short_bid=45060.0,
        short_ask=45061.0,
        short_rate=0.000100,
    )
    cap = compute_capacity(acc, ref_price=45000.0, base_asset="BTC")
    cfg_coin = AccountStrategyConfig(
        account_id="303",
        slippage_bps=0.0,
        scale_size_unit="coin",
        scale_in_size=0.5,
    )
    res_go = evaluate_scale_in(
        base_asset="BTC",
        long_leg=acc.long_leg,  # type: ignore[arg-type]
        short_leg=acc.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_long_rate_8h=0.0,
        cur_short_rate_8h=0.000100,
        cur_combined_8h_usd=4.51,
        capacity=cap,
        config=cfg_coin,
    )
    assert res_go.signal == "GO"
    assert res_go.execution_mode == "maker-taker"
    assert res_go.delta_qty == pytest.approx(0.5)
    assert res_go.resulting_qty == pytest.approx(1.5)
    assert res_go.long_contracts is None
    assert res_go.short_contracts == pytest.approx(500.0)
    assert res_go.opening_spread_per_unit == pytest.approx(-50.0)
    assert res_go.current_spread_per_unit == pytest.approx(-60.0)
    assert res_go.projected_opening_spread_per_unit == pytest.approx(
        (-50.0 * 1.0 + -60.0 * 0.5) / 1.5, abs=1e-4
    )
    assert res_go.net_usd > 0
    assert res_go.exceeds_capacity is False

    # USD unit sizing
    cfg_usd = AccountStrategyConfig(
        account_id="303",
        slippage_bps=0.0,
        scale_size_unit="usd",
        scale_in_size=45000.0,
    )
    res_usd = evaluate_scale_in(
        base_asset="BTC",
        long_leg=acc.long_leg,  # type: ignore[arg-type]
        short_leg=acc.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_long_rate_8h=0.0,
        cur_short_rate_8h=0.000100,
        cur_combined_8h_usd=4.51,
        capacity=cap,
        config=cfg_usd,
    )
    assert res_usd.signal == "GO"
    assert res_usd.delta_qty == pytest.approx(1.0)
    assert res_usd.short_contracts == pytest.approx(1000.0)

    # Exceeds $200k per-side limit (adding 4.0 BTC to 1.0 BTC = 5.0 BTC * $45k = $225k > $200k) -> WAIT
    cfg_over = AccountStrategyConfig(
        account_id="303",
        slippage_bps=0.0,
        scale_size_unit="coin",
        scale_in_size=4.0,
    )
    res_over = evaluate_scale_in(
        base_asset="BTC",
        long_leg=acc.long_leg,  # type: ignore[arg-type]
        short_leg=acc.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_long_rate_8h=0.0,
        cur_short_rate_8h=0.000100,
        cur_combined_8h_usd=4.51,
        capacity=cap,
        config=cfg_over,
    )
    assert res_over.signal == "WAIT"
    assert res_over.exceeds_capacity is True

    # Lower custom manual limit ($60k per side) blocks even +0.5 BTC (total 1.5 BTC * $45k = $67.5k > $60k)
    cap_60k = compute_capacity(
        acc, ref_price=45000.0, base_asset="BTC", max_side_notional_usd=60000.0
    )
    res_custom_over = evaluate_scale_in(
        base_asset="BTC",
        long_leg=acc.long_leg,  # type: ignore[arg-type]
        short_leg=acc.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_long_rate_8h=0.0,
        cur_short_rate_8h=0.000100,
        cur_combined_8h_usd=4.51,
        capacity=cap_60k,
        config=cfg_coin,
    )
    assert res_custom_over.signal == "WAIT"
    assert res_custom_over.exceeds_capacity is True

    # Negative funding -> WAIT even if gap is profitable
    res_neg_f = evaluate_scale_in(
        base_asset="BTC",
        long_leg=acc.long_leg,  # type: ignore[arg-type]
        short_leg=acc.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_long_rate_8h=0.0,
        cur_short_rate_8h=-0.000100,
        cur_combined_8h_usd=-4.51,
        capacity=cap,
        config=cfg_coin,
    )
    assert res_neg_f.signal == "WAIT"


def test_reduce_requires_breakeven_or_profit_and_clamps_to_zero() -> None:
    # Opened at spread -$50 (45000 - 45050). Currently narrowed to -$10 (long_ask=45001 - short_ask=45011):
    # Maker-Taker uses long_ask=45001 (SELL Maker 0%) and short_ask=45011 (BUY Taker 0.03% + 1 bps slippage):
    # gross captured = (-10 - (-50)) * 0.5 = +$20.00, fee ~$6.75, slippage ~$2.25 -> net +$11.00 -> GO
    acc_profit = _paired_account(
        qty=1.0,
        long_entry=45000.0,
        short_entry=45050.0,
        long_bid=45000.0,
        long_ask=45001.0,
        short_bid=45010.0,
        short_ask=45011.0,
    )
    cfg = AccountStrategyConfig(
        account_id="303",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=1.0,
        scale_size_unit="coin",
        reduce_size=0.5,
    )
    red_go = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc_profit.long_leg,  # type: ignore[arg-type]
        short_leg=acc_profit.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_combined_8h_usd=4.50,
        config=cfg,
    )
    assert red_go.signal == "GO"
    assert red_go.execution_mode == "maker-taker"
    assert red_go.long_price == pytest.approx(45001.0)
    assert red_go.short_price == pytest.approx(45011.0)
    assert red_go.opening_spread_per_unit == pytest.approx(-50.0)
    assert red_go.current_spread_per_unit == pytest.approx(-10.0)
    assert red_go.projected_opening_spread_per_unit is None
    assert red_go.maker_taker_fee_usd == pytest.approx(13.51, abs=0.02)
    assert red_go.slippage_usd == pytest.approx(2.25, abs=0.01)
    assert red_go.gross_usd == pytest.approx(20.0)
    assert red_go.net_usd == pytest.approx(4.24, abs=0.02)
    assert red_go.resulting_qty == pytest.approx(0.5)
    assert red_go.resulting_funding_8h_usd == pytest.approx(2.25)

    # Opening spread == closing spread (-$50 -> -$50) WITH Maker-Taker fee+slippage -> WAIT (would lose fee+slippage)
    acc_be = _paired_account(
        qty=1.0,
        long_entry=45000.0,
        short_entry=45050.0,
        long_bid=44999.0,
        long_ask=45000.0,
        short_bid=45049.0,
        short_ask=45050.0,
    )
    red_flat_spread_wait = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc_be.long_leg,  # type: ignore[arg-type]
        short_leg=acc_be.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_combined_8h_usd=4.50,
        config=AccountStrategyConfig(
            account_id="303",
            maker_fee_rate=0.0,
            taker_fee_rate=0.0003,
            slippage_bps=1.0,
            scale_size_unit="coin",
            reduce_size=2.0,  # Clamps to matched_qty=1.0
        ),
    )
    assert red_flat_spread_wait.signal == "WAIT"
    assert red_flat_spread_wait.execution_mode == "maker-taker"
    assert red_flat_spread_wait.maker_taker_fee_usd == pytest.approx(27.03, abs=0.02)
    assert red_flat_spread_wait.slippage_usd == pytest.approx(4.51, abs=0.02)
    assert red_flat_spread_wait.net_usd < 0
    assert red_flat_spread_wait.delta_qty == pytest.approx(1.0)
    assert red_flat_spread_wait.resulting_qty == pytest.approx(0.0)
    assert red_flat_spread_wait.resulting_funding_8h_usd == pytest.approx(0.0)

    # Exact $0.00 break-even when taker fee & slippage are 0 -> GO
    red_zero_cost_be = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc_be.long_leg,  # type: ignore[arg-type]
        short_leg=acc_be.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_combined_8h_usd=4.50,
        config=AccountStrategyConfig(
            account_id="303",
            maker_fee_rate=0.0,
            taker_fee_rate=0.0,
            slippage_bps=0.0,
            scale_size_unit="coin",
            reduce_size=1.0,
        ),
    )
    assert red_zero_cost_be.signal == "GO"
    assert red_zero_cost_be.net_usd == pytest.approx(0.0)

    # Widened spread (-$50 -> -$61) -> WAIT
    acc_loss = _paired_account(
        qty=1.0,
        long_entry=45000.0,
        short_entry=45050.0,
        long_bid=45000.0,
        long_ask=45001.0,
        short_bid=45060.0,
        short_ask=45062.0,
    )
    red_wait = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc_loss.long_leg,  # type: ignore[arg-type]
        short_leg=acc_loss.short_leg,  # type: ignore[arg-type]
        long_is_spot=True,
        matched_qty=1.0,
        cur_combined_8h_usd=4.50,
        config=cfg,
    )
    assert red_wait.signal == "WAIT"
    assert red_wait.opening_spread_per_unit == pytest.approx(-50.0)
    assert red_wait.current_spread_per_unit == pytest.approx(-61.0)
    assert red_wait.net_usd < 0
    assert red_wait.missing_usd_to_go == pytest.approx(abs(red_wait.net_usd))
    assert "pre break-even" in red_wait.reason


def test_reduce_adjusts_opening_spread_for_post_roll_realized_pnl() -> None:
    # Account #360 regression: Bitget Long entered @ 45482.70, then Short rolled OKX->KuCoin
    # with -$381.55 realized loss as BTC rose; new KuCoin Short entry_price is 45644.61.
    # Raw spread looks like -$161.91, but real effective opening spread is -$66.5225.
    acc = _paired_account(
        qty=4.0,
        long_entry=45482.70,
        short_entry=45644.61,
        long_bid=45824.80,
        long_ask=45824.83,
        short_bid=45888.40,
        short_ask=45888.48,
    )
    red = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc.long_leg,  # type: ignore[arg-type]
        short_leg=acc.short_leg,  # type: ignore[arg-type]
        long_is_spot=False,
        matched_qty=4.0,
        cur_combined_8h_usd=10.0,
        config=AccountStrategyConfig(
            account_id="360",
            maker_fee_rate=0.0,
            taker_fee_rate=0.0003,
            slippage_bps=1.0,
            scale_size_unit="coin",
            reduce_size=4.0,
        ),
        cycle_realized_pnl_usd=-381.55,
    )
    assert red.opening_spread_per_unit == pytest.approx(-66.5225, abs=1e-4)
    assert red.current_spread_per_unit == pytest.approx(-63.65, abs=1e-4)
    assert red.gross_usd == pytest.approx(11.49, abs=0.05)
    assert red.net_usd < 0
    assert red.signal == "WAIT"


def test_reduce_round_trip_profit_after_open_and_multiple_rolls() -> None:
    # Case A: Open -> Reduce with 0 funding (4 BTC @ 45000 / 45025, -$25 spread)
    acc_open = _paired_account(
        qty=4.0,
        long_entry=45000.0,
        short_entry=45025.0,
        long_bid=44999.0,
        long_ask=45000.0,
        short_bid=45004.0,
        short_ask=45005.0,
    )
    cfg = AccountStrategyConfig(
        account_id="360",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
        scale_size_unit="coin",
        reduce_size=4.0,
    )
    # Gross = +$80.00, entry fee $54.03 + exit fee $54.01 = $108.04 -> WAIT
    red_wait = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc_open.long_leg,  # type: ignore[arg-type]
        short_leg=acc_open.short_leg,  # type: ignore[arg-type]
        long_is_spot=False,
        matched_qty=4.0,
        cur_combined_8h_usd=0.0,
        config=cfg,
    )
    assert red_wait.gross_usd == pytest.approx(80.0)
    assert red_wait.maker_taker_fee_usd == pytest.approx(108.04, abs=0.02)
    assert red_wait.net_usd < 0
    assert red_wait.signal == "WAIT"

    # Close at +$5 spread (45005 / 45000) -> gross = +$120.00 > $108.03 -> GO
    acc_profit = _paired_account(
        qty=4.0,
        long_entry=45000.0,
        short_entry=45025.0,
        long_bid=45004.0,
        long_ask=45005.0,
        short_bid=44999.0,
        short_ask=45000.0,
    )
    red_go = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc_profit.long_leg,  # type: ignore[arg-type]
        short_leg=acc_profit.short_leg,  # type: ignore[arg-type]
        long_is_spot=False,
        matched_qty=4.0,
        cur_combined_8h_usd=0.0,
        config=cfg,
    )
    assert red_go.gross_usd == pytest.approx(120.0)
    assert red_go.net_usd > 0
    assert red_go.signal == "GO"

    # Case B: Open -> Roll 1 (Short) -> Roll 2 (Short) -> Reduce
    # Verify net_usd matches actual round-trip cash PnL across all fills within $0.10.
    qty = 4.0
    taker = 0.0003
    l0 = 45000.0
    s0 = 45040.0
    s0_close = 45050.0  # maker close
    s1 = 45090.0  # taker open
    s1_close = 45120.0  # maker close
    s2 = 45170.0  # taker open
    l_exit = 45100.0  # maker close
    s_exit = 45100.0  # taker close

    open_fee = -s0 * qty * taker
    r1_rpnl = (s0 - s0_close) * qty
    r1_fee = -s1 * qty * taker
    r2_rpnl = (s1 - s1_close) * qty
    r2_fee = -s2 * qty * taker
    close_l_rpnl = (l_exit - l0) * qty
    close_s_rpnl = (s2 - s_exit) * qty
    close_fee = -s_exit * qty * taker

    actual_cash_pnl = (
        open_fee + r1_rpnl + r1_fee + r2_rpnl + r2_fee + close_l_rpnl + close_s_rpnl + close_fee
    )

    fills = [
        {"fill_id": "1", "venue": "bitget", "symbol": "BTC/USDT:USDT", "side": "buy", "size": str(qty), "realized_pnl_usd": "0", "platform_fee_usd": "0", "occurred_at": "2026-12-19T00:00:00Z"},
        {"fill_id": "2", "venue": "okx", "symbol": "BTC/USDT:USDT", "side": "sell", "size": str(qty), "realized_pnl_usd": "0", "platform_fee_usd": str(open_fee), "occurred_at": "2026-12-19T00:00:01Z"},
        {"fill_id": "3", "venue": "okx", "symbol": "BTC/USDT:USDT", "side": "buy", "size": str(qty), "realized_pnl_usd": str(r1_rpnl), "platform_fee_usd": "0", "occurred_at": "2026-12-19T01:00:00Z"},
        {"fill_id": "4", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "side": "sell", "size": str(qty), "realized_pnl_usd": "0", "platform_fee_usd": str(r1_fee), "occurred_at": "2026-12-19T01:00:01Z"},
        {"fill_id": "5", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "side": "buy", "size": str(qty), "realized_pnl_usd": str(r2_rpnl), "platform_fee_usd": "0", "occurred_at": "2026-12-19T02:00:00Z"},
        {"fill_id": "6", "venue": "binance", "symbol": "BTC/USDT:USDT", "side": "sell", "size": str(qty), "realized_pnl_usd": "0", "platform_fee_usd": str(r2_fee), "occurred_at": "2026-12-19T02:00:01Z"},
    ]
    cycle_carry = _compute_cycle_realized_pnl(fills)
    acc_rolled = _paired_account(
        qty=qty,
        long_entry=l0,
        short_entry=s2,
        long_bid=l_exit - 1.0,
        long_ask=l_exit,
        short_bid=s_exit - 1.0,
        short_ask=s_exit,
    )
    red_rolled = evaluate_reduce(
        base_asset="BTC",
        long_leg=acc_rolled.long_leg,  # type: ignore[arg-type]
        short_leg=acc_rolled.short_leg,  # type: ignore[arg-type]
        long_is_spot=False,
        matched_qty=qty,
        cur_combined_8h_usd=0.0,
        config=cfg,
        cycle_realized_pnl_usd=cycle_carry,
    )
    assert red_rolled.net_usd == pytest.approx(actual_cash_pnl, abs=0.20)


def test_entry_coin_sizing_and_parser_contract_multiplier() -> None:
    me_accounts = {
        "accounts": [
            {
                "account": {
                    "account_id": "308",
                    "run_id": 2,
                    "status": "ACTIVE",
                    "equity_usd": 10000.0,
                }
            }
        ]
    }
    catalog = {
        "instruments": [
            {
                "canonical_instrument_id": "kr-btc",
                "venue": "kraken",
                "symbol": "BTC/USDT:USDT",
                "base_asset": "BTC",
                "quote_asset": "USDT",
                "family": "linear",
                "contract_multiplier": "1",
                "enabled": True,
            },
            {
                "canonical_instrument_id": "kc-btc",
                "venue": "kucoinfutures",
                "symbol": "BTC/USDT:USDT",
                "base_asset": "BTC",
                "quote_asset": "USDT",
                "family": "linear",
                "contract_multiplier": "0.001",
                "enabled": True,
            },
        ]
    }
    funding = {
        "rates": [
            {
                "exchange": "kraken",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": -0.00001,
                "mark_price": 45000.0,
                "interval_hours": 1.0,
                "inverse": False,
            },
            {
                "exchange": "kucoinfutures",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": 0.00015,
                "mark_price": 45040.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
        ]
    }
    accounts, markets, warnings = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id={"308": {"account": {"equity_usd": 10000.0, "positions": []}}},
        funding_rates_body=funding,
        now_epoch_sec=1797296400.0,
    )
    assert warnings == []
    kc = next(m for m in markets if m.exchange == "KuCoin")
    assert kc.contract_multiplier == pytest.approx(0.001)

    report = PerpPerpRollingStrategy().evaluate(
        accounts[0],
        markets,
        AccountStrategyConfig(
            account_id="308",
            entry_coin="BTC",
            entry_size_unit="coin",
            entry_size_coin=1.0,
            slippage_bps=0.0,
        ),
        source_mode="live",
        updated_at="2026-12-16T00:00:00Z",
        next_refresh_at="2026-12-16T00:05:00Z",
    )
    assert report.capacity is not None
    assert report.capacity.max_side_notional_usd == pytest.approx(200000.0)
    best = report.entry_opportunities[0]
    assert best.short_exchange == "KuCoin"
    assert best.quantity == pytest.approx(1.0)
    assert best.long_contracts is None
    assert best.short_contracts == pytest.approx(1000.0)
