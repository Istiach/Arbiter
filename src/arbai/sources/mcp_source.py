"""Official Streamable HTTP MCP data source for Arbvantage."""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from typing import Any, Literal

import httpx

from arbai.models import ActiveRollInfo, PerpMarketQuote, TradingAccount
from arbai.sources.arbvantage_parser import (
    needs_account_fills,
    normalize_venue,
    parse_arbvantage_payloads,
)
from arbai.sources.base import ArbvantageDataSource
from arbai.sources.mcp_auth import (
    DEFAULT_MCP_URL,
    McpAuthRequiredError,
    McpOAuthManager,
)

_MCP_PROTOCOL_VERSION = "2025-03-26"
_MAX_FILLS_PAGES = 50
_FILLS_PAGE_SIZE = 100
_RETRY_BACKOFFS_SEC = (0.4, 0.8)
_SPREAD_CACHE_TTL_SEC = 300.0
_FUNDING_HIST_CACHE_TTL_SEC = 900.0
_INACTIVE_ROLL_PHASES = frozenset(
    {
        "stopped",
        "completed",
        "complete",
        "done",
        "finished",
        "cancelled",
        "canceled",
        "failed",
        "error",
        "closed",
        "inactive",
        "idle",
    }
)


def parse_active_roll(status_body: dict[str, Any] | None) -> ActiveRollInfo | None:
    """Extracts an active roll from an Arbvantage MCP get_spread_status payload."""
    if not isinstance(status_body, dict):
        return None
    roll = status_body.get("roll")
    if not isinstance(roll, dict):
        return None

    phase = str(roll.get("phase") or "").strip().lower()
    is_active = (
        (bool(phase) and phase not in _INACTIVE_ROLL_PHASES)
        or roll.get("waiting_delta") is True
        or roll.get("working") is not None
        or roll.get("hedge_order") is not None
    )
    if not is_active:
        return None

    legs = status_body.get("legs")
    if not isinstance(legs, list):
        return None

    maker_leg: dict[str, Any] | None = None
    hedge_leg: dict[str, Any] | None = None
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        role = str(leg.get("role") or "").strip().lower()
        if role == "maker":
            maker_leg = leg
        elif role == "hedge":
            hedge_leg = leg

    if not maker_leg or not hedge_leg:
        return None

    maker_exchange = normalize_venue(str(maker_leg.get("venue") or ""))
    maker_symbol = str(maker_leg.get("symbol") or "").strip()
    maker_side = str(maker_leg.get("side") or "").strip().lower()
    hedge_exchange = normalize_venue(str(hedge_leg.get("venue") or ""))
    hedge_symbol = str(hedge_leg.get("symbol") or "").strip()
    hedge_side = str(hedge_leg.get("side") or "").strip().lower()

    if (
        not maker_exchange
        or not maker_symbol
        or maker_side not in ("buy", "sell")
        or not hedge_exchange
        or not hedge_symbol
        or hedge_side not in ("buy", "sell")
    ):
        return None

    raw_id = roll.get("id")
    raw_delta = roll.get("delta")
    return ActiveRollInfo(
        roll_id=str(raw_id) if raw_id is not None else None,
        phase=phase or "running",
        maker_exchange=maker_exchange,
        maker_symbol=maker_symbol,
        maker_side="buy" if maker_side == "buy" else "sell",
        hedge_exchange=hedge_exchange,
        hedge_symbol=hedge_symbol,
        hedge_side="buy" if hedge_side == "buy" else "sell",
        delta=str(raw_delta) if raw_delta is not None else None,
    )


