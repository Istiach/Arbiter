"""Abstract data source interface for reading Arbvantage accounts and market quotes."""

from __future__ import annotations

from abc import ABC, abstractmethod

from arbai.models import PerpMarketQuote, TradingAccount


class ArbvantageDataSource(ABC):
    """Read-only interface for fetching account positions and market quotes."""

    source_name: str

    @abstractmethod
    async def fetch_snapshot(
        self,
    ) -> tuple[list[TradingAccount], list[PerpMarketQuote], list[str]]:
        """Returns (accounts, market_quotes, warnings)."""
