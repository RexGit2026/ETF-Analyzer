from typing import Any, Literal
from pydantic import BaseModel, Field


class EtfCreate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=20)
    market: Literal["TW", "US"]
    asset_class: Literal["EQUITY", "BOND", "MULTI"] = "EQUITY"
    name: str = Field(..., min_length=1, max_length=120)
    issuer: str = ""
    currency: str | None = None
    adapter_key: str = "auto"
    adapter_config: dict[str, Any] = Field(default_factory=dict)
    update_cadence: Literal["DAILY", "MONTHLY"] = "DAILY"


class EtfUpdate(BaseModel):
    name: str | None = None
    issuer: str | None = None
    asset_class: Literal["EQUITY", "BOND", "MULTI"] | None = None
    adapter_key: str | None = None
    adapter_config: dict[str, Any] | None = None
    update_cadence: Literal["DAILY", "MONTHLY"] | None = None
    is_active: bool | None = None
    track_holdings: bool | None = None


class EtfOut(BaseModel):
    id: int
    symbol: str
    market: str
    asset_class: str
    name: str
    issuer: str
    currency: str
    adapter_key: str
    adapter_config: dict[str, Any] = Field(default_factory=dict)
    update_cadence: str
    is_active: bool
    track_holdings: bool = True
    created_at: str
    latest_date: str | None = None
    previous_date: str | None = None
    snapshot_count: int = 0
    total_holdings: int | None = None
    source_name: str | None = None
    latest_aum_native: float | None = None
    latest_nav: float | None = None
    latest_shares_outstanding: float | None = None
    latest_unit_change: float | None = None
    latest_premium_discount_pct: float | None = None
    latest_daily_flow_native: float | None = None
    metrics_count: int = 0


class SyncRequest(BaseModel):
    market: Literal["ALL", "TW", "US"] = "ALL"
    etf_ids: list[int] | None = None
    include_market_data: bool = True
    background: bool = True


class BackfillRequest(BaseModel):
    periods: int = Field(default=3, ge=1, le=12)


class OverlapRequest(BaseModel):
    etf_ids: list[int] = Field(..., min_length=2)
    exclude_cash: bool = True


class PortfolioItemIn(BaseModel):
    etf_id: int
    input_mode: Literal["WEIGHT", "AMOUNT"] = "AMOUNT"
    weight_pct: float = 0.0
    amount_native: float = 0.0
    currency: str = "TWD"


class PortfolioSaveRequest(BaseModel):
    portfolio_name: str = "default"
    items: list[PortfolioItemIn]


class PortfolioLookthroughRequest(BaseModel):
    items: list[PortfolioItemIn]
    display_currency: Literal["TWD", "USD"] = "TWD"
    exclude_cash: bool = False


class DashboardExportRequest(BaseModel):
    group_name: str = "全部清單"
    items: list[dict[str, Any]]


class AlertRuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    etf_id: int | None = None
    trigger_new_entry: bool = True
    trigger_removed: bool = True
    weight_delta_threshold_pct: float = Field(default=0.5, ge=0.0)
    shares_delta_threshold_pct: float = Field(default=10.0, ge=0.0)
    is_enabled: bool = True


class AlertRuleUpdate(BaseModel):
    name: str | None = None
    etf_id: int | None = None
    trigger_new_entry: bool | None = None
    trigger_removed: bool | None = None
    weight_delta_threshold_pct: float | None = Field(default=None, ge=0.0)
    shares_delta_threshold_pct: float | None = Field(default=None, ge=0.0)
    is_enabled: bool | None = None


class SettingsUpdate(BaseModel):
    settings: dict[str, str]
