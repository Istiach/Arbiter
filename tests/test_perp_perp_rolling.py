"""Unit tests for deterministic Perp-Perp Rolling strategy math (GitBook Lesson 06)."""

from __future__ import annotations

import pytest

from arbai.models import (
    AccountStrategyConfig,
    PerpMarketQuote,
    PositionLeg,
    TradingAccount,
)
from arbai.strategies.perp_perp_rolling import (
    PerpPerpRollingStrategy,
    normalize_rate_to_8h,
)


def test_normalize_rate_to_8h() -> None:
    assert normalize_rate_to_8h(0.0001, 8.0) == pytest.approx(0.0001)
    assert normalize_rate_to_8h(0.00005, 4.0) == pytest.approx(0.0001)
    assert normalize_rate_to_8h(0.0000125, 1.0) == pytest.approx(0.0001)


def test_gitbook_lesson_06_combined_funding() -> None:
    account = TradingAccount(
        account_id="test-1",
        name="Lesson 06 Funding",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Kraken",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="long",
            quantity=1.0,
            entry_price=59998.60,
            current_price=60000.0,
            funding_rate=-0.000012,  # -0.0012% / 8h -> +$0.72
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange="Bybit",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="short",
            quantity=1.0,
            entry_price=60042.50,
            current_price=60000.0,
            funding_rate=0.000150,  # +0.0150% / 8h -> +$9.00
            funding_interval_hours=8.0,
        ),
    )
    cfg = AccountStrategyConfig(account_id="test-1", slippage_bps=0.0)
    report = PerpPerpRollingStrategy().evaluate(
        account,
        [],
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    assert report.current_long_funding_8h_usd == pytest.approx(0.72)
    assert report.current_short_funding_8h_usd == pytest.approx(9.00)
    assert report.current_combined_funding_8h_usd == pytest.approx(9.72)
    assert report.current_combined_funding_24h_usd == pytest.approx(29.16)


def test_gitbook_lesson_06_short_and_long_rolls() -> None:
    account = TradingAccount(
        account_id="test-rolls",
        name="Lesson 06 Rolls",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Kraken",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="long",
            quantity=1.0,
            entry_price=60002.0,
            current_price=60002.0,
            funding_rate=-0.000010,  # -0.0010% / 8h
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange="Bybit",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="short",
            quantity=1.0,
            entry_price=60008.0,
            current_price=60008.0,
            funding_rate=0.000050,  # +0.0050% / 8h
            funding_interval_hours=8.0,
        ),
    )

    markets = [
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60048.0,
            funding_rate=0.000150,  # better for short
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Binance",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=59966.0,
            funding_rate=-0.000040,  # better for long
            funding_interval_hours=8.0,
        ),
    ]

    cfg = AccountStrategyConfig(
        account_id="test-rolls",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
        slippage_fixed_usd=0.0,
        min_net_roll_profit_usd=5.0,
    )

    report = PerpPerpRollingStrategy().evaluate(
        account,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    short_okx = next(
        o
        for o in report.top_opportunities
        if o.leg_to_roll == "short" and o.open_exchange == "OKX"
    )
    assert short_okx.signal == "GO"
    assert short_okx.gross_gap_usd == pytest.approx(40.0)
    assert short_okx.maker_taker_fee_usd == pytest.approx(18.01)
    assert short_okx.net_profit_maker_taker_usd == pytest.approx(21.99)
    assert short_okx.taker_taker_fee_usd == pytest.approx(36.02)
    assert short_okx.net_profit_taker_taker_usd == pytest.approx(3.98)

    long_binance = next(
        o
        for o in report.top_opportunities
        if o.leg_to_roll == "long" and o.open_exchange == "Binance"
    )
    assert long_binance.signal == "GO"
    assert long_binance.gross_gap_usd == pytest.approx(36.0)
    assert long_binance.maker_taker_fee_usd == pytest.approx(17.99)
    assert long_binance.net_profit_maker_taker_usd == pytest.approx(18.01)


def test_strict_go_wait_and_top3_priority_ordering() -> None:
    account = TradingAccount(
        account_id="test-def",
        name="Negative Funding Account",
        equity=9900.0,
        balance=9920.0,
        open_pnl=-20.0,
        long_leg=PositionLeg(
            exchange="Bitget",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="long",
            quantity=1.0,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.000200,  # Long pays -$12.00 / 8h
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange="KuCoin",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="short",
            quantity=1.0,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.000050,  # Short receives +$3.00 / 8h -> Combined -$9.00
            funding_interval_hours=8.0,
        ),
    )

    markets = [
        # 1) GO candidate on short roll (funding improves & net >= $5)
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60040.0,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
        # 2) Sub-target candidate on long roll: +$2.01 (< $5 GO) -> WAIT even when combined funding < 0
        PerpMarketQuote(
            exchange="Kraken",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=59980.0,
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        # 3) Loss-making candidate even with big funding improvement: -$18.00 -> WAIT
        PerpMarketQuote(
            exchange="Deribit",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60000.0,
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        # 4) WAIT candidate (worse funding delta at same price)
        PerpMarketQuote(
            exchange="Gate.io",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60000.0,
            funding_rate=0.000040,
            funding_interval_hours=8.0,
        ),
    ]

    cfg = AccountStrategyConfig(
        account_id="test-def",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
        min_net_roll_profit_usd=5.0,
    )

    report = PerpPerpRollingStrategy().evaluate(
        account,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    assert len(report.top_opportunities) == 3
    signals = [o.signal for o in report.top_opportunities]
    assert signals == ["GO", "WAIT", "WAIT"]
    assert report.top_opportunities[0].open_exchange == "OKX"
    assert report.top_opportunities[1].open_exchange == "Kraken"
    assert report.top_opportunities[1].net_profit_maker_taker_usd == pytest.approx(2.01)
    assert report.top_opportunities[2].open_exchange == "Deribit"
    assert report.top_opportunities[2].net_profit_maker_taker_usd == pytest.approx(-18.0)

    # With default min_net_roll_profit_usd=0.0, +$2.01 becomes GO while -$18.00 stays WAIT
    cfg_default = AccountStrategyConfig(
        account_id="test-def",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
    )
    assert cfg_default.min_net_roll_profit_usd == 0.0
    assert cfg_default.rank_by == "profit"
    rep_default = PerpPerpRollingStrategy().evaluate(
        account,
        markets,
        cfg_default,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert [o.signal for o in rep_default.top_opportunities] == ["GO", "GO", "WAIT"]


def test_perp_perp_rank_by_profit_vs_funding_toggle() -> None:
    account = TradingAccount(
        account_id="test-rank",
        name="Rank Toggle",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Kraken",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="long",
            quantity=1.0,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange="Bybit",
            symbol="BTC/USDT",
            quote_currency="USDT",
            side="short",
            quantity=1.0,
            entry_price=60000.0,
            current_price=60000.0,
            funding_rate=0.000050,  # +$3.00/8h
            funding_interval_hours=8.0,
        ),
    )
    markets = [
        # High profit (+$25 net), small funding improvement (+$0.60/8h)
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60043.0,
            funding_rate=0.000060,
            funding_interval_hours=8.0,
        ),
        # Lower profit (+$3 net), big funding improvement (+$6.00/8h)
        PerpMarketQuote(
            exchange="Bitget",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            price=60021.0,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
    ]

    rep_profit = PerpPerpRollingStrategy().evaluate(
        account,
        markets,
        AccountStrategyConfig(account_id="test-rank", slippage_bps=0.0, rank_by="profit"),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert rep_profit.top_opportunities[0].open_exchange == "OKX"
    assert rep_profit.top_opportunities[1].open_exchange == "Bitget"

    rep_funding = PerpPerpRollingStrategy().evaluate(
        account,
        markets,
        AccountStrategyConfig(account_id="test-rank", slippage_bps=0.0, rank_by="funding"),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert rep_funding.top_opportunities[0].open_exchange == "Bitget"
    assert rep_funding.top_opportunities[1].open_exchange == "OKX"


def test_perp_perp_exposes_all_quotes_for_ui_contract_filtering() -> None:
    # Open position: Long Bitget BTC/USDC + Short KuCoin BTC/USDT
    account = TradingAccount(
        account_id="test-all-quotes",
        name="All Quotes Roll",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=PositionLeg(
            exchange="Bitget",
            symbol="BTC/USDC:USDC",
            quote_currency="USDC",
            contract_family="linear",
            side="long",
            quantity=1.0,
            entry_price=45850.0,
            current_price=45850.0,
            funding_rate=0.000100,
            funding_interval_hours=8.0,
        ),
        short_leg=PositionLeg(
            exchange="KuCoin",
            symbol="BTC/USDT:USDT",
            quote_currency="USDT",
            contract_family="linear",
            side="short",
            quantity=1.0,
            entry_price=45905.0,
            current_price=45905.0,
            funding_rate=0.000050,
            funding_interval_hours=8.0,
        ),
    )

    markets = [
        PerpMarketQuote(
            exchange="Bybit",
            symbol="BTC/USDC:USDC",
            base_asset="BTC",
            quote_currency="USDC",
            contract_family="linear",
            price=45845.0,
            bid=45845.0,
            ask=45846.0,
            funding_rate=-0.000020,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Deribit",
            symbol="BTC/USDC:USDC",
            base_asset="BTC",
            quote_currency="USDC",
            contract_family="linear",
            price=45830.0,
            bid=45830.0,
            ask=45831.0,
            funding_rate=0.000200,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=45940.0,
            bid=45940.0,
            ask=45941.0,
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Binance",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=45900.0,
            bid=45900.0,
            ask=45901.0,
            funding_rate=0.000120,
            funding_interval_hours=8.0,
        ),
    ]

    cfg = AccountStrategyConfig(
        account_id="test-all-quotes",
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
    )
    rep = PerpPerpRollingStrategy().evaluate(
        account,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-18T00:00:00Z",
        next_refresh_at="2026-12-18T00:05:00Z",
    )

    short_quotes = {
        o.open_symbol for o in rep.all_roll_opportunities if o.leg_to_roll == "short"
    }
    long_quotes = {
        o.open_symbol for o in rep.all_roll_opportunities if o.leg_to_roll == "long"
    }
    assert {"BTC/USDT:USDT"} == short_quotes
    assert {"BTC/USDC:USDC"} == long_quotes

    bybit_usdc_row = next(
        r for r in rep.market_rows if r.exchange == "Bybit" and r.quote_currency == "USDC"
    )
    assert bybit_usdc_row.short_roll_net_usd is None
    assert bybit_usdc_row.long_roll_net_usd is not None

    empty_acc = TradingAccount(
        account_id="empty-aq",
        name="Empty AQ",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
    )
    rep_entry = PerpPerpRollingStrategy().evaluate(
        empty_acc,
        markets,
        AccountStrategyConfig(
            account_id="empty-aq",
            entry_coin="BTC",
            entry_notional_usd=45900.0,
            slippage_bps=0.0,
        ),
        source_mode="demo",
        updated_at="2026-12-18T00:00:00Z",
        next_refresh_at="2026-12-18T00:05:00Z",
    )
    # 2 USDT + 2 USDC linear markets -> 2*1 + 2*1 = 4 same-quote candidate pairs only
    assert len(rep_entry.all_entry_opportunities) == 4
    assert all(
        o.long_symbol.split(":")[0].split("/")[1]
        == o.short_symbol.split(":")[0].split("/")[1]
        for o in rep_entry.all_entry_opportunities
    )

    rep_entry_7d = PerpPerpRollingStrategy().evaluate(
        empty_acc,
        markets,
        AccountStrategyConfig(
            account_id="empty-aq",
            entry_coin="BTC",
            entry_notional_usd=45900.0,
            slippage_bps=0.0,
            rank_by="funding_7d",
        ),
        source_mode="demo",
        updated_at="2026-12-18T00:00:00Z",
        next_refresh_at="2026-12-18T00:05:00Z",
    )
    assert rep_entry_7d.config.rank_by == "funding_7d"
    assert len(rep_entry_7d.all_entry_opportunities) == 4
