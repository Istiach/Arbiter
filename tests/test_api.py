"""API integration tests for ArbAI FastAPI server."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from arbai.config import ConfigStore
from arbai.history import HistoryLogger
from arbai.models import PerpMarketQuote, PositionLeg, TradingAccount
from arbai.server import create_app
from arbai.sources.base import ArbvantageDataSource
from arbai.watchdog import WatchdogService


class StubDataSource(ArbvantageDataSource):
    """Deterministic stub replacing live Playwright calls during API tests."""

    source_name = "live"

    async def fetch_snapshot(
        self,
    ) -> tuple[list[TradingAccount], list[PerpMarketQuote], list[str]]:
        account_303 = TradingAccount(
            account_id="303",
            name="Arbvantage #303 (Run 2)",
            equity=10011.84,
            balance=10011.84,
            open_pnl=11.84,
            long_leg=PositionLeg(
                exchange="Kraken",
                symbol="BTC/USD:USD",
                quote_currency="USD",
                contract_family="linear",
                side="long",
                quantity=1.0,
                entry_price=60000.0,
                current_price=60002.0,
                funding_rate=-0.000010,
                funding_interval_hours=8.0,
            ),
            short_leg=PositionLeg(
                exchange="Bybit",
                symbol="BTC/USDT:USDT",
                quote_currency="USDT",
                contract_family="linear",
                side="short",
                quantity=1.0,
                entry_price=60010.0,
                current_price=60008.0,
                funding_rate=0.000050,
                funding_interval_hours=8.0,
            ),
        )
        account_304 = TradingAccount(
            account_id="304",
            name="Arbvantage #304 (Spot)",
            equity=10050.00,
            balance=10050.00,
            open_pnl=50.00,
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
            short_leg=PositionLeg(
                exchange="Bybit",
                symbol="BTC/USDT:USDT",
                quote_currency="USDT",
                contract_family="linear",
                side="short",
                quantity=1.0,
                entry_price=60010.0,
                current_price=60008.0,
                funding_rate=-0.000100,  # Negative short funding
                funding_interval_hours=8.0,
            ),
        )
        account_308 = TradingAccount(
            account_id="308",
            name="Arbvantage #308 (Empty)",
            equity=10000.00,
            balance=10000.00,
            open_pnl=0.0,
            long_leg=None,
            short_leg=None,
        )
        markets = [
            PerpMarketQuote(
                exchange="OKX",
                symbol="BTC/USDT:USDT",
                base_asset="BTC",
                quote_currency="USDT",
                contract_family="linear",
                price=60048.0,
                funding_rate=0.000150,
                funding_interval_hours=8.0,
            ),
            PerpMarketQuote(
                exchange="Binance",
                symbol="BTC/USDT:USDT",
                base_asset="BTC",
                quote_currency="USDT",
                contract_family="linear",
                price=59966.0,
                funding_rate=-0.000040,
                funding_interval_hours=8.0,
            ),
            PerpMarketQuote(
                exchange="Bitget",
                symbol="BTC/USDT:USDT",
                base_asset="BTC",
                quote_currency="USDT",
                contract_family="linear",
                price=60035.0,
                funding_rate=0.000110,
                funding_interval_hours=8.0,
            ),
            PerpMarketQuote(
                exchange="Binance",
                symbol="BTC/USDT",
                base_asset="BTC",
                quote_currency="USDT",
                contract_family="spot",
                price=59990.0,
                funding_rate=0.0,
                funding_interval_hours=8.0,
            ),
            PerpMarketQuote(
                exchange="Binance",
                symbol="ETH/USDT:USDT",
                base_asset="ETH",
                quote_currency="USDT",
                contract_family="linear",
                price=2000.0,
                funding_rate=-0.000030,
                funding_interval_hours=8.0,
            ),
            PerpMarketQuote(
                exchange="OKX",
                symbol="ETH/USDT:USDT",
                base_asset="ETH",
                quote_currency="USDT",
                contract_family="linear",
                price=2002.0,
                funding_rate=0.000140,
                funding_interval_hours=8.0,
            ),
            PerpMarketQuote(
                exchange="Binance",
                symbol="ETH/USDT",
                base_asset="ETH",
                quote_currency="USDT",
                contract_family="spot",
                price=1999.0,
                funding_rate=0.0,
                funding_interval_hours=8.0,
            ),
        ]
        return [account_303, account_304, account_308], markets, []


def test_api_endpoints_end_to_end(tmp_path: Path) -> None:
    store = ConfigStore(tmp_path / "config.json")
    service = WatchdogService(
        config_store=store,
        data_source=StubDataSource(),
        history_logger=HistoryLogger(tmp_path / "history"),
        defer_initial_refresh=False,
    )
    app = create_app(service=service)

    with TestClient(app) as client:
        res_html = client.get("/")
        assert res_html.status_code == 200
        assert "Arbiter" in res_html.text
        assert "activeAccountLabel" not in res_html.text
        assert "accountsSidebar" in res_html.text
        assert "strategySelect" in res_html.text
        assert "spot-perp-rolling" in res_html.text
        assert "entryControlsBar" in res_html.text
        assert "coinPills" in res_html.text
        assert "entryNotionalInput" in res_html.text
        assert "btnEntryUnitCoin" in res_html.text
        assert "positionActionBar" in res_html.text
        assert "btnFilterRoll" in res_html.text
        assert "btnFilterScaleIn" in res_html.text
        assert "btnFilterReduce" in res_html.text
        assert "scaleInSizeInput" in res_html.text
        assert "reduceSizeInput" in res_html.text
        assert "btnRankProfit" in res_html.text
        assert "btnRankFunding" in res_html.text
        assert "cfgMaxSideLimit" in res_html.text
        assert "cfgMaxBreakeven" not in res_html.text
        assert "cfgEntryNotional" not in res_html.text
        assert "accountSelect" not in res_html.text
        assert "btnDemo" not in res_html.text
        assert "btnLive" not in res_html.text
        assert "btnTestSound" not in res_html.text

        res_status = client.get("/api/status")
        assert res_status.status_code == 200
        status_data = res_status.json()
        assert status_data["source_mode"] == "live"
        assert status_data["refresh_interval_sec"] == 300
        assert [s["id"] for s in status_data["available_strategies"]] == [
            "perp-perp-rolling",
            "spot-perp-rolling",
        ]
        assert len(status_data["accounts"]) == 3
        assert status_data["available_coins"] == ["BTC", "ETH"]
        assert status_data["accounts"][0]["account_id"] == "303"
        assert status_data["accounts"][0]["top_signal"] == "GO"
        assert status_data["accounts"][1]["account_id"] == "304"
        assert status_data["accounts"][2]["account_id"] == "308"
        assert status_data["accounts"][2]["report_mode"] == "entry"
        assert status_data["accounts"][2]["top_signal"] == "GO"

        res_report = client.get("/api/accounts/303/report")
        assert res_report.status_code == 200
        report = res_report.json()
        assert report["account"]["account_id"] == "303"
        assert report["capacity"]["max_side_notional_usd"] > 0
        assert report["scale_in"]["action_type"] == "scale_in"
        assert report["reduce"]["action_type"] == "reduce"
        assert len(report["top_opportunities"]) == 3
        assert report["top_opportunities"][0]["signal"] == "GO"
        assert len(report["market_rows"]) == 4
        assert {"spot", "linear"}.issubset({r["contract_family"] for r in report["market_rows"]})
        assert "btnScanSpot" in res_html.text
        assert "btnScanLinear" in res_html.text
        assert "btnScanInverse" in res_html.text

        # Switch account 304 to spot-perp-rolling via PUT /api/config/304
        res_304 = client.get("/api/accounts/304/report")
        assert res_304.status_code == 200
        cfg_304 = dict(res_304.json()["config"])
        cfg_304["strategy"] = "spot-perp-rolling"
        res_switch = client.put("/api/config/304", json=cfg_304)
        assert res_switch.status_code == 200
        switched = res_switch.json()
        assert switched["config"]["strategy"] == "spot-perp-rolling"
        assert switched["current_long_funding_8h_usd"] == 0.0
        assert all(o["leg_to_roll"] == "short" for o in switched["top_opportunities"])

        status_after = client.get("/api/status").json()
        acc_304 = next(a for a in status_after["accounts"] if a["account_id"] == "304")
        assert acc_304["strategy"] == "spot-perp-rolling"
        assert acc_304["top_signal"] == "GO"

        # Entry Mode for empty account 308 across both strategies and coin selection
        res_308 = client.get("/api/accounts/308/report")
        assert res_308.status_code == 200
        rep_308 = res_308.json()
        assert rep_308["report_mode"] == "entry"
        assert rep_308["available_coins"] == ["BTC", "ETH"]
        assert rep_308["selected_coin"] == "BTC"
        assert len(rep_308["entry_opportunities"]) == 3

        cfg_308 = dict(rep_308["config"])
        cfg_308["strategy"] = "spot-perp-rolling"
        cfg_308["entry_coin"] = "ETH"
        res_308_eth = client.put("/api/config/308", json=cfg_308)
        assert res_308_eth.status_code == 200
        rep_308_eth = res_308_eth.json()
        assert rep_308_eth["report_mode"] == "entry"
        assert rep_308_eth["selected_coin"] == "ETH"
        assert all(o["base_asset"] == "ETH" for o in rep_308_eth["entry_opportunities"])
        assert all(o["long_is_spot"] is True for o in rep_308_eth["entry_opportunities"])
        assert rep_308_eth["entry_opportunities"][0]["signal"] == "GO"

        status_308 = client.get("/api/status").json()
        acc_308 = next(a for a in status_308["accounts"] if a["account_id"] == "308")
        assert acc_308["report_mode"] == "entry"
        assert acc_308["entry_coin"] == "ETH"
        assert acc_308["top_signal"] == "GO"

        res_missing = client.get("/api/accounts/does-not-exist/report")
        assert res_missing.status_code == 404

        new_cfg = dict(report["config"])
        new_cfg["rank_by"] = "funding"
        new_cfg["min_net_roll_profit_usd"] = 100.0
        new_cfg["max_side_notional_usd"] = 120000.0
        res_cfg = client.put("/api/config/303", json=new_cfg)
        assert res_cfg.status_code == 200
        updated = res_cfg.json()
        assert updated["config"]["rank_by"] == "funding"
        assert updated["config"]["min_net_roll_profit_usd"] == 100.0
        assert updated["config"]["max_side_notional_usd"] == 120000.0
        assert updated["capacity"]["max_side_notional_usd"] == 120000.0
        assert updated["top_opportunities"][0]["signal"] == "WAIT"

        res_refresh = client.post("/api/refresh")
        assert res_refresh.status_code == 200
        assert res_refresh.json()["last_updated"] is not None

        res_history = client.get("/api/history?hours=24")
        assert res_history.status_code == 200
        hist = res_history.json()
        assert hist["total_checks"] >= 2
        assert hist["ok_checks"] >= 2
        assert hist["failed_checks"] == 0
        assert len(hist["go_events"]) >= 1
        assert "303" in hist["per_account"]


def test_api_mcp_status_and_data_source_setting(tmp_path: Path) -> None:
    from arbai.sources.mcp_auth import McpOAuthManager
    from arbai.sources.mcp_source import McpDataSource

    cfg_store = ConfigStore(tmp_path / "config.json")
    hist_logger = HistoryLogger(tmp_path / "history")
    mcp_source = McpDataSource(
        auth_manager=McpOAuthManager(auth_path=tmp_path / "mcp_auth.json")
    )
    service = WatchdogService(
        config_store=cfg_store,
        data_source=StubDataSource(),
        history_logger=hist_logger,
        mcp_source=mcp_source,
        defer_initial_refresh=False,
    )
    app = create_app(service)

    with TestClient(app) as client:
        status_mcp = client.get("/api/mcp/status")
        assert status_mcp.status_code == 200
        mcp_json = status_mcp.json()
        assert mcp_json["connected"] is False
        assert mcp_json["mcp_url"] == "https://api.arbvantage.com/mcp"

        res_default = client.get("/api/status").json()
        assert res_default["data_source"] == "mcp"
        assert res_default["mcp_auth"]["connected"] is False

        res_pw = client.put("/api/settings", json={"data_source": "playwright"})
        assert res_pw.status_code == 200
        assert res_pw.json()["data_source"] == "playwright"
        assert cfg_store.config.data_source == "playwright"

        res_update = client.put("/api/settings", json={"data_source": "mcp"})
        assert res_update.status_code == 200
        assert res_update.json()["data_source"] == "mcp"
        assert cfg_store.config.data_source == "mcp"

        res_hist = client.post(
            "/api/spread-history",
            json={
                "timeframe": "15m",
                "limit": 96,
                "items": [
                    {
                        "key": "k1",
                        "sell_exchange": "Bybit",
                        "sell_symbol": "BTC/USDT:USDT",
                        "buy_exchange": "KuCoin",
                        "buy_symbol": "BTC/USDT:USDT",
                        "target": 10.0,
                        "direction": "higher",
                    }
                ],
            },
        )
        assert res_hist.status_code == 200
        hist_json = res_hist.json()
        assert hist_json["available"] is False
        assert hist_json["results"] == {}