def summarize_funding_history(body: dict[str, Any]) -> dict[str, Any] | None:
    """Normalizes Arbvantage get_funding_history stats to 8h fractional equivalents."""
    stats = body.get("stats") or {}
    raw_avg = stats.get("avg")
    try:
        count = int(stats.get("count") or 0)
    except (TypeError, ValueError):
        return None
    if raw_avg is None or count <= 0:
        return None
    try:
        avg = float(raw_avg)
    except (TypeError, ValueError):
        return None
    try:
        interval_hours = float(body.get("interval_hours") or 8.0)
    except (TypeError, ValueError):
        interval_hours = 8.0
    if interval_hours <= 0:
        interval_hours = 8.0
    factor = 8.0 / interval_hours

    raw_min = stats.get("min")
    raw_max = stats.get("max")
    try:
        min_8h = float(raw_min) * factor if raw_min is not None else None
    except (TypeError, ValueError):
        min_8h = None
    try:
        max_8h = float(raw_max) * factor if raw_max is not None else None
    except (TypeError, ValueError):
        max_8h = None

    return {
        "avg_8h": avg * factor,
        "min_8h": min_8h,
        "max_8h": max_8h,
        "count": count,
        "interval_hours": interval_hours,
    }


def summarize_spread_history(
    values: list[float],
    *,
    target: float | None,
    direction: Literal["higher", "lower"] = "lower",
) -> dict[str, Any]:
    """Summarizes historical spread values with min/median/max and target hit rate."""
    if not values:
        return {
            "min": None,
            "median": None,
            "max": None,
            "count": 0,
            "hits": 0,
            "hit_pct": 0.0,
            "status": "none",
        }
    min_v = min(values)
    max_v = max(values)
    med_v = float(statistics.median(values))
    count = len(values)
    hits = 0
    hit_pct = 0.0
    status: Literal["good", "rare", "none"] = "none"
    if target is not None:
        if direction == "higher":
            hits = sum(1 for v in values if v >= target - 1e-9)
        else:
            hits = sum(1 for v in values if v <= target + 1e-9)
        hit_pct = round((hits / count) * 100.0, 1)
        if hit_pct >= 15.0:
            status = "good"
        elif hits > 0:
            status = "rare"
        else:
            status = "none"
    return {
        "min": round(min_v, 2),
        "median": round(med_v, 2),
        "max": round(max_v, 2),
        "count": count,
        "hits": hits,
        "hit_pct": hit_pct,
        "status": status,
    }


class McpToolError(RuntimeError):
    """Raised when an MCP JSON-RPC call returns an error."""


def _is_transient_tool_error(message: str) -> bool:
    lower = message.lower()
    return "owner_unavailable" in lower or '"status":503' in lower or "503" in lower


def parse_mcp_sse_response(
    raw_text: str,
    expected_id: int | None = None,
) -> dict[str, Any]:
    """Parses a Streamable HTTP text/event-stream body into a JSON-RPC message."""
    messages: list[dict[str, Any]] = []
    data_lines: list[str] = []

    def _flush() -> None:
        nonlocal data_lines
        if not data_lines:
            return
        payload = "\n".join(data_lines).strip()
        data_lines = []
        if not payload or payload == "[DONE]":
            return
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            return
        if isinstance(obj, dict):
            messages.append(obj)

    for line in raw_text.splitlines():
        if not line.strip():
            _flush()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip(" "))
    _flush()

    if not messages:
        raise McpToolError("MCP SSE odpoveď neobsahuje validnú JSON-RPC správu.")

    if expected_id is not None:
        for msg in messages:
            if msg.get("id") == expected_id:
                return msg

    for msg in reversed(messages):
        if "result" in msg or "error" in msg:
            return msg
    return messages[-1]


def _unwrap_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    """Extracts structured dict payload from an MCP tools/call result object."""
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured

    content = result.get("content") or []
    text_parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            text_parts.append(str(block.get("text") or ""))
    combined = "\n".join(text_parts).strip()
    if not combined:
        return {}
    try:
        parsed = json.loads(combined)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        return {"text": combined}


