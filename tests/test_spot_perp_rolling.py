"""Unit tests for deterministic Spot-Perp Rolling strategy math (GitBook Lesson 05)."""

from __future__ import annotations

import pytest

from arbai.models import (
    AccountStrategyConfig,
    PerpMarketQuote,
    PositionLeg,
    TradingAccount,
)
from arbai.strategies.spot_perp_rolling import SpotPerpRollingStrategy


def _spot_account(
    *,
    short_exchange: str = "Bybit",
    short_price: float = 60008.0,
    short_rate: float = 0.000050,
    long_family: str = "spot",
    long_qty: float = 1.0,
    short_qty: float = 1.0,
) -> TradingAccount:
    return TradingAccount(
        account_id="spot-1",
        name="Spot-Perp Test",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Binance",
            symbol="BTC/USDT",
            quote_currency="USDT",
            contract_family=long_family,  # type: ignore[arg-type]
            side="long",
            quantity=long_qty,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange=short_exchange,
            symbol="BTC/USDT:USDT",
            quote_currency="USDT",
            contract_family="linear",
            side="short",
            quantity=short_qty,
            entry_price=60042.5,
            current_price=short_price,
            funding_rate=short_rate,
            funding_interval_hours=8.0,
        ),
    )


def test_gitbook_lesson_05_roll_1_and_roll_2() -> None:
    # Roll 1: Buy back Bybit @ 60008 (maker 0%), sell OKX @ 60048 (taker 0.03%)
    # Gross = +$40, M-T fee = $18.01, Net M-T = $21.99, T-T fee = $36.02, Net T-T = $3.98
    acc = _spot_account(short_exchange="Bybit", short_price=60008.0, short_rate=0.000050)
    markets = [
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60048.0,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
        # Roll 2 style ($33 gap vs 60008 -> M-T ~$14.99, T-T ~-$3.01)
        PerpMarketQuote(
            exchange="Bitget",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60041.0,
            funding_rate=0.000110,
            funding_interval_hours=8.0,
        ),
        # Same exchange as spot leg (Binance) but perp symbol differs -> valid candidate
        PerpMarketQuote(
            exchange="Binance",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60020.0,
            funding_rate=0.000090,
            funding_interval_hours=8.0,
        ),
    ]
    cfg = AccountStrategyConfig(
        account_id="spot-1",
        strategy="spot-perp-rolling",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
        slippage_fixed_usd=0.0,
        min_net_roll_profit_usd=5.0,
    )

    report = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    assert report.warnings == []
    assert report.current_long_funding_8h_usd == pytest.approx(0.0)
    assert report.current_short_funding_8h_usd == pytest.approx(3.00, abs=0.01)
    assert report.current_combined_funding_8h_usd == pytest.approx(3.00, abs=0.01)

    # Only short rolls are evaluated; no long rolls emitted
    assert all(o.leg_to_roll == "short" for o in report.top_opportunities)
    assert all(r.long_roll_net_usd is None and r.long_roll_signal is None for r in report.market_rows)

    okx = next(o for o in report.top_opportunities if o.open_exchange == "OKX")
    assert okx.signal == "GO"
    assert okx.gross_gap_usd == pytest.approx(40.0)
    assert okx.maker_taker_fee_usd == pytest.approx(18.01)
    assert okx.net_profit_maker_taker_usd == pytest.approx(21.99)
    assert okx.taker_taker_fee_usd == pytest.approx(36.02)
    assert okx.net_profit_taker_taker_usd == pytest.approx(3.98)

    bitget = next(o for o in report.top_opportunities if o.open_exchange == "Bitget")
    assert bitget.signal == "GO"
    assert bitget.gross_gap_usd == pytest.approx(33.0)
    assert bitget.net_profit_maker_taker_usd == pytest.approx(14.99)
    assert bitget.net_profit_taker_taker_usd < 0

    assert any(o.open_exchange == "Binance" for o in report.top_opportunities)


