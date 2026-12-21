"""Unit tests for Arbvantage API JSON payload parser."""

from __future__ import annotations

import pytest

from arbai.models import AccountStrategyConfig
from arbai.sources.arbvantage_parser import (
    _compute_cycle_realized_pnl,
    has_unlisted_spot_balance,
    needs_account_fills,
    normalize_venue,
    parse_arbvantage_payloads,
)
from arbai.sources.playwright_source import is_single_account_query
from arbai.strategies.perp_perp_rolling import PerpPerpRollingStrategy
from arbai.strategies.spot_perp_rolling import SpotPerpRollingStrategy


def _sample_payloads():
    me_accounts = {
        "accounts": [
            {
                "account": {
                    "account_kind": "challenge",
                    "account_id": "303",
                    "run_id": 2,
                    "status": "ACTIVE",
                    "equity_usd": "10011.84",
                },
                "balance_usd": "10011.84",
                "profit_usd": "11.84",
            },
            {
                "account": {
                    "account_kind": "challenge",
                    "account_id": "85",
                    "run_id": 1,
                    "status": "FINALIZING",
                    "equity_usd": "15840.15",
                },
                "balance_usd": "15840.15",
                "profit_usd": "5840.15",
            },
        ]
    }
    catalog = {
        "instruments": [
            {
                "canonical_instrument_id": "id-usdc",
                "venue": "binance",
                "symbol": "BTC/USDC:USDC",
                "base_asset": "BTC",
                "quote_asset": "USDC",
                "family": "linear",
                "expiry_at": None,
                "enabled": True,
            },
            {
                "canonical_instrument_id": "id-usdt",
                "venue": "binance",
                "symbol": "BTC/USDT:USDT",
                "base_asset": "BTC",
                "quote_asset": "USDT",
                "family": "linear",
                "expiry_at": None,
                "enabled": True,
            },
            {
                "canonical_instrument_id": "id-inv",
                "venue": "binance",
                "symbol": "BTC/USD:BTC",
                "base_asset": "BTC",
                "quote_asset": "USD",
                "family": "inverse",
                "expiry_at": None,
                "enabled": True,
            },
        ]
    }
    details = {
        "303": {
            "account": {
                "weekly_account_id": 303,
                "equity_usd": "10011.85",
                "unrealized_pnl_usd": "16.25",
                "positions": [
                    {
                        "venue": "binance",
                        "canonical_instrument_id": "id-usdc",
                        "instrument_family": "linear",
                        "signed_quantity": "1",
                        "average_entry_price": "46700.72",
                        "unrealized_pnl_usd": "-1216.58",
                    },
                    {
                        "venue": "binance",
                        "canonical_instrument_id": "id-usdt",
                        "instrument_family": "linear",
                        "signed_quantity": "-1",
                        "average_entry_price": "46750.74",
                        "unrealized_pnl_usd": "1232.83",
                    },
                ],
            }
        }
    }
    funding_rates = {
        "rates": [
            {
                "exchange": "binance",
                "symbol": "BTC/USDC:USDC",
                "base": "BTC",
                "quote": "USDC",
                "funding_rate": -0.00003547,
                "mark_price": 45441.90,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
            {
                "exchange": "binance",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": 0.00000733,
                "mark_price": 45475.75,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
            {
                "exchange": "binance",
                "symbol": "BTC/USD:BTC",
                "base": "BTC",
                "quote": "USD",
                "funding_rate": -0.000005,
                "mark_price": 45433.42,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": True,
            },
            {
                "exchange": "okx",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": 0.000120,
                "mark_price": None,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
            {
                "exchange": "krakenfutures",
                "symbol": "BTC/USD:USD",
                "base": "BTC",
                "quote": "USD",
                "funding_rate": -0.0000036,
                "mark_price": 45449.40,
                "next_funding_at": 1797300000000.0,
                "interval_hours": 1.0,
                "inverse": False,
            },
        ]
    }
    return me_accounts, catalog, details, funding_rates


def test_normalize_venue() -> None:
    assert normalize_venue("krakenfutures") == "Kraken"
    assert normalize_venue("kucoinfutures") == "KuCoin"
    assert normalize_venue("gateio") == "Gate.io"
    assert normalize_venue("okx") == "OKX"


def test_parse_arbvantage_payloads_and_strategy_eval() -> None:
    me_accounts, catalog, details, funding_rates = _sample_payloads()
    fallback_prices = {("OKX", "BTC/USDT:USDT"): 45490.0}

    accounts, markets, warnings = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        fallback_prices=fallback_prices,
        now_epoch_sec=1797296400.0,
    )

    assert warnings == []
    # Only ACTIVE account 303 included; FINALIZING account 85 skipped
    assert len(accounts) == 1
    acc = accounts[0]
    assert acc.account_id == "303"
    assert acc.equity == pytest.approx(10011.85)
    assert acc.long_leg is not None
    assert acc.long_leg.exchange == "Binance"
    assert acc.long_leg.symbol == "BTC/USDC:USDC"
    assert acc.long_leg.current_price == pytest.approx(45441.90)
    assert acc.short_leg is not None
    assert acc.short_leg.exchange == "Binance"
    assert acc.short_leg.symbol == "BTC/USDT:USDT"
    assert acc.short_leg.current_price == pytest.approx(45475.75)

    okx_quote = next(m for m in markets if m.exchange == "OKX")
    assert okx_quote.price == pytest.approx(45490.0)

    inv_quote = next(m for m in markets if m.symbol == "BTC/USD:BTC")
    assert inv_quote.contract_family == "inverse"

    report = PerpPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(account_id="303", slippage_bps=0.0),
        source_mode="live",
        updated_at="2026-12-15T01:00:00Z",
        next_refresh_at="2026-12-15T01:05:00Z",
        warnings=warnings,
    )

    # Inverse contract appears in market_rows (with no linear roll eval) but not in linear roll opps
    inv_row = next(r for r in report.market_rows if r.symbol == "BTC/USD:BTC")
    assert inv_row.contract_family == "inverse"
    assert inv_row.short_roll_net_usd is None
    assert inv_row.long_roll_net_usd is None
    assert all(o.open_symbol != "BTC/USD:BTC" for o in report.top_opportunities)
    assert len(report.top_opportunities) == 1
    assert report.current_combined_funding_8h_usd > 0


def test_missing_price_warning_only_for_active_assets() -> None:
    me_accounts, catalog, details, funding_rates = _sample_payloads()
    # Add ETH rate with mark_price=None (user only holds BTC) -> should NOT warn
    funding_rates["rates"].append(
        {
            "exchange": "okx",
            "symbol": "ETH/USDT:USDT",
            "base": "ETH",
            "quote": "USDT",
            "funding_rate": 0.0001,
            "mark_price": None,
            "next_funding_at": 1797321600000.0,
            "interval_hours": 8.0,
            "inverse": False,
        }
    )

    _, _, warnings_no_btc_missing = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        fallback_prices={("OKX", "BTC/USDT:USDT"): 45490.0},
        now_epoch_sec=1797296400.0,
    )
    assert warnings_no_btc_missing == []

    # Without fallback for BTC OKX -> SHOULD warn about OKX BTC/USDT:USDT only
    _, _, warnings_btc_missing = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        fallback_prices={},
        now_epoch_sec=1797296400.0,
    )
    assert len(warnings_btc_missing) == 1
    assert "OKX BTC/USDT:USDT" in warnings_btc_missing[0]
    assert "ETH/USDT:USDT" not in warnings_btc_missing[0]