class McpHttpClient:
    """Minimal Streamable HTTP JSON-RPC client for Arbvantage MCP."""

    def __init__(
        self,
        auth_manager: McpOAuthManager,
        mcp_url: str = DEFAULT_MCP_URL,
    ) -> None:
        self.auth_manager = auth_manager
        self.mcp_url = mcp_url.rstrip("/")
        self._session_id: str | None = None
        self._protocol_version: str = _MCP_PROTOCOL_VERSION
        self._initialized: bool = False
        self._next_id: int = 1
        self._init_lock = asyncio.Lock()

    def _alloc_id(self) -> int:
        req_id = self._next_id
        self._next_id += 1
        return req_id

    def _reset_session(self) -> None:
        self._session_id = None
        self._initialized = False

    def _build_headers(self, token: str, *, include_session: bool = True) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": self._protocol_version,
        }
        if include_session and self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _parse_response(
        self, response: httpx.Response, expected_id: int
    ) -> dict[str, Any]:
        content_type = (response.headers.get("content-type") or "").lower()
        if "text/event-stream" in content_type:
            return parse_mcp_sse_response(response.text, expected_id=expected_id)
        try:
            body = response.json()
        except ValueError as exc:
            raise McpToolError(
                f"Neplatná JSON odpoveď z MCP (HTTP {response.status_code})."
            ) from exc
        if not isinstance(body, dict):
            raise McpToolError("MCP odpoveď nie je JSON objekt.")
        return body

    async def ensure_initialized(
        self, client: httpx.AsyncClient, *, force_refresh_token: bool = False
    ) -> str:
        """Ensures an initialized MCP session exists and returns the active bearer token."""
        token = await self.auth_manager.get_valid_access_token(
            client, force_refresh=force_refresh_token
        )
        if self._initialized:
            return token

        async with self._init_lock:
            if self._initialized:
                return token
            init_id = self._alloc_id()
            init_payload = {
                "jsonrpc": "2.0",
                "id": init_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": _MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "ArbAI-Arbiter", "version": "0.1.0"},
                },
            }
            resp = await client.post(
                self.mcp_url,
                json=init_payload,
                headers=self._build_headers(token, include_session=False),
            )
            if resp.status_code == 401 and not force_refresh_token:
                token = await self.auth_manager.get_valid_access_token(
                    client, force_refresh=True
                )
                resp = await client.post(
                    self.mcp_url,
                    json=init_payload,
                    headers=self._build_headers(token, include_session=False),
                )
            if resp.status_code == 401:
                raise McpAuthRequiredError(
                    "Arbvantage MCP odmietol prístupový token (HTTP 401)."
                )
            if resp.status_code >= 400:
                raise McpToolError(
                    f"MCP initialize zlyhal (HTTP {resp.status_code})."
                )

            session_id = resp.headers.get("mcp-session-id")
            if session_id:
                self._session_id = session_id

            init_msg = self._parse_response(resp, expected_id=init_id)
            if "error" in init_msg:
                raise McpToolError(f"MCP initialize chyba: {init_msg['error']}")
            server_version = (init_msg.get("result") or {}).get("protocolVersion")
            if isinstance(server_version, str) and server_version:
                self._protocol_version = server_version

            # Send initialized notification (best effort per MCP spec).
            notif_resp = await client.post(
                self.mcp_url,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                headers=self._build_headers(token, include_session=True),
            )
            if notif_resp.status_code >= 400 and notif_resp.status_code not in (400, 405):
                raise McpToolError(
                    f"MCP notifications/initialized zlyhal (HTTP {notif_resp.status_code})."
                )

            self._initialized = True
            return token

    async def call_tool(
        self,
        client: httpx.AsyncClient,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Calls an MCP tool with automatic 401 token refresh, 404 re-init, and 503 retry."""
        auth_retried = False
        session_retried = False
        transient_attempt = 0

        while True:
            token = await self.ensure_initialized(client)
            req_id = self._alloc_id()
            payload = {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            }
            resp = await client.post(
                self.mcp_url,
                json=payload,
                headers=self._build_headers(token, include_session=True),
            )

            if resp.status_code == 401:
                if not auth_retried:
                    auth_retried = True
                    self._reset_session()
                    await self.ensure_initialized(client, force_refresh_token=True)
                    continue
                raise McpAuthRequiredError(
                    "Arbvantage MCP odmietol prístupový token (HTTP 401)."
                )

            if resp.status_code == 404 and not session_retried:
                session_retried = True
                self._reset_session()
                continue

            if resp.status_code == 503 and transient_attempt < len(_RETRY_BACKOFFS_SEC):
                delay = _RETRY_BACKOFFS_SEC[transient_attempt]
                transient_attempt += 1
                await asyncio.sleep(delay)
                continue

            if resp.status_code >= 400:
                raise McpToolError(
                    f"MCP tool `{name}` zlyhal (HTTP {resp.status_code})."
                )

            message = self._parse_response(resp, expected_id=req_id)
            if "error" in message:
                err_str = str(message["error"])
                if (
                    _is_transient_tool_error(err_str)
                    and transient_attempt < len(_RETRY_BACKOFFS_SEC)
                ):
                    delay = _RETRY_BACKOFFS_SEC[transient_attempt]
                    transient_attempt += 1
                    await asyncio.sleep(delay)
                    continue
                raise McpToolError(f"MCP tool `{name}` chyba: {err_str}")

            result = message.get("result") or {}
            if result.get("isError"):
                unwrapped = _unwrap_tool_result(result)
                err_text = json.dumps(unwrapped, ensure_ascii=False)
                if (
                    _is_transient_tool_error(err_text)
                    and transient_attempt < len(_RETRY_BACKOFFS_SEC)
                ):
                    delay = _RETRY_BACKOFFS_SEC[transient_attempt]
                    transient_attempt += 1
                    await asyncio.sleep(delay)
                    continue
                raise McpToolError(f"MCP tool `{name}` vrátil chybu: {err_text}")

            return _unwrap_tool_result(result)


def translate_mcp_to_parser_payloads(
    *,
    accounts_list: list[dict[str, Any]],
    account_details_by_id: dict[str, dict[str, Any]],
    markets_list: list[dict[str, Any]],
    quotes_list: list[dict[str, Any]],
    funding_list: list[dict[str, Any]],
    account_fills_by_id: dict[str, list[dict[str, Any]]] | None = None,
    account_spread_status_by_id: dict[str, dict[str, Any]] | None = None,
    now_epoch_sec: float | None = None,
) -> tuple[list[TradingAccount], list[PerpMarketQuote], list[str]]:
    """Adapts Arbvantage MCP tool payloads into parse_arbvantage_payloads format."""
    by_inst_id: dict[str, dict[str, Any]] = {}
    for inst in markets_list:
        cid = inst.get("canonical_instrument_id")
        if cid:
            by_inst_id[str(cid)] = inst

    quotes_by_inst_id: dict[str, dict[str, Any]] = {}
    ws_quotes: dict[tuple[str, str], dict[str, Any]] = {}
    stale_keys: set[tuple[str, str]] = set()
    for quote in quotes_list:
        cid = quote.get("canonical_instrument_id")
        if cid:
            quotes_by_inst_id[str(cid)] = quote
        venue_raw = str(quote.get("venue") or quote.get("exchange") or "")
        venue = normalize_venue(venue_raw)
        symbol = str(quote.get("symbol") or "")
        if not venue or not symbol:
            continue
        q_family = str(quote.get("family") or "linear").lower()
        if quote.get("stale") is True:
            stale_keys.add((venue, symbol))
        if not bool(quote.get("available", True)):
            continue
        try:
            bid = float(quote.get("bid") or 0.0)
            ask = float(quote.get("ask") or 0.0)
        except (TypeError, ValueError):
            bid = 0.0
            ask = 0.0
        if bid > 0 and ask > 0:
            ws_quotes[(venue, symbol)] = {
                "bid": bid,
                "ask": ask,
                "market_type": "spot" if q_family == "spot" else "perp",
            }

    rates_payload: list[dict[str, Any]] = []
    for rate in funding_list:
        cid = str(rate.get("canonical_instrument_id") or "")
        inst = by_inst_id.get(cid) or {}
        quote = quotes_by_inst_id.get(cid) or {}
        family = str(rate.get("family") or inst.get("family") or "linear").lower()
        rates_payload.append(
            {
                "exchange": rate.get("venue") or rate.get("exchange") or inst.get("venue") or "",
                "symbol": rate.get("symbol") or inst.get("symbol") or "",
                "base": inst.get("base_asset") or "",
                "quote": inst.get("quote_asset") or "",
                "inverse": family == "inverse",
                "funding_rate": rate.get("funding_rate"),
                "interval_hours": rate.get("interval_hours"),
                "next_funding_at": rate.get("next_funding_at_ms"),
                "mark_price": quote.get("mark"),
            }
        )

    trading_accounts = [acc for acc in accounts_list if acc.get("trading") is True]
    selected_accounts = (
        trading_accounts
        if trading_accounts
        else [acc for acc in accounts_list if str(acc.get("state") or "").lower() == "enrolled"]
    )

    ordinal_by_id: dict[str, Any] = {}
    me_accounts: list[dict[str, Any]] = []
    wrapped_details: dict[str, dict[str, Any]] = {}

    for acc in selected_accounts:
        acc_id = str(acc.get("weekly_account_id") or "")
        if not acc_id:
            continue
        if acc.get("display_ordinal") is not None:
            ordinal_by_id[acc_id] = acc.get("display_ordinal")
        detail = account_details_by_id.get(acc_id) or {}
        equity_usd = detail.get("equity_usd")
        me_accounts.append(
            {
                "account": {
                    "account_id": acc_id,
                    "status": "ACTIVE",
                    "run_id": None,
                    "equity_usd": equity_usd,
                },
                "balance_usd": equity_usd,
            }
        )
        if detail:
            wrapped_details[acc_id] = {"account": detail}

    accounts, markets, warnings = parse_arbvantage_payloads(
        me_accounts_body={"accounts": me_accounts},
        catalog_body={"instruments": markets_list},
        funding_rates_body={"rates": rates_payload},
        account_details_by_id=wrapped_details,
        ws_quotes=ws_quotes,
        account_fills_by_id=account_fills_by_id or {},
        now_epoch_sec=now_epoch_sec,
    )

    if stale_keys:
        markets = [
            m.model_copy(update={"is_stale": True})
            if (m.exchange, m.symbol) in stale_keys
            else m
            for m in markets
        ]

    enriched_accounts: list[TradingAccount] = []
    for acc in accounts:
        updates: dict[str, Any] = {}
        ordinal = ordinal_by_id.get(acc.account_id)
        if ordinal is not None:
            updates["name"] = f"Arbvantage #{acc.account_id} (Acc {ordinal})"
        active_roll = parse_active_roll(
            (account_spread_status_by_id or {}).get(acc.account_id)
        )
        if active_roll is not None:
            updates["active_roll"] = active_roll
        detail = account_details_by_id.get(acc.account_id) or {}
        health = detail.get("health")
        if health is not None and str(health).strip().lower() != "healthy":
            warnings.append(
                f"Arbvantage účet #{acc.account_id} hlási stav '{health}'."
            )
        try:
            unresolved_orders = int(detail.get("unresolved_orders") or 0)
        except (TypeError, ValueError):
            unresolved_orders = 0
        try:
            unresolved_positions = int(detail.get("unresolved_positions") or 0)
        except (TypeError, ValueError):
            unresolved_positions = 0
        if unresolved_orders > 0 or unresolved_positions > 0:
            warnings.append(
                f"Arbvantage účet #{acc.account_id} má nevybavené príkazy/pozície "
                f"(orders={unresolved_orders}, positions={unresolved_positions})."
            )
        if updates:
            acc = acc.model_copy(update=updates)
        enriched_accounts.append(acc)

    return enriched_accounts, markets, warnings


class McpDataSource(ArbvantageDataSource):
    """Reads live Arbvantage data via the official Streamable HTTP MCP server."""

    source_name = "mcp"

    def __init__(
        self,
        auth_manager: McpOAuthManager | None = None,
        mcp_url: str = DEFAULT_MCP_URL,
    ) -> None:
        self.auth_manager = auth_manager or McpOAuthManager(mcp_url=mcp_url)
        self.mcp_url = mcp_url.rstrip("/")
        self._client = McpHttpClient(self.auth_manager, mcp_url=self.mcp_url)
        self._fills_cache: dict[str, dict[str, Any]] = {}
        self._inst_id_by_key: dict[tuple[str, str], str] = {}
        self._spread_cache: dict[tuple[str, str, str, int], tuple[float, list[float]]] = {}
        self._funding_hist_cache: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}

    def _update_instrument_map(self, markets_list: list[dict[str, Any]]) -> None:
        for inst in markets_list:
            cid = inst.get("canonical_instrument_id")
            venue = normalize_venue(str(inst.get("venue") or inst.get("exchange") or ""))
            symbol = str(inst.get("symbol") or "")
            if cid and venue and symbol:
                self._inst_id_by_key[(venue, symbol)] = str(cid)

    async def _ensure_instrument_map(self, client: httpx.AsyncClient) -> None:
        if self._inst_id_by_key:
            return
        markets_list = await self._paginate(client, "list_markets", "markets", limit=100)
        self._update_instrument_map(markets_list)

    async def fetch_spread_history_batch(
        self,
        items: list[dict[str, Any]],
        *,
        timeframe: str = "15m",
        limit: int = 96,
    ) -> dict[str, dict[str, Any]]:
        """Fetches and summarizes cached 24h spread history for a batch of card pairs."""
        if not self.auth_manager.is_connected() or not items:
            return {}

        now = time.time()
        resolved: list[tuple[dict[str, Any], str, str, str, str]] = []
        to_fetch: dict[tuple[str, str, str, int], tuple[str, str]] = {}

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                await self._client.ensure_initialized(client)
                await self._ensure_instrument_map(client)

                for item in items:
                    key = str(item.get("key") or "")
                    if not key:
                        continue
                    sell_k = (
                        normalize_venue(str(item.get("sell_exchange") or "")),
                        str(item.get("sell_symbol") or ""),
                    )
                    buy_k = (
                        normalize_venue(str(item.get("buy_exchange") or "")),
                        str(item.get("buy_symbol") or ""),
                    )
                    sell_id = self._inst_id_by_key.get(sell_k)
                    buy_id = self._inst_id_by_key.get(buy_k)
                    if not sell_id or not buy_id or sell_id == buy_id:
                        continue
                    canon_sell, canon_buy = (
                        (sell_id, buy_id) if sell_id < buy_id else (buy_id, sell_id)
                    )
                    cache_key = (canon_sell, canon_buy, timeframe, limit)
                    cached = self._spread_cache.get(cache_key)
                    if cached is None or (now - cached[0]) >= _SPREAD_CACHE_TTL_SEC:
                        to_fetch[cache_key] = (canon_sell, canon_buy)
                    resolved.append((item, sell_id, buy_id, canon_sell, canon_buy))

                if to_fetch:
                    sem = asyncio.Semaphore(4)

                    async def _fetch_one(
                        ck: tuple[str, str, str, int], cs: str, cb: str
                    ) -> None:
                        async with sem:
                            try:
                                body = await self._client.call_tool(
                                    client,
                                    "get_spread_history",
                                    {
                                        "sell_id": cs,
                                        "buy_id": cb,
                                        "timeframe": timeframe,
                                        "limit": limit,
                                    },
                                )
                                points = body.get("points") or []
                                vals: list[float] = []
                                for pt in points:
                                    raw = pt.get("spread")
                                    if raw is None:
                                        continue
                                    try:
                                        vals.append(float(raw))
                                    except (TypeError, ValueError):
                                        continue
                                self._spread_cache[ck] = (time.time(), vals)
                            except (McpToolError, httpx.HTTPError):
                                pass

                    await asyncio.gather(
                        *[_fetch_one(ck, cs, cb) for ck, (cs, cb) in to_fetch.items()]
                    )
        except McpAuthRequiredError:
            return {}

        results: dict[str, dict[str, Any]] = {}
        for item, sell_id, buy_id, canon_sell, canon_buy in resolved:
            cache_key = (canon_sell, canon_buy, timeframe, limit)
            cached = self._spread_cache.get(cache_key)
            if cached is None:
                continue
            vals = cached[1]
            oriented = (
                vals if (sell_id == canon_sell and buy_id == canon_buy) else [-v for v in vals]
            )
            raw_target = item.get("target")
            target_val = float(raw_target) if raw_target is not None else None
            direction_raw = str(item.get("direction") or "lower").lower()
            direction: Literal["higher", "lower"] = (
                "higher" if direction_raw == "higher" else "lower"
            )
            results[str(item["key"])] = summarize_spread_history(
                oriented, target=target_val, direction=direction
            )
        return results

    async def fetch_funding_history_batch(
        self,
        items: list[dict[str, Any]],
        *,
        lookback_days: int = 7,
    ) -> dict[str, dict[str, Any]]:
        """Fetches cached 7d (or lookback_days) settled funding stats normalized to 8h."""
        if not self.auth_manager.is_connected() or not items:
            return {}

        now = time.time()
        resolved: list[tuple[str, str]] = []
        to_fetch: dict[tuple[str, int], str] = {}

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                await self._client.ensure_initialized(client)
                await self._ensure_instrument_map(client)

                seen_out: set[str] = set()
                for item in items:
                    venue = normalize_venue(str(item.get("exchange") or ""))
                    symbol = str(item.get("symbol") or "")
                    if not venue or not symbol:
                        continue
                    out_key = f"{venue.strip().lower()}|{symbol.strip().lower()}"
                    if out_key in seen_out:
                        continue
                    seen_out.add(out_key)
                    cid = self._inst_id_by_key.get((venue, symbol))
                    if not cid:
                        continue
                    ck = (cid, lookback_days)
                    cached = self._funding_hist_cache.get(ck)
                    if cached is None or (now - cached[0]) >= _FUNDING_HIST_CACHE_TTL_SEC:
                        to_fetch[ck] = cid
                    resolved.append((out_key, cid))

                if to_fetch:
                    sem = asyncio.Semaphore(6)

                    async def _fetch_one(ck: tuple[str, int], cid: str) -> None:
                        async with sem:
                            try:
                                body = await self._client.call_tool(
                                    client,
                                    "get_funding_history",
                                    {
                                        "canonical_instrument_id": cid,
                                        "limit": 1,
                                        "lookback_days": lookback_days,
                                    },
                                )
                                summary = summarize_funding_history(body)
                                if summary is not None:
                                    self._funding_hist_cache[ck] = (time.time(), summary)
                            except (McpToolError, httpx.HTTPError):
                                pass

                    await asyncio.gather(
                        *[_fetch_one(ck, cid) for ck, cid in to_fetch.items()]
                    )
        except McpAuthRequiredError:
            return {}

        results: dict[str, dict[str, Any]] = {}
        for out_key, cid in resolved:
            cached = self._funding_hist_cache.get((cid, lookback_days))
            if cached is not None:
                results[out_key] = cached[1]
        return results

    def get_auth_status(self) -> dict[str, Any]:
        """Returns non-sensitive OAuth connection status."""
        return self.auth_manager.get_status()

    async def _paginate(
        self,
        client: httpx.AsyncClient,
        tool_name: str,
        list_key: str,
        limit: int = 100,
        extra_args: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        offset = 0
        for _ in range(_MAX_FILLS_PAGES):
            args: dict[str, Any] = {"limit": limit, "offset": offset}
            if extra_args:
                args.update(extra_args)
            body = await self._client.call_tool(client, tool_name, args)
            page = body.get(list_key) or []
            if isinstance(page, list):
                items.extend(page)
            next_offset = body.get("next_offset")
            if next_offset is None or not page:
                break
            offset = int(next_offset)
        return items

    async def _fetch_fills_cached(
        self,
        client: httpx.AsyncClient,
        account_id: str,
        account_version: int | None,
    ) -> list[dict[str, Any]]:
        cached = self._fills_cache.get(account_id)
        if (
            cached is not None
            and account_version is not None
            and cached.get("account_version") == account_version
        ):
            return list(cached.get("fills") or [])

        known_ids: set[str] = set(cached.get("fill_ids") or ()) if cached else set()
        new_fills: list[dict[str, Any]] = []
        offset = 0
        reached_known = False

        for _ in range(_MAX_FILLS_PAGES):
            body = await self._client.call_tool(
                client,
                "list_fills",
                {
                    "weekly_account_id": account_id,
                    "limit": _FILLS_PAGE_SIZE,
                    "offset": offset,
                },
            )
            page = body.get("fills") or []
            if not page:
                break
            for fill in page:
                fill_id = str(fill.get("fill_id") or "")
                if fill_id and fill_id in known_ids:
                    reached_known = True
                    break
                new_fills.append(fill)
            if reached_known:
                break
            next_offset = body.get("next_offset")
            if next_offset is None:
                break
            offset = int(next_offset)

        if reached_known and cached is not None:
            merged_fills = new_fills + list(cached.get("fills") or [])
        else:
            merged_fills = new_fills

        merged_ids = {
            str(f.get("fill_id") or "") for f in merged_fills if f.get("fill_id")
        }
        self._fills_cache[account_id] = {
            "account_version": account_version,
            "fills": merged_fills,
            "fill_ids": merged_ids,
        }
        return list(merged_fills)

    async def fetch_snapshot(
        self,
    ) -> tuple[list[TradingAccount], list[PerpMarketQuote], list[str]]:
        if not self.auth_manager.is_connected():
            return (
                [],
                [],
                [
                    "Arbvantage MCP nie je pripojené. Klikni na 'Pripojiť MCP' v hornej lište "
                    "a povoľ Read-only prístup."
                ],
            )

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                await self._client.ensure_initialized(client)
                markets_list, quotes_list, funding_list, accounts_list = (
                    await asyncio.gather(
                        self._paginate(client, "list_markets", "markets", limit=100),
                        self._paginate(client, "get_quotes", "quotes", limit=100),
                        self._paginate(client, "get_funding", "rates", limit=100),
                        self._paginate(client, "list_accounts", "accounts", limit=50),
                    )
                )
                self._update_instrument_map(markets_list)

                trading_accounts = [
                    acc for acc in accounts_list if acc.get("trading") is True
                ]
                selected_accounts = (
                    trading_accounts
                    if trading_accounts
                    else [
                        acc
                        for acc in accounts_list
                        if str(acc.get("state") or "").lower() == "enrolled"
                    ]
                )

                account_details_by_id: dict[str, dict[str, Any]] = {}
                account_fills_by_id: dict[str, list[dict[str, Any]]] = {}
                account_spread_status_by_id: dict[str, dict[str, Any]] = {}

                sem = asyncio.Semaphore(5)

                async def _fetch_spread_status_safe(aid: str) -> dict[str, Any] | None:
                    try:
                        body = await self._client.call_tool(
                            client,
                            "get_spread_status",
                            {"weekly_account_id": aid},
                        )
                        return body if isinstance(body, dict) else None
                    except (McpToolError, httpx.HTTPError):
                        return None

                async def _fetch_one_account(aid: str) -> None:
                    async with sem:
                        detail, status_body = await asyncio.gather(
                            self._client.call_tool(
                                client, "get_account", {"weekly_account_id": aid}
                            ),
                            _fetch_spread_status_safe(aid),
                        )
                        account_details_by_id[aid] = detail
                        if status_body is not None:
                            account_spread_status_by_id[aid] = status_body
                        if needs_account_fills({"account": detail}):
                            raw_ver = detail.get("account_version")
                            acc_ver = int(raw_ver) if raw_ver is not None else None
                            account_fills_by_id[aid] = await self._fetch_fills_cached(
                                client, aid, acc_ver
                            )

                acc_ids = [
                    str(acc.get("weekly_account_id") or "")
                    for acc in selected_accounts
                    if acc.get("weekly_account_id")
                ]
                if acc_ids:
                    await asyncio.gather(*[_fetch_one_account(aid) for aid in acc_ids])
        except McpAuthRequiredError:
            return (
                [],
                [],
                [
                    "Arbvantage MCP prístup vypršal alebo bol zrušený. "
                    "Klikni na 'Pripojiť MCP' v hornej lište."
                ],
            )

        return translate_mcp_to_parser_payloads(
            accounts_list=accounts_list,
            account_details_by_id=account_details_by_id,
            markets_list=markets_list,
            quotes_list=quotes_list,
            funding_list=funding_list,
            account_fills_by_id=account_fills_by_id,
            account_spread_status_by_id=account_spread_status_by_id,
        )
