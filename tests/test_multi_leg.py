"""Tests for multi-leg open-position pairing and mixed linear+inverse accounts."""

from __future__ import annotations

import pytest

from arbai.models import (
    AccountStrategyConfig,
    PerpMarketQuote,
    PositionLeg,
    TradingAccount,
)
from arbai.sources.arbvantage_parser import parse_arbvantage_payloads
from arbai.strategies.perp_perp_rolling import PerpPerpRollingStrategy
from arbai.strategies.spot_perp_rolling import SpotPerpRollingStrategy


def _linear_and_inverse_markets() -> list[PerpMarketQuote]:
    return [
        PerpMarketQuote(
            exchange="Kraken",
            symbol="BTC/USD",
            base_asset="BTC",
            quote_currency="USD",
            contract_family="spot",
            price=47000.0,
            bid=47000.0,
            ask=47001.0,
            price_source="live_book",
            funding_rate=0.0,
        ),
        PerpMarketQuote(
            exchange="KuCoin",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=47020.0,
            bid=47020.0,
            ask=47021.0,
            price_source="live_book",
            funding_rate=0.0001,
        ),
        PerpMarketQuote(
            exchange="Bybit",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=47030.0,
            bid=47030.0,
            ask=47031.0,
            price_source="live_book",
            funding_rate=0.0002,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=47080.0,
            bid=47080.0,
            ask=47081.0,
            price_source="live_book",
            funding_rate=0.0005,
        ),
        PerpMarketQuote(
            exchange="Binance",
            symbol="BTC/USDT:USDT",
            base_asset="BTC",
            quote_currency="USDT",
            contract_family="linear",
            price=47010.0,
            bid=47010.0,
            ask=47011.0,
            price_source="live_book",
            funding_rate=0.00005,
        ),
        # Inverse markets
        PerpMarketQuote(
            exchange="Bybit",
            symbol="BTC/USD:BTC",
            base_asset="BTC",
            quote_currency="USD",
            contract_family="inverse",
            price=47000.0,
            bid=47000.0,
            ask=47001.0,
            price_source="live_book",
            funding_rate=0.00002,
        ),
        PerpMarketQuote(
            exchange="Deribit",
            symbol="BTC/USD:BTC",
            base_asset="BTC",
            quote_currency="USD",
            contract_family="inverse",
            price=47010.0,
            bid=47010.0,
            ask=47011.0,
            price_source="live_book",
            funding_rate=0.0001,
        ),
        PerpMarketQuote(
            exchange="OKX",
            symbol="BTC/USD:BTC",
            base_asset="BTC",
            quote_currency="USD",
            contract_family="inverse",
            price=47090.0,
            bid=47090.0,
            ask=47091.0,
            price_source="live_book",
            funding_rate=0.0004,
        ),
    ]


def test_spot_perp_split_3_legs_pairing_and_selection() -> None:
    spot_leg = PositionLeg(
        exchange="Kraken",
        symbol="BTC/USD",
        quote_currency="USD",
        contract_family="spot",
        side="long",
        quantity=4.0,
        entry_price=47000.0,
        current_price=47000.0,
        bid=47000.0,
        ask=47001.0,
        price_source="live_book",
        funding_rate=0.0,
    )
    short_kucoin = PositionLeg(
        exchange="KuCoin",
        symbol="BTC/USDT:USDT",
        quote_currency="USDT",
        contract_family="linear",
        side="short",
        quantity=2.0,
        entry_price=47020.0,
        current_price=47020.0,
        bid=47020.0,
        ask=47021.0,
        price_source="live_book",
        funding_rate=0.0001,
    )
    short_bybit = PositionLeg(
        exchange="Bybit",
        symbol="BTC/USDT:USDT",
        quote_currency="USDT",
        contract_family="linear",
        side="short",
        quantity=2.0,
        entry_price=47030.0,
        current_price=47030.0,
        bid=47030.0,
        ask=47031.0,
        price_source="live_book",
        funding_rate=0.0002,
    )
    account = TradingAccount(
        account_id="342",
        name="Acc 17",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        cycle_realized_pnl_usd=100.0,
        long_leg=spot_leg,
        short_leg=short_kucoin,
        positions=[spot_leg, short_kucoin, short_bybit],
    )
    strategy = SpotPerpRollingStrategy()
    cfg = AccountStrategyConfig(account_id="342", strategy="spot-perp-rolling")
    markets = _linear_and_inverse_markets()

    rep_1 = strategy.evaluate(
        account, markets, cfg, source_mode="mcp", updated_at="t", next_refresh_at="t2"
    )
    assert len(rep_1.available_pairs) == 2
    assert not any("Rozídený hedge" in w for w in rep_1.warnings)
    assert all(p.matched_qty == pytest.approx(2.0) for p in rep_1.available_pairs)
    assert rep_1.any_pair_has_go is True
    # Total account funding = 2*47020*0.0001 + 2*47030*0.0002 = 9.404 + 18.812 = 28.216
    assert rep_1.account_total_funding_8h_usd == pytest.approx(28.22, abs=0.02)
    assert rep_1.current_combined_funding_8h_usd == pytest.approx(9.40, abs=0.02)
    assert rep_1.top_opportunities[0].quantity == pytest.approx(2.0)

    # Select second pair (Kraken + Bybit)
    second_pid = rep_1.available_pairs[1].pair_id
    cfg_2 = cfg.model_copy(update={"selected_pair_id": second_pid})
    rep_2 = strategy.evaluate(
        account, markets, cfg_2, source_mode="mcp", updated_at="t", next_refresh_at="t2"
    )
    assert rep_2.selected_pair_id == second_pid
    assert rep_2.account.short_leg is not None
    assert rep_2.account.short_leg.exchange == "Bybit"
    assert rep_2.current_combined_funding_8h_usd == pytest.approx(18.81, abs=0.02)
    assert rep_2.top_opportunities[0].quantity == pytest.approx(2.0)