def test_ws_quotes_override_mark_and_use_executable_bid_ask() -> None:
    me_accounts, catalog, details, funding_rates = _sample_payloads()
    funding_rates["rates"].append(
        {
            "exchange": "bybit",
            "symbol": "BTC/USDC:USDC",
            "base": "BTC",
            "quote": "USDC",
            "funding_rate": -0.000005,
            "mark_price": 45411.0,
            "next_funding_at": 1797321600000.0,
            "interval_hours": 8.0,
            "inverse": False,
        }
    )
    ws_quotes = {
        ("Binance", "BTC/USDC:USDC"): {
            "bid": 45440.0,
            "ask": 45442.0,  # Long close (SELL ASK POST) uses 45442.0
            "funding_rate": -0.000040,
        },
        ("Binance", "BTC/USDT:USDT"): {
            "bid": 45470.0,  # Short close (BUY BID POST) uses 45470.0
            "ask": 45472.0,
            "funding_rate": 0.000010,
        },
        ("OKX", "BTC/USDT:USDT"): {
            "bid": 45510.0,  # Short open (SELL BID Taker) uses 45510.0
            "ask": 45512.0,
            "funding_rate": 0.000150,
        },
        ("Bybit", "BTC/USDC:USDC"): {
            "bid": 45410.0,
            "ask": 45412.0,  # Long open (BUY ASK Taker) uses 45412.0
            "funding_rate": -0.000005,
        },
    }

    accounts, markets, warnings = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        fallback_prices={("OKX", "BTC/USDT:USDT"): 45000.0},
        ws_quotes=ws_quotes,
        now_epoch_sec=1797296400.0,
    )

    assert warnings == []
    acc = accounts[0]
    assert acc.long_leg is not None
    assert acc.long_leg.price_source == "live_book"
    assert acc.long_leg.bid == pytest.approx(45440.0)
    assert acc.long_leg.ask == pytest.approx(45442.0)

    assert acc.short_leg is not None
    assert acc.short_leg.price_source == "live_book"
    assert acc.short_leg.bid == pytest.approx(45470.0)

    okx_q = next(m for m in markets if m.exchange == "OKX")
    assert okx_q.price_source == "live_book"
    assert okx_q.bid == pytest.approx(45510.0)
    assert okx_q.ask == pytest.approx(45512.0)

    report = PerpPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(
            account_id="303",
            maker_fee_rate=0.0,
            taker_fee_rate=0.0003,
            slippage_bps=0.0,
            min_net_roll_profit_usd=5.0,
        ),
        source_mode="live",
        updated_at="2026-12-15T02:00:00Z",
        next_refresh_at="2026-12-15T02:05:00Z",
        warnings=warnings,
    )

    short_okx = next(
        o
        for o in report.top_opportunities
        if o.leg_to_roll == "short" and o.open_exchange == "OKX"
    )
    assert short_okx.price_source == "live_book"
    assert short_okx.close_price == pytest.approx(45470.0)
    assert short_okx.open_price == pytest.approx(45510.0)
    assert short_okx.gross_gap_usd == pytest.approx(40.0)

    long_bybit = next(
        o
        for o in report.top_opportunities
        if o.leg_to_roll == "long" and o.open_exchange == "Bybit"
    )
    assert long_bybit.price_source == "live_book"
    assert long_bybit.close_price == pytest.approx(45442.0)
    assert long_bybit.open_price == pytest.approx(45412.0)
    assert long_bybit.gross_gap_usd == pytest.approx(30.0)


