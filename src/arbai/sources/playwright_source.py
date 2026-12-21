"""Playwright persistent-profile reader for live Arbvantage accounts."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from arbai.models import PerpMarketQuote, TradingAccount
from arbai.sources.arbvantage_parser import (
    CANDLES_VENUE_SLUG,
    _STABLECOIN_ASSETS,
    needs_account_fills,
    normalize_venue,
    parse_arbvantage_payloads,
)
from arbai.sources.base import ArbvantageDataSource
from arbai.strategies.perp_perp_rolling import extract_base_asset

_CHALLENGE_ACC_RE = re.compile(r"/challenge/accounts/(\d+)")


def is_single_account_query(url: str) -> bool:
    """Returns True only when the query parameter limit is explicitly '1' (not '100')."""
    params = parse_qs(urlparse(url).query)
    return params.get("limit") == ["1"]


class PlaywrightDataSource(ArbvantageDataSource):
    """Reads live Arbvantage API responses and WebSocket BID/ASK via a persistent profile."""

    source_name = "live"

    def __init__(
        self,
        profile_dir: Path | str = Path("data/browser_profile"),
        target_url: str = "https://arbvantage.com/app/trade",
        scanner_url: str = "https://arbvantage.com/app/scanner",
    ) -> None:
        self.profile_dir = Path(profile_dir)
        self.target_url = target_url
        self.scanner_url = scanner_url

    async def fetch_snapshot(
        self,
    ) -> tuple[list[TradingAccount], list[PerpMarketQuote], list[str]]:
        if not self.profile_dir.exists():
            return (
                [],
                [],
                [
                    "LIVE režim ešte nemá uložené prihlásenie (`data/browser_profile` neexistuje). "
                    "Spusti `inspect.bat`, prihlás sa do Arbvantage a stlač Enter."
                ],
            )

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return (
                [],
                [],
                [
                    "Chýba knižnica `playwright`. Nainštaluj závislosti cez `pip install -r requirements.txt`."
                ],
            )

        playwright = await async_playwright().start()
        context = None
        try:
            context = await self._launch_context(playwright)
            page = context.pages[0] if context.pages else await context.new_page()

            captured: dict[str, Any] = {
                "me_accounts": None,
                "me_accounts_fallback": None,
                "catalog": None,
                "funding_rates": None,
                "details": {},
                "fills": {},
                "ws_quotes": {},
                "auth_error": False,
                "api_headers": {},
            }

            def on_ws(ws: Any) -> None:
                if "/ws/market" not in ws.url:
                    return

                def on_frame(frame: Any) -> None:
                    if not isinstance(frame, str):
                        return
                    try:
                        data = json.loads(frame)
                    except Exception:
                        return
                    if data.get("type") != "market":
                        return
                    for u in data.get("updates") or []:
                        market_type = u.get("market_type")
                        if market_type not in ("swap", "spot") or u.get("stale"):
                            continue
                        try:
                            bid = float(u.get("bid") or 0.0)
                            ask = float(u.get("ask") or 0.0)
                        except (TypeError, ValueError):
                            continue
                        if bid <= 0 or ask <= 0:
                            continue
                        venue = normalize_venue(str(u.get("exchange") or ""))
                        symbol = str(u.get("symbol") or "")
                        if venue and symbol:
                            captured["ws_quotes"][(venue, symbol)] = {
                                "market_type": market_type,
                                "bid": bid,
                                "ask": ask,
                                "mark": u.get("mark"),
                                "last": u.get("last"),
                                "funding_rate": u.get("funding_rate"),
                                "next_funding_ts": u.get("next_funding_ts"),
                            }

                ws.on("framereceived", on_frame)

            def on_request(request: Any) -> None:
                if "api.arbvantage.com" not in request.url:
                    return
                auth = request.headers.get("authorization")
                if auth and "Authorization" not in captured["api_headers"]:
                    captured["api_headers"]["Authorization"] = auth

            async def on_response(response: Any) -> None:
                url = response.url
                if "api.arbvantage.com" not in url:
                    return
                if response.status in (401, 403):
                    captured["auth_error"] = True
                    return
                if response.status != 200:
                    return
                ct = response.headers.get("content-type", "")
                if "application/json" not in ct:
                    return
                try:
                    body = await response.json()
                except Exception:
                    return

                if "/me/accounts?" in url or url.endswith("/me/accounts"):
                    if is_single_account_query(url):
                        captured["me_accounts_fallback"] = body
                    else:
                        captured["me_accounts"] = body
                elif "/instrument-authority/catalog" in url:
                    captured["catalog"] = body
                elif "/live/funding-rates" in url:
                    captured["funding_rates"] = body
                elif "/me/fills" in url:
                    acc_id_list = parse_qs(urlparse(url).query).get("account_id") or []
                    if acc_id_list:
                        captured["fills"][str(acc_id_list[0])] = body.get("fills") or []
                else:
                    m = _CHALLENGE_ACC_RE.search(url)
                    if m:
                        captured["details"][m.group(1)] = body

            page.on("websocket", on_ws)
            page.on("request", on_request)
            page.on("response", on_response)

            await page.goto(
                self.target_url, wait_until="domcontentloaded", timeout=30000
            )

            for _ in range(36):
                has_accounts = captured["me_accounts"] is not None or (
                    captured["me_accounts_fallback"] is not None
                    and "Authorization" in captured["api_headers"]
                )
                if (
                    has_accounts
                    and captured["catalog"] is not None
                    and captured["funding_rates"] is not None
                    and len(captured["details"]) > 0
                ):
                    break
                if captured["auth_error"] or "/login" in page.url.lower():
                    break
                await asyncio.sleep(0.5)

            if captured["auth_error"] or "/login" in page.url.lower():
                return (
                    [],
                    [],
                    [
                        "Prihlásenie v Arbvantage vypršalo alebo bolo odmietnuté. "
                        "Spusti `inspect.bat`, znova sa prihlás a stlač Enter."
                    ],
                )

            if captured["me_accounts"] is None:
                full_me = await self._browser_fetch_json(
                    page,
                    "https://api.arbvantage.com/me/accounts?offset=0&limit=100&include_sparkline=false",
                    dict(captured["api_headers"]),
                )
                if full_me and full_me.get("accounts"):
                    captured["me_accounts"] = full_me
                elif captured["me_accounts_fallback"] is not None:
                    captured["me_accounts"] = captured["me_accounts_fallback"]

            if not (
                captured["me_accounts"]
                and captured["catalog"]
                and captured["funding_rates"]
            ):
                return (
                    [],
                    [],
                    [
                        "Nepodarilo sa zachytiť živé API dáta z Arbvantage (skontroluj pripojenie alebo spusti `inspect.bat`)."
                    ],
                )

            headers = dict(captured["api_headers"])
            for item in captured["me_accounts"].get("accounts") or []:
                acc = item.get("account") or {}
                acc_id = str(acc.get("account_id") or "")
                if (
                    acc_id
                    and str(acc.get("status") or "").upper() == "ACTIVE"
                    and acc_id not in captured["details"]
                ):
                    detail_body = await self._browser_fetch_json(
                        page,
                        f"https://api.arbvantage.com/challenge/accounts/{acc_id}?view=live",
                        headers,
                    )
                    if detail_body:
                        captured["details"][acc_id] = detail_body

            for acc_id, detail_wrap in list(captured["details"].items()):
                if needs_account_fills(detail_wrap) and acc_id not in captured["fills"]:
                    fills_body = await self._browser_fetch_json(
                        page,
                        f"https://api.arbvantage.com/me/fills?account_id={quote(acc_id)}&view=revisioned",
                        headers,
                    )
                    if fills_body is not None:
                        captured["fills"][acc_id] = fills_body.get("fills") or []

            active_bases = self._collect_active_bases(
                captured["catalog"],
                captured["details"],
                captured["funding_rates"],
            )
            expected_ws_keys = {
                (
                    normalize_venue(str(r.get("exchange") or "")),
                    str(r.get("symbol") or ""),
                )
                for r in (captured["funding_rates"].get("rates") or [])
                if not r.get("inverse")
                and str(r.get("base") or "").upper() in active_bases
            }

            if expected_ws_keys - set(captured["ws_quotes"].keys()):
                await page.goto(
                    self.scanner_url, wait_until="domcontentloaded", timeout=20000
                )
                for _ in range(16):
                    if not (expected_ws_keys - set(captured["ws_quotes"].keys())):
                        break
                    await asyncio.sleep(0.25)

            fallback_prices = await self._fetch_missing_mark_prices(
                page,
                captured["funding_rates"],
                captured["catalog"],
                active_bases,
                headers,
                ws_quotes=captured["ws_quotes"],
            )

            return parse_arbvantage_payloads(
                me_accounts_body=captured["me_accounts"],
                catalog_body=captured["catalog"],
                account_details_by_id=captured["details"],
                funding_rates_body=captured["funding_rates"],
                fallback_prices=fallback_prices,
                ws_quotes=captured["ws_quotes"],
                account_fills_by_id=captured["fills"],
            )
        except Exception as exc:
            return (
                [],
                [],
                [f"Chyba pri čítaní živého Arbvantage cez Playwright: {exc}"],
            )
        finally:
            if context is not None:
                await context.close()
            await playwright.stop()

    @staticmethod
    def _collect_active_bases(
        catalog_body: dict[str, Any],
        details: dict[str, dict[str, Any]],
        funding_rates_body: dict[str, Any] | None = None,
    ) -> set[str]:
        inst_map = {
            inst.get("canonical_instrument_id"): inst
            for inst in (catalog_body.get("instruments") or [])
        }
        bases: set[str] = set()
        has_empty_account = False
        for detail_wrap in details.values():
            detail = detail_wrap.get("account") or detail_wrap
            non_zero_positions = [
                pos
                for pos in (detail.get("positions") or [])
                if abs(float(pos.get("signed_quantity") or 0.0)) >= 1e-12
            ]
            wallet_bases = [
                str(c.get("coin") or "").upper()
                for c in ((detail.get("balances") or {}).get("coins") or [])
                if str(c.get("coin") or "").upper() not in _STABLECOIN_ASSETS
                and abs(float(c.get("wallet") or c.get("total") or 0.0)) > 1e-8
            ]
            bases.update(wallet_bases)
            if not non_zero_positions and not wallet_bases:
                has_empty_account = True
            for pos in non_zero_positions:
                inst = inst_map.get(pos.get("canonical_instrument_id"), {})
                base = inst.get("base_asset")
                if base:
                    bases.add(str(base).upper())
                elif pos.get("symbol"):
                    bases.add(extract_base_asset(str(pos["symbol"])))

        if has_empty_account and funding_rates_body:
            for rate in funding_rates_body.get("rates") or []:
                base = str(rate.get("base") or "").upper()
                if base:
                    bases.add(base)

        return bases or {"BTC"}

    async def _fetch_missing_mark_prices(
        self,
        page: Any,
        funding_rates_body: dict[str, Any],
        catalog_body: dict[str, Any],
        active_bases: set[str],
        headers: dict[str, str],
        *,
        ws_quotes: dict[tuple[str, str], dict[str, Any]],
    ) -> dict[tuple[str, str], float]:
        targets: list[tuple[str, str, str]] = []
        seen_targets: set[tuple[str, str]] = set()
        for rate in funding_rates_body.get("rates") or []:
            if rate.get("inverse"):
                continue
            base = str(rate.get("base") or "").upper()
            if base not in active_bases:
                continue
            venue_disp = normalize_venue(str(rate.get("exchange") or ""))
            symbol = str(rate.get("symbol") or "")
            if (venue_disp, symbol) in ws_quotes:
                continue
            raw_price = rate.get("mark_price")
            if raw_price is not None:
                try:
                    if float(raw_price) > 0:
                        continue
                except (TypeError, ValueError):
                    pass
            slug = CANDLES_VENUE_SLUG.get(venue_disp)
            if slug and symbol and (venue_disp, symbol) not in seen_targets:
                targets.append((venue_disp, symbol, slug))
                seen_targets.add((venue_disp, symbol))

        for inst in catalog_body.get("instruments") or []:
            if str(inst.get("family") or "").lower() != "spot":
                continue
            if not bool(inst.get("enabled", True)):
                continue
            base = str(inst.get("base_asset") or "").upper()
            if base not in active_bases:
                continue
            venue_disp = normalize_venue(str(inst.get("venue") or ""))
            symbol = str(inst.get("symbol") or "")
            if not venue_disp or not symbol or (venue_disp, symbol) in ws_quotes:
                continue
            slug = str(inst.get("venue") or "").strip().lower()
            if slug and (venue_disp, symbol) not in seen_targets:
                targets.append((venue_disp, symbol, slug))
                seen_targets.add((venue_disp, symbol))

        if not targets:
            return {}

        async def fetch_one(
            venue_disp: str, symbol: str, slug: str
        ) -> tuple[tuple[str, str], float | None]:
            url = (
                f"https://api.arbvantage.com/candles?venue={quote(slug)}"
                f"&symbol={quote(symbol, safe='')}&timeframe=1m&limit=1"
            )
            data = await self._browser_fetch_json(page, url, headers)
            candles = (data or {}).get("candles") or []
            if candles:
                try:
                    close_px = float(candles[-1]["close"])
                    if close_px > 0:
                        return (venue_disp, symbol), close_px
                except (KeyError, TypeError, ValueError):
                    pass
            return (venue_disp, symbol), None

        results = await asyncio.gather(
            *(fetch_one(v, s, slug) for v, s, slug in targets),
            return_exceptions=True,
        )
        prices: dict[tuple[str, str], float] = {}
        for item in results:
            if isinstance(item, tuple) and item[1] is not None:
                prices[item[0]] = item[1]
        return prices

    @staticmethod
    async def _browser_fetch_json(
        page: Any, url: str, headers: dict[str, str]
    ) -> dict[str, Any] | None:
        try:
            return await page.evaluate(
                """async ({ url, headers }) => {
                    const resp = await fetch(url, { credentials: "include", headers });
                    if (!resp.ok) return null;
                    return await resp.json();
                }""",
                {"url": url, "headers": headers},
            )
        except Exception:
            return None

    async def _launch_context(self, playwright: Any) -> Any:
        last_error: Exception | None = None
        for channel in ("chrome", "msedge", None):
            try:
                kwargs: dict[str, Any] = {
                    "user_data_dir": str(self.profile_dir),
                    "headless": True,
                }
                if channel is not None:
                    kwargs["channel"] = channel
                return await playwright.chromium.launch_persistent_context(**kwargs)
            except Exception as exc:
                last_error = exc
        raise RuntimeError(f"Nepodarilo sa spustiť prehliadač: {last_error}")