def test_perp_perp_4_leg_split_2x2_discovers_all_pairs_and_sums_capacity() -> None:
    l1 = PositionLeg(
        exchange="Binance", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="long", quantity=2.0,
        entry_price=47010.0, current_price=47010.0, bid=47010.0, ask=47011.0,
        price_source="live_book", funding_rate=0.00005,
    )
    l2 = PositionLeg(
        exchange="Kraken", symbol="BTC/USD:USD", quote_currency="USD",
        contract_family="linear", side="long", quantity=2.0,
        entry_price=47000.0, current_price=47000.0, bid=47000.0, ask=47001.0,
        price_source="live_book", funding_rate=0.00002,
    )
    s1 = PositionLeg(
        exchange="KuCoin", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="short", quantity=2.0,
        entry_price=47020.0, current_price=47020.0, bid=47020.0, ask=47021.0,
        price_source="live_book", funding_rate=0.0001,
    )
    s2 = PositionLeg(
        exchange="Bybit", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="short", quantity=2.0,
        entry_price=47030.0, current_price=47030.0, bid=47030.0, ask=47031.0,
        price_source="live_book", funding_rate=0.0002,
    )
    account = TradingAccount(
        account_id="360",
        name="Acc 18",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        positions=[l1, l2, s1, s2],
    )
    rep = PerpPerpRollingStrategy().evaluate(
        account,
        _linear_and_inverse_markets(),
        AccountStrategyConfig(account_id="360", strategy="perp-perp-rolling"),
        source_mode="mcp",
        updated_at="t",
        next_refresh_at="t2",
    )
    assert len(rep.available_pairs) == 4
    assert not any("Rozídený hedge" in w for w in rep.warnings)
    assert rep.capacity is not None
    # Total short side = 2*47020 + 2*47030 = 188,100
    assert rep.capacity.used_side_notional_usd == pytest.approx(188100.0, abs=1.0)


