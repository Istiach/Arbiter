"""Core domain models for ArbAI Watchdog."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PositionLeg(BaseModel):
    """Represents one active leg (long or short) of a paired position."""

    exchange: str
    symbol: str
    quote_currency: str
    contract_family: Literal["linear", "inverse", "spot"] = "linear"
    contract_multiplier: float = 1.0
    side: Literal["long", "short"]
    quantity: float
    usd_notional: float | None = None
    entry_price: float
    current_price: float
    bid: float | None = None
    ask: float | None = None
    price_source: Literal["live_book", "mark", "candle"] = "mark"
    funding_rate: float
    funding_interval_hours: float = 8.0
    next_funding_countdown_sec: int = 0
    is_stale: bool = False


class PerpMarketQuote(BaseModel):
    """Live perpetual contract quote from one exchange."""

    exchange: str
    symbol: str
    base_asset: str
    quote_currency: str
    contract_family: Literal["linear", "inverse", "spot"] = "linear"
    contract_multiplier: float = 1.0
    price: float
    bid: float | None = None
    ask: float | None = None
    price_source: Literal["live_book", "mark", "candle"] = "mark"
    funding_rate: float
    funding_interval_hours: float = 8.0
    next_funding_countdown_sec: int = 0
    is_stale: bool = False


class ActiveRollInfo(BaseModel):
    """Represents an actively running roll reported by Arbvantage MCP get_spread_status."""

    roll_id: str | None = None
    phase: str = "running"
    maker_exchange: str
    maker_symbol: str
    maker_side: Literal["buy", "sell"]
    hedge_exchange: str
    hedge_symbol: str
    hedge_side: Literal["buy", "sell"]
    delta: str | None = None


class TradingAccount(BaseModel):
    """Represents an Arbvantage sub-account and its active hedge legs."""

    account_id: str
    name: str
    equity: float
    balance: float
    open_pnl: float
    cycle_realized_pnl_usd: float = 0.0
    long_leg: PositionLeg | None = None
    short_leg: PositionLeg | None = None
    positions: list[PositionLeg] = Field(default_factory=list)
    active_roll: ActiveRollInfo | None = None


class AccountStrategyConfig(BaseModel):
    """Per-account strategy configuration and threshold settings."""

    account_id: str
    strategy: Literal["perp-perp-rolling", "spot-perp-rolling"] = "perp-perp-rolling"
    maker_fee_rate: float = 0.0
    taker_fee_rate: float = 0.0003
    slippage_bps: float = 1.0
    min_net_roll_profit_usd: float = 0.0
    rank_by: Literal["profit", "funding", "funding_7d"] = "profit"
    entry_coin: str = "BTC"
    entry_notional_usd: float = 10000.0
    entry_size_unit: Literal["usd", "coin"] = "usd"
    entry_size_coin: float = 1.0
    scale_size_unit: Literal["usd", "coin"] = "coin"
    scale_in_size: float = 0.5
    reduce_size: float = 0.5
    max_side_notional_usd: float = 200000.0
    selected_pair_id: str | None = None


class AppConfig(BaseModel):
    """Top-level persistent application configuration."""

    data_source: Literal["playwright", "mcp"] = "playwright"
    refresh_interval_sec: int = 300
    audio_alerts_enabled: bool = True
    accounts: dict[str, AccountStrategyConfig] = Field(default_factory=dict)


class RollOpportunity(BaseModel):
    """Evaluated candidate roll opportunity for one leg."""

    id: str
    leg_to_roll: Literal["short", "long"]
    signal: Literal["GO", "WAIT"]
    close_exchange: str
    close_symbol: str
    close_price: float
    open_exchange: str
    open_symbol: str
    open_price: float
    quantity: float
    close_contracts: float | None = None
    open_contracts: float | None = None
    gross_gap_usd: float
    gross_gap_per_unit: float
    maker_taker_fee_usd: float
    taker_taker_fee_usd: float
    slippage_usd: float
    net_profit_maker_taker_usd: float
    net_profit_taker_taker_usd: float
    old_combined_funding_8h_usd: float
    new_combined_funding_8h_usd: float
    funding_delta_8h_usd: float
    funding_delta_24h_usd: float
    old_leg_rate_8h: float
    new_leg_rate_8h: float
    new_interval_hours: float
    new_countdown_sec: int
    funding_improves: bool
    break_even_periods: float | None = None
    break_even_hours: float | None = None
    missing_usd_to_go: float = 0.0
    price_source: Literal["live_book", "mark", "candle"] = "mark"
    reason: str


class MarketScannerRow(BaseModel):
    """Row in the 8-exchange comparison table."""

    exchange: str
    symbol: str
    quote_currency: str
    contract_family: Literal["linear", "inverse", "spot"] = "linear"
    price: float
    bid: float | None = None
    ask: float | None = None
    price_source: Literal["live_book", "mark", "candle"] = "mark"
    funding_rate_8h: float
    funding_interval_hours: float
    countdown_sec: int
    is_current_long: bool
    is_current_short: bool
    short_roll_net_usd: float | None = None
    short_roll_signal: str | None = None
    long_roll_net_usd: float | None = None
    long_roll_signal: str | None = None


class EntryOpportunity(BaseModel):
    """Evaluated candidate pair for opening a new hedge on an empty account."""

    id: str
    strategy: str
    base_asset: str
    contract_family: Literal["linear", "inverse", "spot_perp"] = "linear"
    exceeds_capacity: bool = False
    signal: Literal["GO", "WAIT"]
    long_exchange: str
    long_symbol: str
    long_is_spot: bool = False
    long_price: float
    long_contract_multiplier: float = 1.0
    long_contracts: float | None = None
    long_rate_8h: float
    long_interval_hours: float = 8.0
    long_countdown_sec: int = 0
    short_exchange: str
    short_symbol: str
    short_price: float
    short_contract_multiplier: float = 1.0
    short_contracts: float | None = None
    short_rate_8h: float
    short_interval_hours: float = 8.0
    short_countdown_sec: int = 0
    quantity: float
    notional_usd: float
    gross_gap_usd: float
    gross_gap_per_unit: float
    maker_taker_fee_usd: float
    taker_taker_fee_usd: float
    slippage_usd: float
    net_entry_maker_taker_usd: float
    net_entry_taker_taker_usd: float
    long_funding_8h_usd: float
    short_funding_8h_usd: float
    combined_funding_8h_usd: float
    combined_funding_24h_usd: float
    funding_gap_8h: float
    break_even_periods: float | None = None
    break_even_hours: float | None = None
    price_source: Literal["live_book", "mark", "candle"] = "mark"
    reason: str


class PositionCapacity(BaseModel):
    """20x per-side position capacity summary for an account."""

    leverage_per_side: float = 20.0
    max_side_notional_usd: float
    used_side_notional_usd: float
    remaining_side_notional_usd: float
    used_pct: float
    remaining_coin_qty: float | None = None
    base_asset: str | None = None


class PositionActionEvaluation(BaseModel):
    """Evaluation of scaling in or reducing the currently open paired position."""

    action_type: Literal["scale_in", "reduce"]
    execution_mode: Literal["maker-taker", "maker-maker"] = "maker-taker"
    signal: Literal["GO", "WAIT"]
    base_asset: str
    long_exchange: str
    long_symbol: str
    long_is_spot: bool = False
    long_price: float
    long_contract_multiplier: float = 1.0
    long_contracts: float | None = None
    short_exchange: str
    short_symbol: str
    short_price: float
    short_contract_multiplier: float = 1.0
    short_contracts: float | None = None
    current_qty: float
    delta_qty: float
    delta_notional_usd: float
    resulting_qty: float
    resulting_side_notional_usd: float
    exceeds_capacity: bool = False
    opening_spread_per_unit: float | None = None
    current_spread_per_unit: float
    projected_opening_spread_per_unit: float | None = None
    gross_usd: float
    maker_taker_fee_usd: float
    slippage_usd: float
    net_usd: float
    missing_usd_to_go: float = 0.0
    current_funding_8h_usd: float
    delta_funding_8h_usd: float
    resulting_funding_8h_usd: float
    resulting_funding_24h_usd: float
    reason: str


class HedgePairSummary(BaseModel):
    """Summary of one compatible (long, short) hedge pair on an account."""

    pair_id: str
    base_asset: str
    family_group: Literal["linear", "spot_perp", "inverse"]
    long_exchange: str
    long_symbol: str
    long_family: Literal["linear", "inverse", "spot"]
    long_qty: float
    long_usd_notional: float | None = None
    short_exchange: str
    short_symbol: str
    short_family: Literal["linear", "inverse", "spot"]
    short_qty: float
    short_usd_notional: float | None = None
    matched_qty: float
    matched_usd_notional: float | None = None
    combined_funding_8h_usd: float
    top_signal: Literal["GO", "WAIT"] = "WAIT"
    is_selected: bool = False


class WatchdogReport(BaseModel):
    """Full watchdog report for a single trading account."""

    account: TradingAccount
    config: AccountStrategyConfig
    report_mode: Literal["roll", "entry", "partial"] = "roll"
    selected_coin: str | None = None
    available_coins: list[str] = Field(default_factory=list)
    available_pairs: list[HedgePairSummary] = Field(default_factory=list)
    selected_pair_id: str | None = None
    account_total_funding_8h_usd: float = 0.0
    account_total_funding_24h_usd: float = 0.0
    any_pair_has_go: bool = False
    source_mode: str = "live"
    updated_at: str
    next_refresh_at: str
    current_long_funding_8h_usd: float
    current_short_funding_8h_usd: float
    current_combined_funding_8h_usd: float
    current_combined_funding_24h_usd: float
    capacity: PositionCapacity | None = None
    scale_in: PositionActionEvaluation | None = None
    reduce: PositionActionEvaluation | None = None
    top_opportunities: list[RollOpportunity]
    all_roll_opportunities: list[RollOpportunity] = Field(default_factory=list)
    entry_opportunities: list[EntryOpportunity] = Field(default_factory=list)
    all_entry_opportunities: list[EntryOpportunity] = Field(default_factory=list)
    market_rows: list[MarketScannerRow]
    alert_fingerprint: str
    warnings: list[str]
    stale_markets: list[str] = Field(default_factory=list)
