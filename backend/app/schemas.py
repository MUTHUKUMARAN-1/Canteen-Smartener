from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class MenuItemOut(BaseModel):
    id: str
    name: str
    meal: str
    price: float
    unit_cost: float
    shelf_life_hours: float
    price_band: str = "medium"
    image: str


class MenuItemCreate(BaseModel):
    id: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    meal: str = Field(..., pattern="^(Breakfast|Lunch|Snacks)$")
    price: float = Field(..., gt=0)
    unit_cost: float = Field(..., gt=0)
    shelf_life_hours: float = Field(..., gt=0)
    price_band: str = Field(default="medium", pattern="^(low|medium|high)$")
    image: str = "images/idli.svg"


class DailyRecordOut(BaseModel):
    service_date: str
    meal_slot: str
    item_id: str
    units_prepared: int
    units_sold: int
    leftover_units: int
    other_disposal: int = 0
    price_band: str = "medium"
    event_flag: int = 0
    day_type: str = "weekday"
    is_censored: bool = False
    estimated_true_demand: Optional[float] = None
    reconciliation_ok: bool = True
    data_source: str = "synthetic_4w"


class ForecastItemOut(BaseModel):
    item_id: str
    forecast: int
    forecast_raw: float
    lower: int
    upper: int
    recommended: int
    historical_avg: float
    expected_leftover: float
    stockout_risk: float
    estimated_waste_cost: float
    estimated_lost_cost: float
    shelf_life_batches: int
    max_batch_units: int
    censoring_note: str
    factors: Dict[str, Any] = {}
    model_version: str


class SimulateRequest(BaseModel):
    item_id: str
    date: str
    event: bool = False
    penalty: float = Field(default=1.0, ge=0.25, le=10.0)
    demand_multiplier: float = Field(default=1.0, ge=0.5, le=2.0)
    waste_multiplier: float = Field(default=1.0, ge=0.5, le=3.0)
    perishability_hours: Optional[float] = Field(default=None, gt=0)


class SimulatePolicyOut(BaseModel):
    policy: str
    quantity: int
    actual_demand_avg: float
    units_sold_avg: float
    waste_units: float
    lost_units: float
    waste_cost: float
    lost_cost: float
    total_cost: float
    days: int
    batch_note: str = ""


class OverrideItemIn(BaseModel):
    quantity: int = Field(..., ge=0)
    reason: str = Field(default="", max_length=255)
    original: int = Field(..., ge=0)


class OverridesSaveRequest(BaseModel):
    date: str
    items: Dict[str, OverrideItemIn]


class ClosuresSaveRequest(BaseModel):
    dates: List[str]


class SettingsUpdateRequest(BaseModel):
    shortage_penalty: float = Field(default=1.0, ge=0.25, le=10.0)
    censor_uplift: float = Field(default=0.12, ge=0.0, le=0.5)
    waste_multiplier: float = Field(default=1.0, ge=0.5, le=3.0)
    active_model_preference: str = Field(default="auto")