def test_mixed_linear_and_inverse_hedges_on_same_account() -> None:
    lin_long = PositionLeg(
        exchange="Binance", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="long", quantity=1.0,
        entry_price=47010.0, current_price=47010.0, bid=47010.0, ask=47011.0,
        price_source="live_book", funding_rate=0.00005,
    )
    lin_short = PositionLeg(
        exchange="KuCoin", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="short", quantity=1.0,
        entry_price=47020.0, current_price=47020.0, bid=47020.0, ask=47021.0,
        price_source="live_book", funding_rate=0.0001,
    )
    inv_long = PositionLeg(
        exchange="Bybit", symbol="BTC/USD:BTC", quote_currency="USD",
        contract_family="inverse", side="long", quantity=1.0, usd_notional=47000.0,
        entry_price=47000.0, current_price=47000.0, bid=47000.0, ask=47001.0,
        price_source="live_book", funding_rate=0.00002,
    )
    inv_short = PositionLeg(
        exchange="Deribit", symbol="BTC/USD:BTC", quote_currency="USD",
        contract_family="inverse", side="short", quantity=1.0, usd_notional=47000.0,
        entry_price=47010.0, current_price=47010.0, bid=47010.0, ask=47011.0,
        price_source="live_book", funding_rate=0.0001,
    )
    account = TradingAccount(
        account_id="900",
        name="Mixed",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        positions=[lin_long, lin_short, inv_long, inv_short],
    )
    strategy = PerpPerpRollingStrategy()
    markets = _linear_and_inverse_markets()
    cfg = AccountStrategyConfig(account_id="900", strategy="perp-perp-rolling")

    rep_lin = strategy.evaluate(
        account, markets, cfg, source_mode="mcp", updated_at="t", next_refresh_at="t2"
    )
    # Exactly 2 compatible pairs: lin-lin and inv-inv (NO cross-family!)
    assert len(rep_lin.available_pairs) == 2
    assert {p.family_group for p in rep_lin.available_pairs} == {"linear", "inverse"}
    assert not any("Rozídený hedge" in w for w in rep_lin.warnings)

    inv_pair = next(p for p in rep_lin.available_pairs if p.family_group == "inverse")
    rep_inv = strategy.evaluate(
        account,
        markets,
        cfg.model_copy(update={"selected_pair_id": inv_pair.pair_id}),
        source_mode="mcp",
        updated_at="t",
        next_refresh_at="t2",
    )
    assert rep_inv.account.long_leg is not None
    assert rep_inv.account.long_leg.contract_family == "inverse"
    assert all(o.open_symbol == "BTC/USD:BTC" for o in rep_inv.top_opportunities)
    assert {"linear", "inverse"}.issubset({r.contract_family for r in rep_inv.market_rows})
    assert all(
        r.short_roll_net_usd is None for r in rep_inv.market_rows if r.contract_family != "inverse"
    )
    # OKX inverse short roll: gap $80/BTC * 1 BTC = $80, fee = 47000*0.0003 = $14.10, slip = $4.70 -> $61.20
    okx_short = next(
        o for o in rep_inv.all_roll_opportunities if o.leg_to_roll == "short" and o.open_exchange == "OKX"
    )
    assert okx_short.signal == "GO"
    assert okx_short.maker_taker_fee_usd == pytest.approx(14.10, abs=0.05)


def test_parser_preserves_all_four_positions_and_inverse_notional() -> None:
    accounts, _markets, _warnings = parse_arbvantage_payloads(
        me_accounts_body={"accounts": [{"account": {"account_id": "900", "status": "ACTIVE", "equity_usd": "10000"}, "balance_usd": "10000"}]},
        catalog_body={
            "instruments": [
                {"canonical_instrument_id": "i1", "venue": "binance", "symbol": "BTC/USDT:USDT", "base_asset": "BTC", "quote_asset": "USDT", "family": "linear", "contract_multiplier": "1", "enabled": True},
                {"canonical_instrument_id": "i2", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "base_asset": "BTC", "quote_asset": "USDT", "family": "linear", "contract_multiplier": "0.001", "enabled": True},
                {"canonical_instrument_id": "i3", "venue": "bybit", "symbol": "BTC/USD:BTC", "base_asset": "BTC", "quote_asset": "USD", "family": "inverse", "contract_multiplier": "1", "enabled": True},
                {"canonical_instrument_id": "i4", "venue": "deribit", "symbol": "BTC/USD:BTC", "base_asset": "BTC", "quote_asset": "USD", "family": "inverse", "contract_multiplier": "1", "enabled": True},
            ]
        },
        funding_rates_body={
            "rates": [
                {"exchange": "binance", "symbol": "BTC/USDT:USDT", "base": "BTC", "quote": "USDT", "inverse": False, "funding_rate": "0.0001", "interval_hours": 8, "mark_price": 47000},
                {"exchange": "kucoin", "symbol": "BTC/USDT:USDT", "base": "BTC", "quote": "USDT", "inverse": False, "funding_rate": "0.0002", "interval_hours": 8, "mark_price": 47010},
                {"exchange": "bybit", "symbol": "BTC/USD:BTC", "base": "BTC", "quote": "USD", "inverse": True, "funding_rate": "0.00005", "interval_hours": 8, "mark_price": 47000},
                {"exchange": "deribit", "symbol": "BTC/USD:BTC", "base": "BTC", "quote": "USD", "inverse": True, "funding_rate": "0.0001", "interval_hours": 8, "mark_price": 47000},
            ]
        },
        account_details_by_id={
            "900": {
                "account": {
                    "equity_usd": "10000",
                    "unrealized_pnl_usd": "0",
                    "positions": [
                        {"canonical_instrument_id": "i1", "venue": "binance", "instrument_family": "linear", "signed_quantity": "1", "average_entry_price": "47000"},
                        {"canonical_instrument_id": "i2", "venue": "kucoin", "instrument_family": "linear", "signed_quantity": "-1000", "average_entry_price": "47010"},
                        {"canonical_instrument_id": "i3", "venue": "bybit", "instrument_family": "inverse", "signed_quantity": "47000", "average_entry_price": "47000"},
                        {"canonical_instrument_id": "i4", "venue": "deribit", "instrument_family": "inverse", "signed_quantity": "-47000", "average_entry_price": "47000"},
                    ],
                }
            }
        },
    )
    assert len(accounts) == 1
    assert len(accounts[0].positions) == 4
    inv_legs = [p for p in accounts[0].positions if p.contract_family == "inverse"]
    assert len(inv_legs) == 2
    assert all(p.usd_notional == pytest.approx(47000.0) for p in inv_legs)
    assert all(p.quantity == pytest.approx(1.0, abs=0.001) for p in inv_legs)


