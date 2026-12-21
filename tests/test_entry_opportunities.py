"""Unit tests for Entry Mode (empty accounts) across all ArbAI strategies."""

from __future__ import annotations

import pytest

from arbai.models import (
    AccountStrategyConfig,
    PerpMarketQuote,
    PositionLeg,
    TradingAccount,
)
from arbai.strategies.perp_perp_rolling import PerpPerpRollingStrategy
from arbai.strategies.spot_perp_rolling import SpotPerpRollingStrategy


def _empty_account(account_id: str = "empty-1") -> TradingAccount:
    return TradingAccount(
        account_id=account_id,
        name="Empty Account",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        long_leg=None,
        short_leg=None,
    )


def _sample_markets() -> list[PerpMarketQuote]:
    return [
        # BTC markets (Lesson 06 style)
        PerpMarketQuote(
            exchange="Kraken",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=59998.6,
            bid=59998.6,
            ask=60000.0,
            price_source="live_book",
            funding_rate=-0.000012,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Bybit",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=60042.5,
            bid=60042.5,
            ask=60044.0,
            price_source="live_book",
            funding_rate=0.000150,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=60031.0,
            bid=60031.0,
            ask=60033.0,
            price_source="live_book",
            funding_rate=0.000118,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Binance",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=60028.4,
            bid=60028.4,
            ask=60030.0,
            price_source="live_book",
            funding_rate=0.000100,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Binance",
            symbol="BTC/USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="spot",
            price=60000.0,
            bid=60000.0,
            ask=60001.0,
            price_source="live_book",
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        # ETH markets
        PerpMarketQuote(
            exchange="Binance",
            symbol="ETH/USDT:USDT",
            base_asset="ETH",
            quote_currency="USDT",
            contract_family="linear",
            price=2000.0,
            bid=2000.0,
            ask=2001.0,
            price_source="live_book",
            funding_rate=-0.000050,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="ETH/USDT:USDT",
            base_asset="ETH",
            quote_currency="USDT",
            contract_family="linear",
            price=2003.0,
            bid=2003.0,
            ask=2004.0,
            price_source="live_book",
            funding_rate=0.000200,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Bybit",
            symbol="ETH/USDT:USDT",
            base_asset="ETH",
            quote_currency="USDT",
            contract_family="linear",
            price=2002.0,
            bid=2002.0,
            ask=2003.0,
            price_source="live_book",
            funding_rate=0.000120,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="Binance",
            symbol="ETH/USDT",
            base_asset="ETH",
            quote_currency="USDT",
            contract_family="spot",
            price=1999.0,
            bid=1999.0,
            ask=2000.0,
            price_source="live_book",
            funding_rate=0.0,
            funding_interval_hours=8.0,
        ),
        # SOL markets with negative funding everywhere -> WAIT
        PerpMarketQuote(
            exchange="Binance",
            symbol="SOL/USDT:USDT",
            base_asset="SOL",
            quote_currency="USDT",
            contract_family="linear",
            price=100.0,
            funding_rate=-0.000100,
            funding_interval_hours=8.0,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="SOL/USDT:USDT",
            base_asset="SOL",
            quote_currency="USDT",
            contract_family="linear",
            price=100.0,
            funding_rate=-0.000120,
            funding_interval_hours=8.0,
        ),
    ]


def test_perp_perp_entry_mode_picks_best_pairs_for_selected_coin() -> None:
    acc = _empty_account()
    markets = _sample_markets()
    cfg = AccountStrategyConfig(
        account_id=acc.account_id,
        strategy="perp-perp-rolling",
        entry_coin="BTC",
        entry_notional_usd=60000.0,
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
    )

    report = PerpPerpRollingStrategy().evaluate(
        acc,
        markets,
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    assert report.report_mode == "entry"
    assert report.selected_coin == "BTC"
    assert report.available_coins == ["BTC", "ETH", "SOL"]
    assert report.top_opportunities == []
    assert len(report.entry_opportunities) == 3
    assert all(r.symbol.startswith("BTC/") for r in report.market_rows)

    best = report.entry_opportunities[0]
    assert best.signal == "GO"
    assert best.long_exchange == "Kraken"
    assert best.short_exchange == "Bybit"
    assert best.long_is_spot is False
    assert best.combined_funding_8h_usd == pytest.approx(9.72, abs=0.05)
    assert best.combined_funding_24h_usd == pytest.approx(29.16, abs=0.15)
    assert best.gross_gap_usd == pytest.approx(43.90, abs=0.05)


def test_perp_perp_entry_mode_respects_eth_coin_selection() -> None:
    acc = _empty_account()
    cfg = AccountStrategyConfig(
        account_id=acc.account_id,
        strategy="perp-perp-rolling",
        entry_coin="ETH",
        entry_notional_usd=10000.0,
        slippage_bps=0.0,
    )
    report = PerpPerpRollingStrategy().evaluate(
        acc,
        _sample_markets(),
        cfg,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    assert report.report_mode == "entry"
    assert report.selected_coin == "ETH"
    assert all(r.symbol.startswith("ETH/") for r in report.market_rows)
    best = report.entry_opportunities[0]
    assert best.base_asset == "ETH"
    assert best.long_exchange == "Binance"
    assert best.short_exchange == "OKX"
    assert best.signal == "GO"


def test_spot_perp_entry_mode_uses_spot_and_marks_go_vs_wait() -> None:
    acc = _empty_account()
    markets = _sample_markets()

    cfg_btc = AccountStrategyConfig(
        account_id=acc.account_id,
        strategy="spot-perp-rolling",
        entry_coin="BTC",
        entry_notional_usd=60000.0,
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=0.0,
    )
    report_btc = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        cfg_btc,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )

    assert report_btc.report_mode == "entry"
    assert report_btc.selected_coin == "BTC"
    assert len(report_btc.entry_opportunities) == 3
    best = report_btc.entry_opportunities[0]
    assert best.long_is_spot is True
    assert best.long_exchange == "Binance"
    assert best.long_symbol == "BTC/USDT"
    assert best.long_funding_8h_usd == 0.0
    assert best.short_exchange == "Bybit"
    assert best.combined_funding_8h_usd == pytest.approx(9.01, abs=0.05)
    assert best.signal == "GO"

    # SOL has no spot quote in sample -> fallback warning, and negative short funding -> WAIT
    cfg_sol = AccountStrategyConfig(
        account_id=acc.account_id,
        strategy="spot-perp-rolling",
        entry_coin="SOL",
        entry_notional_usd=10000.0,
        slippage_bps=0.0,
    )
    report_sol = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        cfg_sol,
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert report_sol.report_mode == "entry"
    assert any("referenčnej ceny" in w for w in report_sol.warnings)
    assert all(o.signal == "WAIT" for o in report_sol.entry_opportunities)


def test_partial_hedge_returns_partial_mode_and_no_hedge_fingerprint() -> None:
    acc = TradingAccount(
        account_id="partial-1",
        name="Partial Account",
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
    for strat_id, cls in (
        ("perp-perp-rolling", PerpPerpRollingStrategy()),
        ("spot-perp-rolling", SpotPerpRollingStrategy()),
    ):
        report = cls.evaluate(
            acc,
            _sample_markets(),
            AccountStrategyConfig(account_id="partial-1", strategy=strat_id),  # type: ignore[arg-type]
            source_mode="demo",
            updated_at="2026-12-15T00:00:00Z",
            next_refresh_at="2026-12-15T00:05:00Z",
        )
        assert report.report_mode == "partial"
        assert report.alert_fingerprint == "no-hedge"
        assert report.entry_opportunities == []
        assert report.top_opportunities == []


def test_entry_mode_requires_positive_net_profit_and_supports_rank_toggle() -> None:
    acc = _empty_account()
    kraken = PerpMarketQuote(
        exchange="Kraken",
        symbol="BTC/USDT:USDT",
        base_asset="BTC",
        quote_currency="USDT",
        contract_family="linear",
        price=60000.0,
        bid=60000.0,
        ask=60000.0,
        price_source="live_book",
        funding_rate=0.0,
        funding_interval_hours=8.0,
    )
    # Negative net entry (-$18 fee, $0 gap) despite high positive funding -> MUST be WAIT
    deribit = PerpMarketQuote(
        exchange="Deribit",
        symbol="BTC/USDT:USDT",
        base_asset="BTC",
        quote_currency="USDT",
        contract_family="linear",
        price=60000.0,
        bid=60000.0,
        ask=60000.0,
        price_source="live_book",
        funding_rate=0.000300,
        funding_interval_hours=8.0,
    )
    rep_loss = PerpPerpRollingStrategy().evaluate(
        acc,
        [kraken, deribit],
        AccountStrategyConfig(
            account_id=acc.account_id,
            entry_coin="BTC",
            entry_notional_usd=60000.0,
            slippage_bps=0.0,
        ),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert all(o.signal == "WAIT" for o in rep_loss.entry_opportunities)
    kd = next(
        o for o in rep_loss.entry_opportunities if o.short_exchange == "Deribit"
    )
    assert kd.combined_funding_8h_usd > 0
    assert kd.net_entry_maker_taker_usd < 0
    assert kd.signal == "WAIT"

    # High profit (+$22 net), modest funding (+$3/8h) vs lower profit (+$4 net), high funding (+$12/8h)
    okx = PerpMarketQuote(
        exchange="OKX",
        symbol="BTC/USDT:USDT",
        base_asset="BTC",
        quote_currency="USDT",
        contract_family="linear",
        price=60040.0,
        bid=60040.0,
        ask=60040.0,
        price_source="live_book",
        funding_rate=0.000050,
        funding_interval_hours=8.0,
    )
    bitget = PerpMarketQuote(
        exchange="Bitget",
        symbol="BTC/USDT:USDT",
        base_asset="BTC",
        quote_currency="USDT",
        contract_family="linear",
        price=60022.0,
        bid=60022.0,
        ask=60022.0,
        price_source="live_book",
        funding_rate=0.000200,
        funding_interval_hours=8.0,
    )

    rep_profit = PerpPerpRollingStrategy().evaluate(
        acc,
        [kraken, okx, bitget],
        AccountStrategyConfig(
            account_id=acc.account_id,
            entry_coin="BTC",
            entry_notional_usd=60000.0,
            slippage_bps=0.0,
            rank_by="profit",
        ),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert rep_profit.entry_opportunities[0].short_exchange == "OKX"
    assert rep_profit.entry_opportunities[0].signal == "GO"
    assert rep_profit.entry_opportunities[1].short_exchange == "Bitget"
    assert rep_profit.entry_opportunities[1].signal == "GO"

    rep_funding = PerpPerpRollingStrategy().evaluate(
        acc,
        [kraken, okx, bitget],
        AccountStrategyConfig(
            account_id=acc.account_id,
            entry_coin="BTC",
            entry_notional_usd=60000.0,
            slippage_bps=0.0,
            rank_by="funding",
        ),
        source_mode="demo",
        updated_at="2026-12-15T00:00:00Z",
        next_refresh_at="2026-12-15T00:05:00Z",
    )
    assert rep_funding.entry_opportunities[0].short_exchange == "Bitget"
    assert rep_funding.entry_opportunities[1].short_exchange == "OKX"


def test_spot_perp_entry_mode_evaluates_all_spot_markets_including_usdt_same_quote() -> None:
    acc = _empty_account()
    kraken_spot = PerpMarketQuote(
        exchange="Kraken",
        symbol="BTC/USD",
        base_asset="BTC",
        quote_currency="USD",
        contract_family="spot",
        price=46316.8,
        bid=46316.8,
        ask=46316.9,
        price_source="live_book",
        funding_rate=0.0,
        funding_interval_hours=8.0,
    )
    bitget_spot = PerpMarketQuote(
        exchange="Bitget",
        symbol="BTC/USDT",
        base_asset="BTC",
        quote_currency="USDT",
        contract_family="spot",
        price=46357.44,
        bid=46357.44,
        ask=46357.45,
        price_source="live_book",
        funding_rate=0.0,
        funding_interval_hours=8.0,
    )
    kucoin_perp = PerpMarketQuote(
        exchange="KuCoin",
        symbol="BTC/USDT:USDT",
        base_asset="BTC",
        quote_currency="USDT",
        contract_family="linear",
        price=46383.7,
        bid=46383.7,
        ask=46383.8,
        price_source="live_book",
        funding_rate=0.000201,
        funding_interval_hours=8.0,
    )
    kraken_perp = PerpMarketQuote(
        exchange="Kraken",
        symbol="BTC/USD:USD",
        base_asset="BTC",
        quote_currency="USD",
        contract_family="linear",
        price=46340.0,
        bid=46340.0,
        ask=46341.0,
        price_source="live_book",
        funding_rate=0.000180,
        funding_interval_hours=8.0,
    )
    cfg = AccountStrategyConfig(
        account_id=acc.account_id,
        strategy="spot-perp-rolling",
        entry_coin="BTC",
        entry_notional_usd=100000.0,
        maker_fee_rate=0.0,
        taker_fee_rate=0.0003,
        slippage_bps=1.0,
    )
    rep = SpotPerpRollingStrategy().evaluate(
        acc,
        [kraken_spot, bitget_spot, kucoin_perp, kraken_perp],
        cfg,
        source_mode="demo",
        updated_at="2026-12-21T00:00:00Z",
        next_refresh_at="2026-12-21T00:05:00Z",
    )
    pairs = {(o.long_exchange, o.long_symbol, o.short_exchange, o.short_symbol): o for o in rep.all_entry_opportunities}
    ids = [o.id for o in rep.all_entry_opportunities]
    assert len(ids) == len(set(ids)) == 2
    assert ("Kraken", "BTC/USD", "Kraken", "BTC/USD:USD") in pairs
    assert ("Bitget", "BTC/USDT", "KuCoin", "BTC/USDT:USDT") in pairs
    assert ("Kraken", "BTC/USD", "KuCoin", "BTC/USDT:USDT") not in pairs
    assert pairs[("Kraken", "BTC/USD", "Kraken", "BTC/USD:USD")].signal == "GO"
    assert pairs[("Bitget", "BTC/USDT", "KuCoin", "BTC/USDT:USDT")].signal == "GO"
