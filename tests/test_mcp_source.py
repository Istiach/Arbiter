"""Unit tests for Arbvantage Streamable HTTP MCP source and OAuth manager."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from arbai.sources.mcp_auth import McpOAuthManager, generate_pkce_pair
from arbai.sources.mcp_source import (
    McpDataSource,
    McpHttpClient,
    parse_active_roll,
    parse_mcp_sse_response,
    summarize_funding_history,
    summarize_spread_history,
    translate_mcp_to_parser_payloads,
)


def _sample_markets() -> list[dict[str, Any]]:
    return [
        {
            "canonical_instrument_id": "inst-kraken-spot",
            "venue": "kraken",
            "symbol": "BTC/USD",
            "base_asset": "BTC",
            "quote_asset": "USD",
            "family": "spot",
            "contract_multiplier": "1",
            "enabled": True,
            "expiry_at": None,
        },
        {
            "canonical_instrument_id": "inst-kucoin-perp",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "base_asset": "BTC",
            "quote_asset": "USDT",
            "family": "linear",
            "contract_multiplier": "0.001",
            "enabled": True,
            "expiry_at": None,
        },
        {
            "canonical_instrument_id": "inst-bybit-usdc",
            "venue": "bybit",
            "symbol": "BTC/USDC:USDC",
            "base_asset": "BTC",
            "quote_asset": "USDC",
            "family": "linear",
            "contract_multiplier": "1",
            "enabled": True,
            "expiry_at": None,
        },
        {
            "canonical_instrument_id": "inst-deribit-inv",
            "venue": "deribit",
            "symbol": "BTC/USD:BTC",
            "base_asset": "BTC",
            "quote_asset": "USD",
            "family": "inverse",
            "contract_multiplier": "1",
            "enabled": True,
            "expiry_at": None,
        },
    ]


def _sample_quotes() -> list[dict[str, Any]]:
    return [
        {
            "canonical_instrument_id": "inst-kraken-spot",
            "venue": "kraken",
            "symbol": "BTC/USD",
            "family": "spot",
            "available": True,
            "bid": "46865.5",
            "ask": "46865.6",
            "mark": None,
            "stale": False,
        },
        {
            "canonical_instrument_id": "inst-kucoin-perp",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "family": "linear",
            "available": True,
            "bid": "46928.7",
            "ask": "46928.8",
            "mark": "46921.2",
            "stale": False,
        },
        {
            "canonical_instrument_id": "inst-bybit-usdc",
            "venue": "bybit",
            "symbol": "BTC/USDC:USDC",
            "family": "linear",
            "available": True,
            "bid": "46844.0",
            "ask": "46844.1",
            "mark": "46838.38",
            "stale": False,
        },
        {
            "canonical_instrument_id": "inst-deribit-inv",
            "venue": "deribit",
            "symbol": "BTC/USD:BTC",
            "family": "inverse",
            "available": True,
            "bid": "46877.5",
            "ask": "46878.0",
            "mark": "46877.42",
            "stale": True,
        },
    ]


def _sample_funding() -> list[dict[str, Any]]:
    return [
        {
            "canonical_instrument_id": "inst-kucoin-perp",
            "venue": "kucoin",
            "symbol": "BTC/USDT:USDT",
            "family": "linear",
            "funding_rate": "0.00029",
            "interval_hours": "8.0",
            "next_funding_at_ms": 1797811200000.0,
        },
        {
            "canonical_instrument_id": "inst-bybit-usdc",
            "venue": "bybit",
            "symbol": "BTC/USDC:USDC",
            "family": "linear",
            "funding_rate": "0.0001",
            "interval_hours": "8.0",
            "next_funding_at_ms": 1797811200000.0,
        },
        {
            "canonical_instrument_id": "inst-deribit-inv",
            "venue": "deribit",
            "symbol": "BTC/USD:BTC",
            "family": "inverse",
            "funding_rate": "0.00000588",
            "interval_hours": "8.0",
            "next_funding_at_ms": 1797811200000.0,
        },
    ]


def test_parse_mcp_sse_response_matches_expected_id() -> None:
    sse = (
        "event: message\n"
        'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{"p":1}}\n\n'
        "event: message\n"
        'data: {"jsonrpc":"2.0","id":7,"result":{"content":[{"type":"text","text":"{\\"ok\\":true}"}]}}\n\n'
        "event: message\n"
        'data: {"jsonrpc":"2.0","id":8,"result":{"content":[]}}\n\n'
    )
    msg = parse_mcp_sse_response(sse, expected_id=7)
    assert msg["id"] == 7
    assert msg["result"]["content"][0]["type"] == "text"


def test_translate_mcp_to_parser_payloads_real_shapes() -> None:
    accounts_list = [
        {"weekly_account_id": "342", "display_ordinal": 17, "state": "enrolled", "trading": True},
        {"weekly_account_id": "360", "display_ordinal": 18, "state": "enrolled", "trading": True},
        {"weekly_account_id": "85", "display_ordinal": 5, "state": "enrolled", "trading": False},
    ]
    account_details = {
        "342": {
            "weekly_account_id": "342",
            "equity_usd": "10074.98",
            "unrealized_pnl_usd": "-42.17",
            "positions": [
                {
                    "venue": "kucoin",
                    "canonical_instrument_id": "inst-kucoin-perp",
                    "instrument_family": "linear",
                    "signed_quantity": "-4000",
                    "average_entry_price": "45464.79",
                    "unrealized_pnl_usd": "-5816.67",
                },
                {
                    "venue": "kraken",
                    "canonical_instrument_id": "inst-kraken-spot",
                    "instrument_family": "spot",
                    "signed_quantity": "4",
                    "average_entry_price": "45433.13",
                    "unrealized_pnl_usd": "5695.66",
                },
            ],
        },
        "360": {
            "weekly_account_id": "360",
            "equity_usd": "9908.01",
            "unrealized_pnl_usd": "147.19",
            "positions": [
                {
                    "venue": "bybit",
                    "canonical_instrument_id": "inst-bybit-usdc",
                    "instrument_family": "linear",
                    "signed_quantity": "4",
                    "average_entry_price": "45654.27",
                    "unrealized_pnl_usd": "4767.46",
                },
                {
                    "venue": "kucoin",
                    "canonical_instrument_id": "inst-kucoin-perp",
                    "instrument_family": "linear",
                    "signed_quantity": "-4000",
                    "average_entry_price": "45718.45",
                    "unrealized_pnl_usd": "-4785.25",
                },
            ],
        },
    }
    fills_by_id = {
        "360": [
            # Paired open
            {"fill_id": "o1", "occurred_at": "2026-12-18T10:00:00Z", "venue": "bybit", "symbol": "BTC/USDC:USDC", "side": "buy", "size": "4", "realized_pnl_usd": "0", "platform_fee_usd": "0"},
            {"fill_id": "o2", "occurred_at": "2026-12-18T10:00:01Z", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "side": "sell", "size": "4", "realized_pnl_usd": "0", "platform_fee_usd": "-50"},
            # Single-leg roll on short leg (+100 rpnl - 20 fee = +80)
            {"fill_id": "r1", "occurred_at": "2026-12-18T11:00:00Z", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "side": "buy", "size": "1", "realized_pnl_usd": "100", "platform_fee_usd": "-10"},
            {"fill_id": "r2", "occurred_at": "2026-12-18T11:00:01Z", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "side": "sell", "size": "1", "realized_pnl_usd": "0", "platform_fee_usd": "-10"},
        ]
    }

    accounts, markets, warnings = translate_mcp_to_parser_payloads(
        accounts_list=accounts_list,
        account_details_by_id=account_details,
        markets_list=_sample_markets(),
        quotes_list=_sample_quotes(),
        funding_list=_sample_funding(),
        account_fills_by_id=fills_by_id,
        now_epoch_sec=1797796000.0,
    )

    assert [a.account_id for a in accounts] == ["342", "360"]
    acc_342, acc_360 = accounts
    assert acc_342.name == "Arbvantage #342 (Acc 17)"
    assert acc_360.name == "Arbvantage #360 (Acc 18)"

    assert acc_342.long_leg is not None and acc_342.short_leg is not None
    assert acc_342.long_leg.contract_family == "spot"
    assert acc_342.long_leg.price_source == "live_book"
    assert acc_342.long_leg.bid == pytest.approx(46865.5)
    assert acc_342.short_leg.quantity == pytest.approx(4.0)
    assert acc_342.short_leg.price_source == "live_book"

    assert acc_360.short_leg is not None
    assert acc_360.short_leg.quantity == pytest.approx(4.0)
    assert acc_360.cycle_realized_pnl_usd == pytest.approx(80.0)

    assert any(m.symbol == "BTC/USD" and m.contract_family == "spot" for m in markets)
    # Stale flag is stored per market (for card badge) and NOT emitted as a top banner warning.
    deribit_inv = next(m for m in markets if m.exchange == "Deribit" and m.symbol == "BTC/USD:BTC")
    kucoin_perp = next(m for m in markets if m.exchange == "KuCoin" and m.symbol == "BTC/USDT:USDT")
    assert deribit_inv.is_stale is True
    assert kucoin_perp.is_stale is False
    assert not any("stale" in w.lower() for w in warnings)

    account_details_with_inv = dict(account_details)
    account_details_with_inv["360"] = {
        "weekly_account_id": "360",
        "equity_usd": "9908.01",
        "unrealized_pnl_usd": "0",
        "positions": [
            {
                "venue": "deribit",
                "canonical_instrument_id": "inst-deribit-inv",
                "instrument_family": "inverse",
                "signed_quantity": "-47000",
                "average_entry_price": "47000",
                "unrealized_pnl_usd": "0",
            }
        ],
    }
    _a2, m2, warnings_inv = translate_mcp_to_parser_payloads(
        accounts_list=accounts_list,
        account_details_by_id=account_details_with_inv,
        markets_list=_sample_markets(),
        quotes_list=_sample_quotes(),
        funding_list=_sample_funding(),
        now_epoch_sec=1797796000.0,
    )
    deribit_inv_2 = next(m for m in m2 if m.exchange == "Deribit" and m.symbol == "BTC/USD:BTC")
    assert deribit_inv_2.is_stale is True
    assert not any("stale" in w.lower() for w in warnings_inv)


def test_mcp_http_client_handles_sse_session_401_and_503(tmp_path: Path) -> None:
    auth_path = tmp_path / "mcp_auth.json"
    auth_path.write_text(
        json.dumps(
            {
                "client_id": "cid-1",
                "resource": "https://api.arbvantage.com/mcp",
                "token_endpoint": "https://api.arbvantage.com/oauth/token",
                "access_token": "expired-token",
                "refresh_token": "ref-1",
                "expires_at": None,
            }
        ),
        encoding="utf-8",
    )
    mgr = McpOAuthManager(auth_path=auth_path)
    mcp_client = McpHttpClient(mgr)

    seen_sessions: list[str | None] = []
    call_attempts = 0
    refresh_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_attempts, refresh_calls
        if str(request.url) == "https://api.arbvantage.com/oauth/token":
            refresh_calls += 1
            return httpx.Response(
                200,
                json={"access_token": "fresh-token", "refresh_token": "ref-2", "expires_in": 3600},
            )
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        if method == "initialize":
            if request.headers.get("authorization") != "Bearer fresh-token":
                return httpx.Response(401, json={"error": "unauthorized"})
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "sess-abc", "Content-Type": "application/json"},
                json={"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2025-03-26"}},
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/call":
            seen_sessions.append(request.headers.get("mcp-session-id"))
            call_attempts += 1
            if call_attempts == 1:
                return httpx.Response(
                    200,
                    headers={"Content-Type": "application/json"},
                    json={
                        "jsonrpc": "2.0",
                        "id": body["id"],
                        "result": {
                            "isError": True,
                            "content": [{"type": "text", "text": '{"error":"owner_unavailable","status":503}'}],
                        },
                    },
                )
            sse = (
                "event: message\n"
                f'data: {{"jsonrpc":"2.0","id":{body["id"]},"result":{{"content":[{{"type":"text","text":"{{\\"ok\\":true,\\"n\\":42}}"}}]}}}}\n\n'
            )
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=sse)
        return httpx.Response(400)

    async def run() -> dict[str, Any]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await mcp_client.call_tool(client, "get_account", {"weekly_account_id": "360"})

    result = asyncio.run(run())
    assert result == {"ok": True, "n": 42}
    assert refresh_calls == 1
    assert call_attempts == 2
    assert seen_sessions == ["sess-abc", "sess-abc"]


def test_mcp_fills_cache_incremental_and_version_skip(tmp_path: Path) -> None:
    auth_path = tmp_path / "mcp_auth.json"
    auth_path.write_text(
        json.dumps(
            {
                "client_id": "cid-1",
                "access_token": "tok-1",
                "expires_at": None,
            }
        ),
        encoding="utf-8",
    )
    source = McpDataSource(auth_manager=McpOAuthManager(auth_path=auth_path))

    fill_calls = 0
    current_fills = [
        {"fill_id": "f2", "occurred_at": "2026-12-20T02:00:00Z"},
        {"fill_id": "f1", "occurred_at": "2026-12-20T01:00:00Z"},
    ]

    async def fake_call_tool(_client: Any, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        nonlocal fill_calls
        assert name == "list_fills"
        fill_calls += 1
        offset = int((arguments or {}).get("offset") or 0)
        if offset == 0:
            return {"fills": current_fills[:2], "next_offset": None}
        return {"fills": [], "next_offset": None}

    source._client.call_tool = fake_call_tool  # type: ignore[method-assign]

    async def run() -> None:
        async with httpx.AsyncClient() as client:
            first = await source._fetch_fills_cached(client, "360", account_version=10)
            assert [f["fill_id"] for f in first] == ["f2", "f1"]
            assert fill_calls == 1

            # Same version -> 0 calls
            second = await source._fetch_fills_cached(client, "360", account_version=10)
            assert [f["fill_id"] for f in second] == ["f2", "f1"]
            assert fill_calls == 1

            # New fill arrives and version bumps -> fetches only page 0 and merges cleanly
            current_fills.insert(0, {"fill_id": "f3", "occurred_at": "2026-12-20T03:00:00Z"})
            third = await source._fetch_fills_cached(client, "360", account_version=11)
            assert [f["fill_id"] for f in third] == ["f3", "f2", "f1"]
            assert fill_calls == 2

    asyncio.run(run())


def test_mcp_data_source_disconnected_warning(tmp_path: Path) -> None:
    mgr = McpOAuthManager(auth_path=tmp_path / "missing.json")
    source = McpDataSource(auth_manager=mgr)
    accounts, markets, warnings = asyncio.run(source.fetch_snapshot())
    assert accounts == []
    assert markets == []
    assert any("Pripojiť MCP" in w for w in warnings)


def test_oauth_manager_pkce_state_and_disconnect(tmp_path: Path) -> None:
    verifier, challenge = generate_pkce_pair()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    assert challenge == expected

    auth_path = tmp_path / "mcp_auth.json"
    mgr = McpOAuthManager(auth_path=auth_path)
    assert not mgr.is_connected()
    assert mgr.get_status()["connected"] is False

    mgr._state = {"client_id": "c1", "access_token": "secret", "refresh_token": "ref", "expires_at": None}
    mgr._save()
    status = mgr.get_status()
    assert status["connected"] is True
    assert status["has_refresh_token"] is True
    assert "secret" not in json.dumps(status)

    with pytest.raises(ValueError):
        asyncio.run(mgr.complete_auth_flow(code="abc", state="bad-state"))

    mgr.disconnect()
    assert not mgr.is_connected()
    assert not auth_path.exists()


def test_summarize_spread_history_higher_and_lower() -> None:
    vals = [-20.0, -10.0, 0.0, 10.0, 20.0]
    s_high = summarize_spread_history(vals, target=10.0, direction="higher")
    assert s_high["min"] == -20.0
    assert s_high["median"] == 0.0
    assert s_high["max"] == 20.0
    assert s_high["count"] == 5
    assert s_high["hits"] == 2
    assert s_high["hit_pct"] == 40.0
    assert s_high["status"] == "good"

    s_low_rare = summarize_spread_history(vals, target=-20.0, direction="lower")
    assert s_low_rare["hits"] == 1
    assert s_low_rare["hit_pct"] == 20.0

    vals_10 = [float(i) for i in range(10)]
    s_rare = summarize_spread_history(vals_10, target=9.0, direction="higher")
    assert s_rare["hits"] == 1
    assert s_rare["hit_pct"] == 10.0
    assert s_rare["status"] == "rare"

    s_none = summarize_spread_history(vals_10, target=15.0, direction="higher")
    assert s_none["hits"] == 0
    assert s_none["hit_pct"] == 0.0
    assert s_none["status"] == "none"


def test_fetch_spread_history_batch_caches_and_inverts_reversed_pairs(tmp_path: Path) -> None:
    auth_path = tmp_path / "mcp_auth.json"
    auth_path.write_text(
        json.dumps({"client_id": "cid-1", "access_token": "tok-1", "expires_at": None}),
        encoding="utf-8",
    )
    source = McpDataSource(auth_manager=McpOAuthManager(auth_path=auth_path))
    source._update_instrument_map(
        [
            {"canonical_instrument_id": "aaa-id", "venue": "bybit", "symbol": "BTC/USDT:USDT"},
            {"canonical_instrument_id": "bbb-id", "venue": "kucoin", "symbol": "BTC/USDT:USDT"},
            {"canonical_instrument_id": "ccc-id", "venue": "gate", "symbol": "BTC/USDT:USDT"},
        ]
    )

    calls: list[tuple[str, dict[str, Any]]] = []

    async def fake_ensure_init(_client: Any, force_refresh_token: bool = False) -> str:
        return "tok-1"

    async def fake_call_tool(_client: Any, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append((name, dict(arguments or {})))
        return {
            "points": [
                {"spread": "10.0"},
                {"spread": "20.0"},
                {"spread": "30.0"},
            ]
        }

    source._client.ensure_initialized = fake_ensure_init  # type: ignore[method-assign]
    source._client.call_tool = fake_call_tool  # type: ignore[method-assign]

    items = [
        {
            "key": "fwd",
            "sell_exchange": "Bybit",
            "sell_symbol": "BTC/USDT:USDT",
            "buy_exchange": "KuCoin",
            "buy_symbol": "BTC/USDT:USDT",
            "target": 20.0,
            "direction": "higher",
        },
        {
            "key": "rev",
            "sell_exchange": "KuCoin",
            "sell_symbol": "BTC/USDT:USDT",
            "buy_exchange": "Bybit",
            "buy_symbol": "BTC/USDT:USDT",
            "target": -20.0,
            "direction": "lower",
        },
    ]

    res1 = asyncio.run(source.fetch_spread_history_batch(items, timeframe="15m", limit=96))
    assert len(calls) == 1
    assert res1["fwd"]["median"] == 20.0
    assert res1["fwd"]["hits"] == 2
    assert res1["rev"]["min"] == -30.0
    assert res1["rev"]["median"] == -20.0
    assert res1["rev"]["max"] == -10.0
    assert res1["rev"]["hits"] == 2

    # Second call reuses cache -> 0 new MCP calls
    res2 = asyncio.run(source.fetch_spread_history_batch(items, timeframe="15m", limit=96))
    assert len(calls) == 1
    assert res2 == res1

    # Gate.io normalizes idempotently and matches MCP venue "gate"
    gate_items = [
        {
            "key": "gate_kucoin",
            "sell_exchange": "Gate.io",
            "sell_symbol": "BTC/USDT:USDT",
            "buy_exchange": "KuCoin",
            "buy_symbol": "BTC/USDT:USDT",
            "target": 18.65,
            "direction": "higher",
        }
    ]
    res_gate = asyncio.run(source.fetch_spread_history_batch(gate_items, timeframe="15m", limit=96))
    assert "gate_kucoin" in res_gate
    assert res_gate["gate_kucoin"]["count"] == 3
    assert len(calls) == 2


def test_summarize_funding_history_normalizes_8h_and_1h() -> None:
    kucoin = summarize_funding_history(
        {
            "interval_hours": 8.0,
            "stats": {"min": -0.000043, "max": 0.000293, "avg": 0.00006, "count": 21},
        }
    )
    assert kucoin is not None
    assert kucoin["avg_8h"] == pytest.approx(0.00006)
    assert kucoin["count"] == 21

    deribit = summarize_funding_history(
        {
            "interval_hours": 1.0,
            "stats": {"min": -0.00005, "max": 0.00001, "avg": -0.000005, "count": 168},
        }
    )
    assert deribit is not None
    assert deribit["avg_8h"] == pytest.approx(-0.00004)
    assert deribit["min_8h"] == pytest.approx(-0.0004)
    assert deribit["max_8h"] == pytest.approx(0.00008)

    assert summarize_funding_history({"interval_hours": 8.0, "stats": {"avg": None, "count": 0}}) is None


def test_fetch_funding_history_batch_cache(tmp_path: Path) -> None:
    auth_path = tmp_path / "mcp_auth.json"
    auth_path.write_text(
        json.dumps(
            {
                "access_token": "tok",
                "expires_at": 9999999999.0,
                "token_endpoint": "https://api.arbvantage.com/oauth/token",
            }
        ),
        encoding="utf-8",
    )
    source = McpDataSource(auth_manager=McpOAuthManager(auth_path=auth_path))
    source._inst_id_by_key = {("KuCoin", "BTC/USDT:USDT"): "id-kucoin-btc"}
    calls: list[str] = []

    async def fake_ensure_init(_client: httpx.AsyncClient) -> None:
        return None

    async def fake_call_tool(_client: httpx.AsyncClient, name: str, _args: dict[str, Any]) -> dict[str, Any]:
        calls.append(name)
        if name == "get_funding_history":
            return {"interval_hours": 8.0, "stats": {"avg": 0.0001, "min": 0.0, "max": 0.0002, "count": 21}}
        return {}

    source._client.ensure_initialized = fake_ensure_init  # type: ignore[method-assign]
    source._client.call_tool = fake_call_tool  # type: ignore[method-assign]

    f1 = asyncio.run(
        source.fetch_funding_history_batch([{"exchange": "KuCoin", "symbol": "BTC/USDT:USDT"}])
    )
    f2 = asyncio.run(
        source.fetch_funding_history_batch([{"exchange": "KuCoin", "symbol": "BTC/USDT:USDT"}])
    )
    assert f1["kucoin|btc/usdt:usdt"]["avg_8h"] == pytest.approx(0.0001)
    assert f2 == f1
    assert calls.count("get_funding_history") == 1


def test_parse_active_roll_detects_running_and_ignores_stopped() -> None:
    assert parse_active_roll(None) is None
    assert parse_active_roll({"weekly_account_id": "342", "roll": None}) is None

    stopped_status = {
        "weekly_account_id": "360",
        "roll": {
            "id": "2eabac3c-dd6e-4f64-9fe8-7d1d79b64da0",
            "phase": "stopped",
            "stop_reason": "trader",
            "waiting_delta": False,
            "working": None,
            "hedge_order": None,
            "delta": "-25",
        },
        "legs": [
            {"role": "maker", "venue": "bybit", "symbol": "BTC/USDC:USDC", "side": "sell"},
            {"role": "hedge", "venue": "bitget", "symbol": "BTC/USDC:USDC", "side": "buy"},
        ],
    }
    assert parse_active_roll(stopped_status) is None

    running_status = {
        "weekly_account_id": "360",
        "roll": {
            "id": "roll-active-1",
            "phase": "running",
            "waiting_delta": False,
            "working": None,
            "hedge_order": None,
            "delta": "18.5",
        },
        "legs": [
            {"role": "maker", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "side": "buy"},
            {"role": "hedge", "venue": "gate", "symbol": "BTC/USDT:USDT", "side": "sell"},
        ],
    }
    parsed = parse_active_roll(running_status)
    assert parsed is not None
    assert parsed.roll_id == "roll-active-1"
    assert parsed.phase == "running"
    assert parsed.maker_exchange == "KuCoin"
    assert parsed.maker_symbol == "BTC/USDT:USDT"
    assert parsed.maker_side == "buy"
    assert parsed.hedge_exchange == "Gate.io"
    assert parsed.hedge_symbol == "BTC/USDT:USDT"
    assert parsed.hedge_side == "sell"
    assert parsed.delta == "18.5"

    waiting_status = {
        "weekly_account_id": "360",
        "roll": {
            "id": "roll-wait-1",
            "phase": "idle",
            "waiting_delta": True,
            "working": None,
            "hedge_order": None,
        },
        "legs": [
            {"role": "maker", "venue": "bybit", "symbol": "BTC/USDT:USDT", "side": "sell"},
            {"role": "hedge", "venue": "kucoin", "symbol": "BTC/USDT:USDT", "side": "buy"},
        ],
    }
    parsed_wait = parse_active_roll(waiting_status)
    assert parsed_wait is not None
    assert parsed_wait.roll_id == "roll-wait-1"

    accounts_list = [
        {"weekly_account_id": "342", "display_ordinal": 17, "trading": True, "state": "enrolled"},
        {"weekly_account_id": "360", "display_ordinal": 18, "trading": True, "state": "enrolled"},
    ]
    account_details = {
        "342": {"weekly_account_id": "342", "equity_usd": "10000", "unrealized_pnl_usd": "0", "positions": []},
        "360": {"weekly_account_id": "360", "equity_usd": "10000", "unrealized_pnl_usd": "0", "positions": []},
    }
    accounts, _markets, _warnings = translate_mcp_to_parser_payloads(
        accounts_list=accounts_list,
        account_details_by_id=account_details,
        markets_list=_sample_markets(),
        quotes_list=_sample_quotes(),
        funding_list=_sample_funding(),
        account_spread_status_by_id={"342": {"weekly_account_id": "342", "roll": None}, "360": running_status},
        now_epoch_sec=1797796000.0,
    )
    by_id = {a.account_id: a for a in accounts}
    assert by_id["342"].active_roll is None
    assert by_id["360"].active_roll is not None
    assert by_id["360"].active_roll.roll_id == "roll-active-1"
    assert by_id["360"].active_roll.maker_exchange == "KuCoin"
    assert by_id["360"].active_roll.hedge_exchange == "Gate.io"


def test_oauth_concurrent_refresh_deduplicates_http_post(tmp_path: Path) -> None:
    auth_path = tmp_path / "mcp_auth.json"
    auth_path.write_text(
        json.dumps(
            {
                "client_id": "cid-1",
                "resource": "https://api.arbvantage.com/mcp",
                "token_endpoint": "https://api.arbvantage.com/oauth/token",
                "access_token": "old-tok",
                "refresh_token": "ref-1",
                "expires_at": None,
            }
        ),
        encoding="utf-8",
    )
    mgr = McpOAuthManager(auth_path=auth_path)
    refresh_calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal refresh_calls
        if str(request.url) == "https://api.arbvantage.com/oauth/token":
            refresh_calls += 1
            await asyncio.sleep(0.05)
            return httpx.Response(
                200,
                json={"access_token": "new-tok", "refresh_token": "ref-2", "expires_in": 3600},
            )
        return httpx.Response(404)

    async def run() -> list[str]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return list(
                await asyncio.gather(
                    mgr.get_valid_access_token(client, force_refresh=True),
                    mgr.get_valid_access_token(client, force_refresh=True),
                )
            )

    tokens = asyncio.run(run())
    assert tokens == ["new-tok", "new-tok"]
    assert refresh_calls == 1


def test_translate_mcp_emits_health_and_unresolved_warnings() -> None:
    accounts_list = [
        {"weekly_account_id": "101", "display_ordinal": 1, "trading": True, "state": "enrolled"},
        {"weekly_account_id": "102", "display_ordinal": 2, "trading": True, "state": "enrolled"},
    ]
    account_details = {
        "101": {
            "weekly_account_id": "101",
            "equity_usd": "10000",
            "unrealized_pnl_usd": "0",
            "health": "healthy",
            "unresolved_orders": 0,
            "unresolved_positions": 0,
            "positions": [],
        },
        "102": {
            "weekly_account_id": "102",
            "equity_usd": "9900",
            "unrealized_pnl_usd": "0",
            "health": "degraded",
            "unresolved_orders": 1,
            "unresolved_positions": 0,
            "positions": [],
        },
    }
    _accounts, _markets, warnings = translate_mcp_to_parser_payloads(
        accounts_list=accounts_list,
        account_details_by_id=account_details,
        markets_list=_sample_markets(),
        quotes_list=_sample_quotes(),
        funding_list=_sample_funding(),
        now_epoch_sec=1797796000.0,
    )
    assert not any("#101" in w for w in warnings)
    assert any("#102" in w and "degraded" in w for w in warnings)
    assert any("#102" in w and "orders=1" in w for w in warnings)
