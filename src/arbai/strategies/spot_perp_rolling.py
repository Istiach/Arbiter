"""Deterministic Spot-Perp Rolling strategy evaluator (GitBook Lesson 05)."""

from __future__ import annotations

from arbai.models import (
    AccountStrategyConfig,
    EntryOpportunity,
    PerpMarketQuote,
    PositionLeg,
)
from arbai.strategies.base import entry_sort_key, evaluate_entry_pair
from arbai.strategies.rolling_base import BaseRollingStrategy


class SpotPerpRollingStrategy(BaseRollingStrategy):
    """Evaluates short-leg roll candidates for a fixed-spot + short-perp hedge."""

    name = "spot-perp-rolling"
    allow_long_roll = False
    spot_label = True
    partial_hedge_warning = (
        "Účet nemá otvorené obe nohy (spot long aj perp short) pre Spot-Perp Rolling."
    )
    warn_negative_short_funding = True
    treat_non_inverse_long_as_zero_funding = True

    def _pair_warnings(
        self, long_leg: PositionLeg, short_leg: PositionLeg
    ) -> list[str]:
        warnings: list[str] = []
        is_inverse = (
            long_leg.contract_family == "inverse"
            and short_leg.contract_family == "inverse"
        )
        if not is_inverse and long_leg.contract_family != "spot":
            warnings.append(
                f"Upozornenie: LONG noha ({long_leg.exchange} {long_leg.symbol}) nie je spot "
                f"(typ: {long_leg.contract_family}). Spot-Perp Rolling počíta s 0% fundingom "
                f"na long nohe a rolluje iba SHORT perp."
            )
        if short_leg.contract_family == "spot":
            warnings.append(
                f"Upozornenie: SHORT noha ({short_leg.exchange} {short_leg.symbol}) je spot, "
                f"nie perpetual kontrakt."
            )
        return warnings

    def _candidate_markets_for_pair(
        self,
        long_leg: PositionLeg,
        short_leg: PositionLeg,
        markets: list[PerpMarketQuote],
        target_asset: str,
    ) -> list[PerpMarketQuote]:
        return [
            q
            for q in markets
            if q.base_asset.strip().upper() == target_asset
            and (
                short_leg.contract_family not in ("linear", "inverse")
                or q.contract_family == short_leg.contract_family
            )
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
        coin_perps = [
            q
            for q in markets
            if q.base_asset.strip().upper() == target and q.contract_family == "linear"
        ]
        if not coin_perps:
            return (
                [],
                [f"Žiadne perp trhy pre {target} na otvorenie Spot-Perp pozície."],
            )

        entry_warnings: list[str] = []
        coin_spots = [
            q
            for q in markets
            if q.base_asset.strip().upper() == target and q.contract_family == "spot"
        ]
        if coin_spots:
            spot_sources = coin_spots
        else:
            seen_quotes: set[str] = set()
            spot_sources = []
            for perp_q in coin_perps:
                q_ccy = perp_q.quote_currency.strip().upper()
                if q_ccy in seen_quotes:
                    continue
                seen_quotes.add(q_ccy)
                ref_q = min(
                    (q for q in coin_perps if q.quote_currency.strip().upper() == q_ccy),
                    key=lambda q: q.bid if q.bid is not None else q.price,
                )
                spot_sources.append(
                    PerpMarketQuote(
                        exchange="Spot (ref.)",
                        symbol=f"{target}/{q_ccy}",
                        base_asset=target,
                        quote_currency=ref_q.quote_currency,
                        contract_family="spot",
                        price=ref_q.bid if ref_q.bid is not None else ref_q.price,
                        bid=ref_q.bid,
                        ask=ref_q.ask,
                        price_source=ref_q.price_source,
                        funding_rate=0.0,
                        funding_interval_hours=8.0,
                        next_funding_countdown_sec=0,
                    )
                )
            entry_warnings.append(
                "Živé spotové kotácie nie sú k dispozícii — basis je odhadnutý z referenčnej ceny."
            )

        candidates = [
            evaluate_entry_pair(
                strategy_name=self.name,
                coin=target,
                long_q=spot_q,
                short_q=short_q,
                config=config,
                long_is_spot=True,
                remaining_capacity_usd=remaining_capacity_usd,
            )
            for spot_q in spot_sources
            for short_q in coin_perps
            if spot_q.quote_currency.strip().upper()
            == short_q.quote_currency.strip().upper()
        ]

        sorted_candidates = sorted(
            candidates, key=lambda o: entry_sort_key(o, config.rank_by)
        )
        return sorted_candidates, entry_warnings
