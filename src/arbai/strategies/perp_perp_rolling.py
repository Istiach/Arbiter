"""Deterministic Perp-Perp Rolling strategy evaluator (GitBook Lesson 06)."""

from __future__ import annotations

from arbai.models import (
    AccountStrategyConfig,
    EntryOpportunity,
    PerpMarketQuote,
    PositionLeg,
)
from arbai.strategies.base import (
    entry_sort_key,
    evaluate_entry_pair,
    extract_base_asset,
    normalize_rate_to_8h,
)
from arbai.strategies.rolling_base import (
    BaseRollingStrategy,
    _SIGNAL_PRIORITY,
    _same_contract,
    same_contract,
)

__all__ = [
    "PerpPerpRollingStrategy",
    "extract_base_asset",
    "normalize_rate_to_8h",
    "_SIGNAL_PRIORITY",
    "_same_contract",
    "same_contract",
]


class PerpPerpRollingStrategy(BaseRollingStrategy):
    """Evaluates roll candidates for a paired perp-perp hedge."""

    name = "perp-perp-rolling"
    allow_long_roll = True
    spot_label = False
    partial_hedge_warning = (
        "Účet nemá otvorené obe nohy (long aj short) pre Perp-Perp Rolling."
    )
    warn_negative_short_funding = False
    treat_non_inverse_long_as_zero_funding = False

    def _candidate_markets_for_pair(
        self,
        long_leg: PositionLeg,
        short_leg: PositionLeg,
        markets: list[PerpMarketQuote],
        target_asset: str,
    ) -> list[PerpMarketQuote]:
        is_inverse = (
            long_leg.contract_family == "inverse"
            and short_leg.contract_family == "inverse"
        )
        if is_inverse:
            return [
                q
                for q in markets
                if q.base_asset.strip().upper() == target_asset
                and q.contract_family == "inverse"
            ]
        if long_leg.contract_family == "spot":
            return [
                q
                for q in markets
                if q.base_asset.strip().upper() == target_asset
                and q.contract_family == "linear"
            ]
        same_family = long_leg.contract_family == short_leg.contract_family
        return [
            q
            for q in markets
            if q.base_asset.strip().upper() == target_asset
            and (not same_family or q.contract_family == long_leg.contract_family)
        ]

    def evaluate_entries(
        self,
        coin: str,
        markets: list[PerpMarketQuote],
        config: AccountStrategyConfig,
        *,
        remaining_capacity_usd: float | None = None,
    ) -> tuple[list[EntryOpportunity], list[str]]:
        target = coin.strip().upper()
        linear_perps = [
            q
            for q in markets
            if q.base_asset.strip().upper() == target and q.contract_family == "linear"
        ]
        inverse_perps = [
            q
            for q in markets
            if q.base_asset.strip().upper() == target and q.contract_family == "inverse"
        ]
        if len(linear_perps) < 2 and len(inverse_perps) < 2:
            return (
                [],
                [
                    f"Nedostatok perp trhov pre {target} na otvorenie Perp-Perp pozície."
                ],
            )

        candidates: list[EntryOpportunity] = []
        for group in (linear_perps, inverse_perps):
            if len(group) < 2:
                continue
            for long_q in group:
                long_quote_ccy = long_q.quote_currency.strip().upper()
                for short_q in group:
                    if (long_q.exchange, long_q.symbol) == (
                        short_q.exchange,
                        short_q.symbol,
                    ):
                        continue
                    if short_q.quote_currency.strip().upper() != long_quote_ccy:
                        continue
                    candidates.append(
                        evaluate_entry_pair(
                            strategy_name=self.name,
                            coin=target,
                            long_q=long_q,
                            short_q=short_q,
                            config=config,
                            long_is_spot=False,
                            remaining_capacity_usd=remaining_capacity_usd,
                        )
                    )

        sorted_candidates = sorted(
            candidates, key=lambda o: entry_sort_key(o, config.rank_by)
        )
        return sorted_candidates, []