def test_parse_spot_position_preserves_spot_family_and_ws_book() -> None:
    me_accounts, catalog, details, funding_rates = _sample_payloads()
    catalog["instruments"].append(
        {
            "canonical_instrument_id": "id-spot-btc",
            "venue": "binance",
            "symbol": "BTC/USDT",
            "base_asset": "BTC",
            "quote_asset": "USDT",
            "family": "spot",
            "expiry_at": None,
            "enabled": True,
        }
    )
    details["303"]["account"]["positions"][0] = {
        "venue": "binance",
        "canonical_instrument_id": "id-spot-btc",
        "instrument_family": "spot",
        "signed_quantity": "1",
        "average_entry_price": "45400.0",
        "unrealized_pnl_usd": "40.0",
    }
    ws_quotes = {
        ("Binance", "BTC/USDT"): {
            "market_type": "spot",
            "bid": 45450.0,
            "ask": 45452.0,
        },
        ("Binance", "BTC/USDT:USDT"): {
            "market_type": "swap",
            "bid": 45480.0,
            "ask": 45482.0,
            "funding_rate": 0.000020,
        },
    }

    accounts, markets, warnings = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        fallback_prices={("OKX", "BTC/USDT:USDT"): 45490.0},
        ws_quotes=ws_quotes,
        now_epoch_sec=1797296400.0,
    )

    assert warnings == []
    acc = accounts[0]
    assert acc.long_leg is not None
    assert acc.long_leg.contract_family == "spot"
    assert acc.long_leg.symbol == "BTC/USDT"
    assert acc.long_leg.funding_rate == pytest.approx(0.0)
    assert acc.long_leg.price_source == "live_book"
    assert acc.long_leg.bid == pytest.approx(45450.0)
    assert acc.long_leg.ask == pytest.approx(45452.0)
    assert acc.long_leg.current_price == pytest.approx(45451.0)
    assert acc.short_leg is not None
    assert acc.short_leg.contract_family == "linear"
    assert acc.short_leg.current_price == pytest.approx(45481.0)

    spot_quote = next(
        m
        for m in markets
        if m.contract_family == "spot"
        and m.exchange == "Binance"
        and m.symbol == "BTC/USDT"
    )
    assert spot_quote.price == pytest.approx(45451.0)
    assert spot_quote.funding_rate == pytest.approx(0.0)


