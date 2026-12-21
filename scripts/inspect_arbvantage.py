"""Interactive inspector to capture logged-in Arbvantage DOM and JSON API shapes.

Usage:
    python scripts/inspect_arbvantage.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright

PROFILE_DIR = Path("data/browser_profile")
DUMP_PATH = Path("data/inspect_dump.json")
TARGET_URL = "https://arbvantage.com/"

_SENSITIVE_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "token",
    "access_token",
    "refresh_token",
    "secret",
    "password",
    "api_key",
    "apikey",
}


def _redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("***REDACTED***" if str(k).lower() in _SENSITIVE_KEYS else _redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact(item) for item in obj[:50]]
    return obj


async def _launch_visible_context(playwright: Any) -> Any:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for channel in ("chrome", "msedge", None):
        try:
            kwargs: dict[str, Any] = {
                "user_data_dir": str(PROFILE_DIR),
                "headless": False,
                "viewport": {"width": 1440, "height": 900},
            }
            if channel is not None:
                kwargs["channel"] = channel
            ctx = await playwright.chromium.launch_persistent_context(**kwargs)
            print(f"[ArbAI] Otvorený prehliadač (channel={channel or 'chromium'})")
            return ctx
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"Nepodarilo sa spustiť prehliadač: {last_err}")


async def main() -> None:
    captured_responses: list[dict[str, Any]] = []
    captured_ws: list[dict[str, Any]] = []

    async with async_playwright() as p:
        context = await _launch_visible_context(p)
        page = context.pages[0] if context.pages else await context.new_page()

        def on_ws(ws: Any) -> None:
            def on_frame(frame: Any) -> None:
                if len(captured_ws) < 30:
                    captured_ws.append({"url": ws.url, "frame": str(frame)[:1000]})

            captured_ws.append({"url": ws.url, "event": "open"})
            ws.on("framereceived", on_frame)

        async def on_response(response: Any) -> None:
            try:
                ct = response.headers.get("content-type", "")
                if "application/json" not in ct:
                    return
                url = response.url
                if any(
                    skip in url
                    for skip in ("google-analytics", "sentry", "posthog", "segment")
                ):
                    return
                body = await response.json()
                captured_responses.append(
                    {
                        "url": url,
                        "status": response.status,
                        "body": _redact(body),
                    }
                )
            except Exception:
                pass

        page.on("websocket", on_ws)
        page.on("response", on_response)
        await page.goto(TARGET_URL, wait_until="domcontentloaded")

        print()
        print("===============================================================")
        print("1. V otvorenom okne sa manuálne prihlás do svojho Arbvantage účtu.")
        print("2. Otvor stránku s tvojím obchodným účtom / Scanner / Trade.")
        print("3. Potom sa vráť sem do terminálu a stlač ENTER...")
        print("===============================================================")
        await asyncio.to_thread(input)

        await page.wait_for_timeout(1500)

        dom_snapshot = await page.evaluate(
            """() => {
                const tables = Array.from(document.querySelectorAll('table')).map((t, idx) => ({
                    index: idx,
                    headers: Array.from(t.querySelectorAll('th')).map(th => th.innerText.trim()),
                    rows: Array.from(t.querySelectorAll('tbody tr')).slice(0, 25).map(tr =>
                        Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim())
                    ),
                }));
                const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4')).map(h => h.innerText.trim()).filter(Boolean);
                const buttons = Array.from(document.querySelectorAll('button,a')).map(el => ({
                    tag: el.tagName,
                    text: el.innerText.trim().slice(0, 80),
                    href: el.getAttribute('href') || null,
                })).filter(x => x.text);
                return {
                    url: location.href,
                    title: document.title,
                    headings: headings.slice(0, 40),
                    tables,
                    buttons: buttons.slice(0, 60),
                    text_preview: document.body ? document.body.innerText.slice(0, 5000) : '',
                };
            }"""
        )

        DUMP_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "captured_at_url": dom_snapshot.get("url"),
            "dom_snapshot": dom_snapshot,
            "json_responses": captured_responses[-40:],
            "websocket_frames": captured_ws,
        }
        DUMP_PATH.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"[ArbAI] Hotovo! Dáta uložené do: {DUMP_PATH.resolve()}")
        await context.close()


if __name__ == "__main__":
    asyncio.run(main())
