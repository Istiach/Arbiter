"""FastAPI application and HTTP endpoints for ArbAI Watchdog."""

from __future__ import annotations

import asyncio
import html
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from arbai.history import summarize_history
from arbai.models import AccountStrategyConfig, WatchdogReport
from arbai.watchdog import WatchdogService

STATIC_DIR = Path(__file__).parent / "static"


class GlobalSettingsUpdate(BaseModel):
    """Payload for updating global watchdog settings."""

    data_source: Literal["playwright", "mcp"] | None = None
    refresh_interval_sec: int | None = None
    audio_alerts_enabled: bool | None = None


class SpreadHistoryItem(BaseModel):
    """Single card spread pair for historical hit-rate evaluation."""

    key: str
    sell_exchange: str
    sell_symbol: str
    buy_exchange: str
    buy_symbol: str
    target: float | None = None
    direction: Literal["higher", "lower"] = "lower"


class SpreadHistoryBatchRequest(BaseModel):
    """Batch request payload for 24h spread history context on cards."""

    timeframe: Literal["1m", "5m", "15m", "1h", "4h", "1d"] = "15m"
    limit: int = 96
    items: list[SpreadHistoryItem] = Field(default_factory=list)


class FundingHistoryItem(BaseModel):
    """Single perpetual instrument for 7d funding history lookup."""

    exchange: str
    symbol: str


class FundingHistoryBatchRequest(BaseModel):
    """Batch request payload for settled funding averages."""

    lookback_days: int = 7
    items: list[FundingHistoryItem] = Field(default_factory=list)


def _render_oauth_result_page(
    *,
    title: str,
    message: str,
    ok: bool,
) -> HTMLResponse:
    accent = "#22c55e" if ok else "#ef4444"
    meta_refresh = '<meta http-equiv="refresh" content="2;url=/" />' if ok else ""
    body = f"""<!DOCTYPE html>
<html lang="sk">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  {meta_refresh}
  <title>{html.escape(title)} · Arbiter</title>
  <style>
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      background: #0b0f17;
      color: #e6edf7;
      font-family: Inter, "Segoe UI", system-ui, sans-serif;
    }}
    .card {{
      width: min(460px, 92vw);
      background: #131a26;
      border: 1px solid #253145;
      border-radius: 14px;
      padding: 24px;
      text-align: center;
    }}
    h1 {{
      margin: 0 0 10px;
      font-size: 20px;
      color: {accent};
    }}
    p {{
      margin: 0 0 20px;
      color: #b7c4d8;
      line-height: 1.5;
    }}
    a {{
      display: inline-block;
      background: #1f2b3f;
      color: #e6edf7;
      border: 1px solid #33435d;
      border-radius: 8px;
      padding: 10px 18px;
      text-decoration: none;
      font-weight: 600;
    }}
    a:hover {{ background: #27364f; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{html.escape(title)}</h1>
    <p>{html.escape(message)}</p>
    <a href="/">Späť do Arbitera</a>
  </div>
</body>
</html>"""
    return HTMLResponse(content=body, status_code=200 if ok else 400)