def test_is_single_account_query() -> None:
    assert (
        is_single_account_query("https://api.arbvantage.com/me/accounts?offset=0&limit=1")
        is True
    )
    assert (
        is_single_account_query(
            "https://api.arbvantage.com/me/accounts?limit=1&include_sparkline=false"
        )
        is True
    )
    assert (
        is_single_account_query(
            "https://api.arbvantage.com/me/accounts?offset=0&limit=100&include_sparkline=false"
        )
        is False
    )
    assert (
        is_single_account_query("https://api.arbvantage.com/me/accounts") is False
    )


def test_contract_multiplier_normalizes_kucoin_contracts_to_base_coin() -> None:
    me_accounts = {
        "accounts": [
            {
                "account": {
                    "account_kind": "challenge",
                    "account_id": "308",
                    "run_id": 2,
                    "status": "ACTIVE",
                    "equity_usd": "9975.50",
                },
                "balance_usd": "9975.50",
                "profit_usd": "-24.50",
            }
        ]
    }
    catalog = {
        "instruments": [
            {
                "canonical_instrument_id": "id-deribit-spot",
                "venue": "deribit",
                "symbol": "BTC/USDC",
                "base_asset": "BTC",
                "quote_asset": "USDC",
                "family": "spot",
                "contract_multiplier": "1",
                "expiry_at": None,
                "enabled": True,
            },
            {
                "canonical_instrument_id": "id-kucoin-perp",
                "venue": "kucoin",
                "symbol": "BTC/USDT:USDT",
                "base_asset": "BTC",
                "quote_asset": "USDT",
                "family": "linear",
                "contract_multiplier": "0.001",
                "expiry_at": None,
                "enabled": True,
            },
            {
                "canonical_instrument_id": "id-binance-perp",
                "venue": "binance",
                "symbol": "BTC/USDT:USDT",
                "base_asset": "BTC",
                "quote_asset": "USDT",
                "family": "linear",
                "contract_multiplier": "1",
                "expiry_at": None,
                "enabled": True,
            },
        ]
    }
    details = {
        "308": {
            "account": {
                "weekly_account_id": 308,
                "equity_usd": "9975.50",
                "unrealized_pnl_usd": "-24.50",
                "positions": [
                    {
                        "venue": "deribit",
                        "canonical_instrument_id": "id-deribit-spot",
                        "instrument_family": "spot",
                        "signed_quantity": "1",
                        "average_entry_price": "45037.31",
                        "unrealized_pnl_usd": "-12.27",
                    },
                    {
                        "venue": "kucoin",
                        "canonical_instrument_id": "id-kucoin-perp",
                        "instrument_family": "linear",
                        "signed_quantity": "-1000",
                        "average_entry_price": "45053.34",
                        "unrealized_pnl_usd": "8.69",
                    },
                ],
            }
        }
    }
    funding_rates = {
        "rates": [
            {
                "exchange": "kucoin",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": 0.000057,
                "mark_price": 45044.65,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
            {
                "exchange": "binance",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": 0.000100,
                "mark_price": 45085.00,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
        ]
    }
    ws_quotes = {
        ("Deribit", "BTC/USDC"): {
            "market_type": "spot",
            "bid": 45025.03,
            "ask": 45025.04,
        },
        ("KuCoin", "BTC/USDT:USDT"): {
            "market_type": "swap",
            "bid": 45044.60,
            "ask": 45044.70,
            "funding_rate": 0.000057,
        },
        ("Binance", "BTC/USDT:USDT"): {
            "market_type": "swap",
            "bid": 45085.00,
            "ask": 45085.10,
            "funding_rate": 0.000100,
        },
    }

    accounts, markets, warnings = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        ws_quotes=ws_quotes,
        now_epoch_sec=1797296400.0,
    )

    assert warnings == []
    acc = accounts[0]
    assert acc.long_leg is not None
    assert acc.long_leg.quantity == pytest.approx(1.0)
    assert acc.short_leg is not None
    assert acc.short_leg.quantity == pytest.approx(1.0)
    assert acc.short_leg.contract_multiplier == pytest.approx(0.001)

    report = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(
            account_id="308",
            strategy="spot-perp-rolling",
            slippage_bps=0.0,
        ),
        source_mode="live",
        updated_at="2026-12-15T10:15:00Z",
        next_refresh_at="2026-12-15T10:20:00Z",
        warnings=warnings,
    )

    assert report.warnings == []
    assert report.current_short_funding_8h_usd == pytest.approx(2.57, abs=0.05)
    assert len(report.top_opportunities) == 1
    assert report.top_opportunities[0].open_exchange == "Binance"
    assert report.top_opportunities[0].funding_delta_8h_usd > 0
    assert report.top_opportunities[0].signal == "GO"