def test_perp_perp_entry_mode_includes_both_linear_and_inverse_without_mixing() -> None:
    empty = TradingAccount(
        account_id="empty-mix",
        name="Empty",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
    )
    cfg = AccountStrategyConfig(
        account_id="empty-mix",
        strategy="perp-perp-rolling",
        entry_coin="BTC",
        entry_size_unit="usd",
        entry_notional_usd=47000.0,
        slippage_bps=0.0,
    )
    rep = PerpPerpRollingStrategy().evaluate(
        empty,
        _linear_and_inverse_markets(),
        cfg,
        source_mode="mcp",
        updated_at="t",
        next_refresh_at="t2",
    )
    assert rep.report_mode == "entry"
    families = {o.contract_family for o in rep.all_entry_opportunities}
    assert families == {"linear", "inverse"}
    # Ensure NO candidate mixes linear with inverse
    for opp in rep.all_entry_opportunities:
        if opp.contract_family == "inverse":
            assert opp.long_symbol == "BTC/USD:BTC"
            assert opp.short_symbol == "BTC/USD:BTC"
        else:
            assert opp.long_symbol == "BTC/USDT:USDT"
            assert opp.short_symbol == "BTC/USDT:USDT"
    # Scanner includes both linear and inverse contracts
    assert {"linear", "inverse"}.issubset(
        {"inverse" if r.symbol.endswith(":BTC") else "linear" for r in rep.market_rows}
    )


def test_roll_mode_populates_open_opportunities_respecting_remaining_capacity() -> None:
    lin_long = PositionLeg(
        exchange="Binance", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="long", quantity=2.0,
        entry_price=47010.0, current_price=47010.0, bid=47010.0, ask=47011.0,
        price_source="live_book", funding_rate=0.00005,
    )
    lin_short = PositionLeg(
        exchange="KuCoin", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="short", quantity=2.0,
        entry_price=47020.0, current_price=47020.0, bid=47020.0, ask=47021.0,
        price_source="live_book", funding_rate=0.0001,
    )
    account = TradingAccount(
        account_id="360",
        name="Acc 18",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        positions=[lin_long, lin_short],
    )
    markets = _linear_and_inverse_markets()

    # Remaining capacity is ~200,000 - 94,040 = 105,960 USD
    # 1) Size $47,000 fits -> GO opportunities exist
    cfg_fit = AccountStrategyConfig(
        account_id="360",
        strategy="perp-perp-rolling",
        entry_coin="BTC",
        entry_size_unit="usd",
        entry_notional_usd=47000.0,
        max_side_notional_usd=200000.0,
        slippage_bps=0.0,
    )
    rep_fit = PerpPerpRollingStrategy().evaluate(
        account, markets, cfg_fit, source_mode="mcp", updated_at="t", next_refresh_at="t2"
    )
    assert rep_fit.report_mode == "roll"
    assert len(rep_fit.all_entry_opportunities) > 0
    assert any(o.signal == "GO" and not o.exceeds_capacity for o in rep_fit.all_entry_opportunities)
    assert any(o.contract_family == "inverse" for o in rep_fit.all_entry_opportunities)

    # 2) Size $120,000 exceeds remaining ~105,960 -> exceeds_capacity=True and forced WAIT
    cfg_over = cfg_fit.model_copy(update={"entry_notional_usd": 120000.0})
    rep_over = PerpPerpRollingStrategy().evaluate(
        account, markets, cfg_over, source_mode="mcp", updated_at="t", next_refresh_at="t2"
    )
    assert len(rep_over.all_entry_opportunities) > 0
    assert all(o.exceeds_capacity is True for o in rep_over.all_entry_opportunities)
    assert all(o.signal == "WAIT" for o in rep_over.all_entry_opportunities)