def create_app(service: WatchdogService | None = None) -> FastAPI:
    """Creates and configures the FastAPI application."""
    watchdog = service or WatchdogService()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await watchdog.start()
        try:
            yield
        finally:
            await watchdog.stop()

    app = FastAPI(title="Arbiter · Strážny pes", version="0.1.0", lifespan=lifespan)
    app.state.watchdog = watchdog
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.middleware("http")
    async def disable_static_cache(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/status")
    async def api_status() -> dict:
        return watchdog.get_status()

    @app.get("/api/history")
    async def api_history(hours: int = 24) -> dict:
        clamped = max(1, min(720, hours))
        return summarize_history(watchdog.history_logger.history_dir, hours=clamped)

    @app.get("/api/accounts/{account_id}/report", response_model=WatchdogReport)
    async def api_account_report(account_id: str) -> WatchdogReport:
        try:
            return watchdog.get_report(account_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/refresh")
    async def api_refresh() -> dict:
        await watchdog.refresh_now()
        return watchdog.get_status()

    @app.put("/api/config/{account_id}", response_model=WatchdogReport)
    async def api_update_account_config(
        account_id: str, payload: AccountStrategyConfig
    ) -> WatchdogReport:
        try:
            return await watchdog.update_account_config(account_id, payload)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/settings")
    async def api_update_settings(payload: GlobalSettingsUpdate) -> dict:
        return await watchdog.update_global_settings(
            data_source=payload.data_source,
            refresh_interval_sec=payload.refresh_interval_sec,
            audio_alerts_enabled=payload.audio_alerts_enabled,
        )

    @app.get("/api/mcp/status")
    async def api_mcp_status() -> dict:
        return watchdog.mcp_source.get_auth_status()

    @app.post("/api/mcp/auth/start")
    async def api_mcp_auth_start(request: Request) -> dict:
        redirect_uri = str(request.base_url).rstrip("/") + "/api/mcp/callback"
        try:
            auth_url = await watchdog.mcp_source.auth_manager.start_auth_flow(
                redirect_uri
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Nepodarilo sa spustiť Arbvantage MCP OAuth prihlásenie: {exc}",
            ) from exc
        return {"auth_url": auth_url}

    @app.get("/api/mcp/callback", response_class=HTMLResponse)
    async def api_mcp_callback(
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> HTMLResponse:
        if error:
            detail = error_description or error
            return _render_oauth_result_page(
                title="MCP pripojenie zrušené",
                message=f"Arbvantage vrátil chybu: {detail}",
                ok=False,
            )
        if not code or not state:
            return _render_oauth_result_page(
                title="Chýbajúce OAuth parametre",
                message="Odpoveď z Arbvantage neobsahuje code alebo state parameter.",
                ok=False,
            )
        try:
            await watchdog.mcp_source.auth_manager.complete_auth_flow(code, state)
        except Exception as exc:
            return _render_oauth_result_page(
                title="MCP pripojenie zlyhalo",
                message=str(exc),
                ok=False,
            )
        if watchdog.config_store.config.data_source == "mcp":
            asyncio.create_task(watchdog.refresh_now())
        return _render_oauth_result_page(
            title="Arbvantage MCP pripojené",
            message="Autorizácia prebehla úspešne. Môžeš sa vrátiť do Arbitera (alebo ťa automaticky presmerujeme).",
            ok=True,
        )

    @app.post("/api/mcp/auth/disconnect")
    async def api_mcp_disconnect() -> dict:
        watchdog.mcp_source.auth_manager.disconnect()
        return watchdog.mcp_source.get_auth_status()

    @app.post("/api/spread-history")
    async def api_spread_history(payload: SpreadHistoryBatchRequest) -> dict:
        clamped_limit = max(1, min(200, payload.limit))
        capped_items = payload.items[:30]
        results = await watchdog.mcp_source.fetch_spread_history_batch(
            [item.model_dump() for item in capped_items],
            timeframe=payload.timeframe,
            limit=clamped_limit,
        )
        return {
            "available": watchdog.mcp_source.auth_manager.is_connected(),
            "results": results,
        }

    @app.post("/api/funding-history")
    async def api_funding_history(payload: FundingHistoryBatchRequest) -> dict:
        clamped_days = max(1, min(90, payload.lookback_days))
        capped_items = payload.items[:60]
        results = await watchdog.mcp_source.fetch_funding_history_batch(
            [item.model_dump() for item in capped_items],
            lookback_days=clamped_days,
        )
        return {
            "available": watchdog.mcp_source.auth_manager.is_connected(),
            "results": results,
        }

    return app


app = create_app()


if __name__ == "__main__":
    uvicorn.run("arbai.server:app", host="127.0.0.1", port=8765, reload=False)