def test_parse_spot_wallet_balance_with_fills_and_fallback() -> None:
    me_accounts = {
        "accounts": [
            {
                "account": {
                    "account_kind": "challenge",
                    "account_id": "342",
                    "run_id": 2,
                    "status": "ACTIVE",
                    "equity_usd": "10150.56",
                },
                "balance_usd": "10150.56",
                "profit_usd": "150.56",
            }
        ]
    }
    catalog = {
        "instruments": [
            {
                "canonical_instrument_id": "kr-spot-btc",
                "venue": "kraken",
                "symbol": "BTC/USD",
                "base_asset": "BTC",
                "quote_asset": "USD",
                "family": "spot",
                "contract_multiplier": "1",
                "enabled": True,
            },
            {
                "canonical_instrument_id": "kc-perp-btc",
                "venue": "kucoin",
                "symbol": "BTC/USDT:USDT",
                "base_asset": "BTC",
                "quote_asset": "USDT",
                "family": "linear",
                "contract_multiplier": "0.001",
                "enabled": True,
            },
            {
                "canonical_instrument_id": "bn-perp-btc",
                "venue": "binance",
                "symbol": "BTC/USDT:USDT",
                "base_asset": "BTC",
                "quote_asset": "USDT",
                "family": "linear",
                "contract_multiplier": "1",
                "enabled": True,
            },
        ]
    }
    details = {
        "342": {
            "account": {
                "weekly_account_id": 342,
                "equity_usd": "10150.56",
                "unrealized_pnl_usd": "191.29",
                "balances": {
                    "coins": [
                        {
                            "coin": "USDT",
                            "wallet": "9959.28",
                            "total": "9790.46",
                            "price_usd": "1",
                            "value_usd": "9790.46",
                        },
                        {
                            "coin": "BTC",
                            "wallet": "4",
                            "total": "4",
                            "price_usd": "45523.16",
                            "value_usd": "182092.64",
                        },
                        {
                            "coin": "USD",
                            "wallet": "-181732.5388",
                            "total": "-181732.5388",
                            "price_usd": "1",
                            "value_usd": "-181732.5388",
                        },
                    ]
                },
                "positions": [
                    {
                        "venue": "kucoin",
                        "canonical_instrument_id": "kc-perp-btc",
                        "instrument_family": "linear",
                        "signed_quantity": "-4000",
                        "average_entry_price": "45464.7926",
                        "unrealized_pnl_usd": "-114.23",
                    }
                ],
            }
        }
    }
    assert has_unlisted_spot_balance(details["342"]) is True

    funding_rates = {
        "rates": [
            {
                "exchange": "kucoin",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": 0.000075,
                "mark_price": 45512.75,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
            {
                "exchange": "binance",
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "funding_rate": 0.000120,
                "mark_price": 45550.0,
                "next_funding_at": 1797321600000.0,
                "interval_hours": 8.0,
                "inverse": False,
            },
        ]
    }
    ws_quotes = {
        ("Kraken", "BTC/USD"): {
            "market_type": "spot",
            "bid": 45520.0,
            "ask": 45522.0,
        },
        ("KuCoin", "BTC/USDT:USDT"): {
            "market_type": "swap",
            "bid": 45512.0,
            "ask": 45513.0,
            "funding_rate": 0.000075,
        },
        ("Binance", "BTC/USDT:USDT"): {
            "market_type": "swap",
            "bid": 45550.0,
            "ask": 45551.0,
            "funding_rate": 0.000120,
        },
    }
    fills = {
        "342": [
            {
                "fill_id": "f1",
                "venue": "kraken",
                "symbol": "BTC/USD",
                "instrument_family": "spot",
                "side": "buy",
                "size": "1.5",
                "price": "45400.0",
                "notional": "68100.0",
                "quote_asset": "USD",
                "wallet_coin": "BTC",
                "occurred_at": "2026-12-17T15:39:00+00:00",
            },
            {
                "fill_id": "f2",
                "venue": "kraken",
                "symbol": "BTC/USD",
                "instrument_family": "spot",
                "side": "buy",
                "size": "2.5",
                "price": "45453.01552",
                "notional": "113632.5388",
                "quote_asset": "USD",
                "wallet_coin": "BTC",
                "occurred_at": "2026-12-17T15:44:26+00:00",
            },
        ]
    }

    # 1) With fills: reconstructs Kraken BTC/USD spot leg + evaluates Spot-Perp in roll mode
    accounts, markets, warnings = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        ws_quotes=ws_quotes,
        account_fills_by_id=fills,
        now_epoch_sec=1797296400.0,
    )
    assert warnings == []
    acc = accounts[0]
    assert acc.long_leg is not None
    assert acc.long_leg.exchange == "Kraken"
    assert acc.long_leg.symbol == "BTC/USD"
    assert acc.long_leg.contract_family == "spot"
    assert acc.long_leg.quantity == pytest.approx(4.0)
    assert acc.long_leg.entry_price == pytest.approx(45433.1347, abs=1e-4)
    assert acc.long_leg.bid == pytest.approx(45520.0)
    assert acc.long_leg.ask == pytest.approx(45522.0)
    assert acc.long_leg.price_source == "live_book"

    report = SpotPerpRollingStrategy().evaluate(
        acc,
        markets,
        AccountStrategyConfig(
            account_id="342",
            strategy="spot-perp-rolling",
            slippage_bps=0.0,
        ),
        source_mode="live",
        updated_at="2026-12-17T16:10:00Z",
        next_refresh_at="2026-12-17T16:15:00Z",
        warnings=warnings,
    )
    assert report.report_mode == "roll"
    assert report.warnings == []
    assert len(report.top_opportunities) == 1
    assert report.top_opportunities[0].open_exchange == "Binance"
    assert report.scale_in is not None
    assert report.reduce is not None

    # 2) Without fills: falls back cleanly using negative USD balance + catalog lookup
    accounts_fb, _, _ = parse_arbvantage_payloads(
        me_accounts_body=me_accounts,
        catalog_body=catalog,
        account_details_by_id=details,
        funding_rates_body=funding_rates,
        ws_quotes=ws_quotes,
        now_epoch_sec=1797296400.0,
    )
    acc_fb = accounts_fb[0]
    assert acc_fb.long_leg is not None
    assert acc_fb.long_leg.exchange == "Kraken"
    assert acc_fb.long_leg.symbol == "BTC/USD"
    assert acc_fb.long_leg.quantity == pytest.approx(4.0)
    assert acc_fb.long_leg.entry_price == pytest.approx(181732.5388 / 4.0, abs=1e-4)