def test_multi_leg_roll_excludes_opposite_side_open_contract_but_allows_consolidation() -> None:
    """Acc 19 shape: Bitget Long 2 + Bybit Long 2 + KuCoin Short 4.

    Must NOT propose ROLL SHORT: KuCoin -> Bybit (would close Bybit Long),
    MUST still allow ROLL LONG: Bitget -> Bybit (same-side consolidation),
    and allow rolling either leg to OKX.
    """
    bitget_long = PositionLeg(
        exchange="Bitget", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="long", quantity=2.0,
        entry_price=45936.81, current_price=45916.0, bid=45915.9, ask=45916.0,
        price_source="live_book", funding_rate=0.0001,
    )
    bybit_long = PositionLeg(
        exchange="Bybit", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="long", quantity=2.0,
        entry_price=45887.77, current_price=45912.5, bid=45912.5, ask=45912.6,
        price_source="live_book", funding_rate=0.00008,
    )
    kucoin_short = PositionLeg(
        exchange="KuCoin", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="short", quantity=4.0,
        entry_price=45969.15, current_price=45974.8, bid=45974.8, ask=45974.9,
        price_source="live_book", funding_rate=0.00015,
    )
    account = TradingAccount(
        account_id="430",
        name="Acc 19",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        positions=[bitget_long, bybit_long, kucoin_short],
    )
    markets = [
        PerpMarketQuote(
            exchange="Bitget", symbol="BTC/USDT:USDT", base_asset="BTC",
            quote_currency="USDT", contract_family="linear",
            price=45916.0, bid=45915.9, ask=45916.0, price_source="live_book",
            funding_rate=0.0001,
        ),
        PerpMarketQuote(
            exchange="Bybit", symbol="BTC/USDT:USDT", base_asset="BTC",
            quote_currency="USDT", contract_family="linear",
            price=45912.5, bid=45912.5, ask=45912.6, price_source="live_book",
            funding_rate=0.00008,
        ),
        PerpMarketQuote(
            exchange="KuCoin", symbol="BTC/USDT:USDT", base_asset="BTC",
            quote_currency="USDT", contract_family="linear",
            price=45974.8, bid=45974.8, ask=45974.9, price_source="live_book",
            funding_rate=0.00015,
        ),
        PerpMarketQuote(
            exchange="OKX", symbol="BTC/USDT:USDT", base_asset="BTC",
            quote_currency="USDT", contract_family="linear",
            price=45950.0, bid=45950.0, ask=45950.1, price_source="live_book",
            funding_rate=0.00012,
        ),
    ]
    cfg = AccountStrategyConfig(
        account_id="430",
        strategy="perp-perp-rolling",
        selected_pair_id="Bitget:BTC/USDT:USDT|KuCoin:BTC/USDT:USDT",
    )
    rep = PerpPerpRollingStrategy().evaluate(
        account, markets, cfg, source_mode="mcp", updated_at="t", next_refresh_at="t2"
    )
    roll_pairs = [(o.leg_to_roll, o.close_exchange, o.open_exchange) for o in rep.all_roll_opportunities]
    assert ("short", "KuCoin", "Bybit") not in roll_pairs
    assert ("short", "KuCoin", "Bitget") not in roll_pairs
    assert ("long", "Bitget", "Bybit") in roll_pairs
    assert ("long", "Bitget", "OKX") in roll_pairs
    assert ("short", "KuCoin", "OKX") in roll_pairs


def test_spot_perp_with_non_spot_long_sets_long_is_spot_false_on_actions() -> None:
    lin_long = PositionLeg(
        exchange="Bybit", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="long", quantity=1.0,
        entry_price=45900.0, current_price=45910.0, bid=45910.0, ask=45910.1,
        price_source="live_book", funding_rate=0.00005,
    )
    lin_short = PositionLeg(
        exchange="KuCoin", symbol="BTC/USDT:USDT", quote_currency="USDT",
        contract_family="linear", side="short", quantity=1.0,
        entry_price=45920.0, current_price=45930.0, bid=45930.0, ask=45930.1,
        price_source="live_book", funding_rate=0.0001,
    )
    acc = TradingAccount(
        account_id="spot-non-spot",
        name="Spot Strategy on Linear",
        equity=10000.0,
        balance=10000.0,
        open_pnl=0.0,
        positions=[lin_long, lin_short],
    )
    cfg = AccountStrategyConfig(account_id="spot-non-spot", strategy="spot-perp-rolling")
    rep = SpotPerpRollingStrategy().evaluate(
        acc, [], cfg, source_mode="mcp", updated_at="t", next_refresh_at="t2"
    )
    assert rep.scale_in is not None and rep.scale_in.long_is_spot is False
    assert rep.reduce is not None and rep.reduce.long_is_spot is False
    assert any("nie je spot" in w for w in rep.warnings)
