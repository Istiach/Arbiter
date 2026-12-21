"""Trading strategy evaluators and registry."""

from arbai.strategies.base import BaseStrategy
from arbai.strategies.perp_perp_rolling import PerpPerpRollingStrategy
from arbai.strategies.spot_perp_rolling import SpotPerpRollingStrategy

STRATEGY_LABELS: dict[str, str] = {
    "perp-perp-rolling": "Perp-Perp Rolling",
    "spot-perp-rolling": "Spot-Perp Rolling",
}

STRATEGIES: dict[str, BaseStrategy] = {
    "perp-perp-rolling": PerpPerpRollingStrategy(),
    "spot-perp-rolling": SpotPerpRollingStrategy(),
}


def get_strategy(name: str) -> BaseStrategy:
    """Returns the strategy evaluator for the given strategy ID."""
    if name not in STRATEGIES:
        raise KeyError(f"Unknown strategy: {name}")
    return STRATEGIES[name]


__all__ = [
    "BaseStrategy",
    "PerpPerpRollingStrategy",
    "SpotPerpRollingStrategy",
    "STRATEGY_LABELS",
    "STRATEGIES",
    "get_strategy",
]