def test_spot_perp_negative_short_funding_still_uses_strict_go_wait() -> None:
    acc = _spot_account(short_exchange="Bybit", short_price=60000.0, short_rate=-0.000100)
    markets = [
        # Covers fees and beats $5 target (+$25 - ~$18 = +$6.99 >= $5 GO) -> GO
        PerpMarketQuote(
            exchange="Binance",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60025.0,
            funding_rate=0.000100,
            funding_interval_hours=8.0,
        ),
        # Sub-target (+$20 - ~$18 = +$1.99 < $5 GO) -> WAIT even when short funding < 0
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60020.0,
            funding_rate=0.000100,
            funding_interval_hours=8.0,
        ),
        # Loss-making (+$6 - $18 = -$12.00 < $0) -> WAIT
        PerpMarketQuote(
            exchange="Gate.io",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60006.0,
            funding_rate=0.000100,
            funding_interval_hours=8.0,
        ),
    ]
    cfg = AccountStrategyConfig(
        account_id="spot-1",
        strategy="spot-perp-rolling",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
        min_net_roll_profit_usd=5.0,
    )

    report = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    assert report.current_short_funding_8h_usd == pytest.approx(-6.0)
    assert [o.signal for o in report.top_opportunities] == ["GO", "WAIT", "WAIT"]
    assert report.top_opportunities[0].open_exchange == "Binance"
    assert report.top_opportunities[1].open_exchange == "OKX"
    assert report.top_opportunities[1].net_profit_maker_taker_usd == pytest.approx(1.99)
    assert report.top_opportunities[2].open_exchange == "Gate.io"
    assert report.top_opportunities[2].net_profit_maker_taker_usd == pytest.approx(-12.0)

    # With default min_net_roll_profit_usd=0.0, +$1.99 is GO and -$12.00 stays WAIT
    rep_default = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(
            account_id="spot-1",
            strategy="spot-perp-rolling",
            slippage_bps=0.0,
        ),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert [o.signal for o in rep_default.top_opportunities] == ["GO", "GO", "WAIT"]


def test_spot_perp_rank_by_profit_vs_funding_toggle() -> None:
    acc = _spot_account(short_exchange="Bybit", short_price=60000.0, short_rate=0.000050)
    markets = [
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60043.0,  # Higher profit, lower funding delta
            funding_rate=0.000060,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Bitget",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60021.0,  # Lower profit, higher funding delta
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
    ]
    rep_profit = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(
            account_id="spot-1",
            strategy="spot-perp-rolling",
            slippage_bps=0.0,
            rank_by="profit",
        ),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert rep_profit.top_opportunities[0].open_exchange == "OKX"

    rep_funding = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(
            account_id="spot-1",
            strategy="spot-perp-rolling",
            slippage_bps=0.0,
            rank_by="funding",
        ),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert rep_funding.top_opportunities[0].open_exchange == "Bitget"


def test_spot_perp_warns_when_long_leg_is_not_spot_and_still_evaluates_short() -> None:
    acc = _spot_account(long_family="linear")
    markets = [
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60048.0,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        )
    ]
    cfg = AccountStrategyConfig(
        account_id="spot-1",
        strategy="spot-perp-rolling",
        slippage_bps=0.0,
    )
    report = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert any("nie je spot" in w for w in report.warnings)
    assert len(report.top_opportunities) == 1
    assert report.top_opportunities[0].leg_to_roll == "short"


def test_spot_perp_missing_leg_returns_no_hedge_warning() -> None:
    acc = TradingAccount(
        account_id="spot-missing",
        name="Missing Leg",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Binance",
            symbol="BTC/USDT",
            quote_currency="USDT",
            contract_family="spot",
            side="long",
            quantity=1.0,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        short_leg=None,
    )
    cfg = AccountStrategyConfig(account_id="spot-missing", strategy="spot-perp-rolling")
    report = SpotPerpRollingStrategy().evaluate(
        acc,
        [],
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert report.report_mode == "partial"
    assert report.alert_fingerprint == "no-hedge"
    assert report.top_opportunities == []
    assert any("nemá otvorené obe nohy" in w for w in report.warnings)


def test_spot_perp_roll_exposes_all_quotes_for_ui_contract_filtering() -> None:
    acc = _spot_account(short_exchange="Bybit", short_price=45900.0, short_rate=0.000050)
    markets = [
        PerpMarketQuote(
            exchange="Deribit",
            symbol="BTC/USDC:USDC",
            base_asset="BTC",
            quote_currency="USDC",
            contract_family="linear",
            price=45980.0,
            bid=45980.0,
            ask=45981.0,
            funding_rate=0.000250,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=45935.0,
            bid=45935.0,
            ask=45936.0,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
    ]
    cfg = AccountStrategyConfig(
        account_id="spot-1",
        strategy="spot-perp-rolling",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
    )
    report = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-18T00:00:00Z",
        next_refresh_at="2026-12-18T00:05:00Z",
    )

    assert {o.open_exchange for o in report.all_roll_opportunities} == {"OKX"}
    deribit_row = next(r for r in report.market_rows if r.exchange == "Deribit")
    assert deribit_row.short_roll_net_usd is None