def test_cycle_realized_pnl_tracks_roll_and_resets_when_flat() -> None:
    roll_fills = [
        {
            "fill_id": "1",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-17T15:50:00+00:00",
        },
        {
            "fill_id": "2",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-17T15:50:05+00:00",
        },
        # Mid-cycle roll of Short OKX -> KuCoin realizes -$381.55
        {
            "fill_id": "3",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "-381.55",
            "occurred_at": "2026-12-17T16:34:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-17T16:34:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(roll_fills) == pytest.approx(-381.55)
    assert needs_account_fills(
        {
            "account": {
                "realized_pnl_usd": "-381.55",
                "positions": [{"signed_quantity": "4.0"}],
            }
        }
    ) is True

    # Closing everything flat resets cycle_realized_pnl_usd to 0 for the next cycle
    closed_and_reopened = roll_fills + [
        {
            "fill_id": "5",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "1371.87",
            "occurred_at": "2026-12-17T17:04:00+00:00",
        },
        {
            "fill_id": "6",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "-977.59",
            "occurred_at": "2026-12-17T17:04:01+00:00",
        },
        {
            "fill_id": "7",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "buy",
            "size": "2.8",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-17T17:08:00+00:00",
        },
        {
            "fill_id": "8",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "2.8",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-17T17:08:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(closed_and_reopened) == pytest.approx(0.0)


def test_cycle_realized_pnl_ignores_partial_paired_reduce_and_scales_roll() -> None:
    open_fills = [
        {
            "fill_id": "1",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-18T15:00:00+00:00",
        },
        {
            "fill_id": "2",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-18T15:00:01+00:00",
        },
    ]

    # 1. Partial paired reduce (4.0 -> 1.896 BTC) in interleaved clips with +$43.12 total realized PnL
    partial_reduce_fills = open_fills + [
        {
            "fill_id": "3",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "sell",
            "size": "1.104",
            "realized_pnl_usd": "-10.00",
            "occurred_at": "2026-12-18T17:58:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "1.104",
            "realized_pnl_usd": "32.12",
            "occurred_at": "2026-12-18T17:58:01+00:00",
        },
        {
            "fill_id": "5",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "sell",
            "size": "1.000",
            "realized_pnl_usd": "-5.00",
            "occurred_at": "2026-12-18T17:59:00+00:00",
        },
        {
            "fill_id": "6",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "1.000",
            "realized_pnl_usd": "26.00",
            "occurred_at": "2026-12-18T17:59:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(partial_reduce_fills) == pytest.approx(0.0)

    # 2. Single-leg roll (-$381.55) followed by partial paired reduce (4.0 -> 2.0 BTC)
    roll_then_reduce = open_fills + [
        {
            "fill_id": "3",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "-381.55",
            "occurred_at": "2026-12-18T16:00:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-18T16:00:01+00:00",
        },
        {
            "fill_id": "5",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "sell",
            "size": "2.0",
            "realized_pnl_usd": "50.0",
            "occurred_at": "2026-12-18T17:00:00+00:00",
        },
        {
            "fill_id": "6",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "2.0",
            "realized_pnl_usd": "10.0",
            "occurred_at": "2026-12-18T17:00:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(roll_then_reduce) == pytest.approx(-190.775)

    # 3. Open-first single-leg roll (new short opens before old short closes)
    open_first_roll = open_fills + [
        {
            "fill_id": "3",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-18T16:00:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "-381.55",
            "occurred_at": "2026-12-18T16:00:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(open_first_roll) == pytest.approx(-381.55)

    # 4. Partial paired reduce (4.0 -> 2.0) followed by single-leg roll (2.0 BTC, -$100.0)
    reduce_then_roll = open_fills + [
        {
            "fill_id": "3",
            "venue": "bitget",
            "symbol": "BTC/USDC:USDC",
            "side": "sell",
            "size": "2.0",
            "realized_pnl_usd": "30.0",
            "occurred_at": "2026-12-18T16:00:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "2.0",
            "realized_pnl_usd": "13.12",
            "occurred_at": "2026-12-18T16:00:01+00:00",
        },
        {
            "fill_id": "5",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "2.0",
            "realized_pnl_usd": "-100.0",
            "occurred_at": "2026-12-18T17:00:00+00:00",
        },
        {
            "fill_id": "6",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "2.0",
            "realized_pnl_usd": "0",
            "occurred_at": "2026-12-18T17:00:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(reduce_then_roll) == pytest.approx(-100.0)


def test_cycle_realized_pnl_carries_roll_fees_only_and_scales_on_reduce() -> None:
    open_with_fees = [
        {
            "fill_id": "1",
            "venue": "bitget",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "platform_fee_usd": "0",
            "occurred_at": "2026-12-19T00:00:00+00:00",
        },
        {
            "fill_id": "2",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "platform_fee_usd": "-54.00",
            "occurred_at": "2026-12-19T00:00:01+00:00",
        },
    ]
    # Paired open fees must NOT be carried (evaluate_reduce deducts flat entry fees).
    assert _compute_cycle_realized_pnl(open_with_fees) == pytest.approx(0.0)

    # Partial paired reduce fees must also NOT be carried.
    open_and_partial_reduce = open_with_fees + [
        {
            "fill_id": "3",
            "venue": "bitget",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "2.0",
            "realized_pnl_usd": "20.00",
            "platform_fee_usd": "0",
            "occurred_at": "2026-12-19T01:00:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "2.0",
            "realized_pnl_usd": "10.00",
            "platform_fee_usd": "-27.00",
            "occurred_at": "2026-12-19T01:00:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(open_and_partial_reduce) == pytest.approx(0.0)

    # Close-first single-leg roll carries both rpnl (-381.55) and roll open fee (-54.00).
    close_first_roll = open_with_fees + [
        {
            "fill_id": "3",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "-381.55",
            "platform_fee_usd": "0",
            "occurred_at": "2026-12-19T01:00:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "platform_fee_usd": "-54.00",
            "occurred_at": "2026-12-19T01:00:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(close_first_roll) == pytest.approx(-435.55)

    # 50% paired reduce scales carried roll rpnl+fees proportionally (-435.55 / 2 = -217.775).
    roll_then_half_reduce = close_first_roll + [
        {
            "fill_id": "5",
            "venue": "bitget",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "2.0",
            "realized_pnl_usd": "50.00",
            "platform_fee_usd": "0",
            "occurred_at": "2026-12-19T02:00:00+00:00",
        },
        {
            "fill_id": "6",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "2.0",
            "realized_pnl_usd": "10.00",
            "platform_fee_usd": "-27.00",
            "occurred_at": "2026-12-19T02:00:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(roll_then_half_reduce) == pytest.approx(-217.775)

    # Open-first single-leg roll also carries both rpnl (-381.55) and roll open fee (-54.00).
    open_first_roll = open_with_fees + [
        {
            "fill_id": "3",
            "venue": "okx",
            "symbol": "BTC/USDT:USDT",
            "side": "sell",
            "size": "4.0",
            "realized_pnl_usd": "0",
            "platform_fee_usd": "-54.00",
            "occurred_at": "2026-12-19T01:00:00+00:00",
        },
        {
            "fill_id": "4",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "side": "buy",
            "size": "4.0",
            "realized_pnl_usd": "-381.55",
            "platform_fee_usd": "0",
            "occurred_at": "2026-12-19T01:00:01+00:00",
        },
    ]
    assert _compute_cycle_realized_pnl(open_first_roll) == pytest.approx(-435.55)
