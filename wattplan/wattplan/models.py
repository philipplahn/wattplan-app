"""Request, settings and result types. All validation of input lives here."""

from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
)

SLOT_MINUTES = 15
SLOT_HOURS = SLOT_MINUTES / 60

Fraction = Annotated[float, Field(ge=0, le=1)]
# The upper bounds only catch nonsense, such as a value in the wrong unit.
Watts = Annotated[float, Field(ge=0, le=1_000_000)]
Price = Annotated[float, Field(ge=-1000, le=1000)]
Efficiency = Annotated[float, Field(gt=0, le=1)]


class PlanRequest(BaseModel):
    """The payload already sent to EMHASS, plus a few optional extensions."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False, frozen=True)

    # Declared first: the list validators below need it.
    prediction_horizon: Annotated[int, Field(ge=8, le=144)]
    start: AwareDatetime
    soc_init: Fraction
    soc_final: Fraction
    battery_minimum_state_of_charge: Fraction
    battery_charge_power_max: Watts
    load_power_forecast: list[Watts]
    pv_power_forecast: list[Watts]
    load_cost_forecast: list[Price]
    prod_price_forecast: list[Price]
    battery_discharge_availability: list[Annotated[int, Field(ge=0, le=1)]]
    soc_min_forecast: list[Fraction] | None = None
    # Same sign as battery_w. Makes the change into the first quarter-hour count too.
    battery_power_now: Annotated[float, Field(ge=-1_000_000, le=1_000_000)] | None = None

    @field_validator("start")
    @classmethod
    def _on_a_quarter_hour(cls, value: datetime) -> datetime:
        if value.minute % SLOT_MINUTES or value.second or value.microsecond:
            raise ValueError("start must be on a whole quarter-hour")
        return value

    @field_validator(
        "load_power_forecast",
        "pv_power_forecast",
        "load_cost_forecast",
        "prod_price_forecast",
        "battery_discharge_availability",
        "soc_min_forecast",
    )
    @classmethod
    def _one_item_per_slot(cls, value: list | None, info: ValidationInfo) -> list | None:
        horizon = info.data.get("prediction_horizon")  # missing if it was itself invalid
        if value is not None and horizon is not None and len(value) != horizon:
            raise ValueError(
                f"{info.field_name} has {len(value)} items, expected {horizon} (prediction_horizon)"
            )
        return value

    @property
    def reserve(self) -> list[float]:
        """Lowest allowed level at the end of each quarter-hour."""
        if self.soc_min_forecast is not None:
            return self.soc_min_forecast
        return [self.battery_minimum_state_of_charge] * self.prediction_horizon


class Settings(BaseModel):
    """Add-on options. The defaults match the current EMHASS configuration."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    battery_capacity_wh: Annotated[float, Field(gt=0)] = 22560
    charge_efficiency: Efficiency = 0.95
    discharge_efficiency: Efficiency = 0.95
    max_discharge_w: Watts = 13684  # before losses
    soc_max: Fraction = 1.0
    wear_cost_per_kwh: Annotated[float, Field(ge=0)] = 0.20
    max_import_w: Watts = 13000
    max_export_w: Watts = 13000
    inverter_max_w: Watts = 13000
    mip_gap: Annotated[float, Field(ge=0, lt=1)] = 0.0001
    # Absolute gap. The only one used when a penalty is part of the objective.
    mip_gap_abs_sek: Annotated[float, Field(ge=0)] = 0.001
    # SEK per kWh missing up to the reserve, per hour. Never part of total_cost.
    reserve_shortfall_cost: Annotated[float, Field(ge=0)] = 0.10
    solver_timeout_s: Annotated[float, Field(gt=0)] = 20
    timezone: str = "Europe/Stockholm"
    # Optional tie-breaker for fewer switches between running and resting: SEK per kW of change in
    # battery power between two quarter-hours. 0 = off. Never part of total_cost.
    power_change_cost: Annotated[float, Field(ge=0)] = 0
    # The battery rests or runs at least at this power, because it cannot follow a very low one.
    # 0 = off. The solver lowers it for a small solar surplus, a small load or a low limit.
    min_battery_power_w: Watts = 500

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError) as err:
            raise ValueError(f"timezone {value!r} is not known") from err
        return value

    @property
    def max_discharge_house_w(self) -> float:
        """Highest discharge power on the house side, after losses."""
        return self.max_discharge_w * self.discharge_efficiency


class Broker(BaseModel):
    """How to reach the MQTT broker."""

    # Errors must not print the input: it may be the password.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    host: Annotated[str, Field(min_length=1)]
    port: Annotated[int, Field(ge=1, le=65535)] = 1883
    username: str | None = None
    password: SecretStr | None = None


Name = Annotated[str, Field(min_length=1)]


class SensorSettings(BaseModel):
    """How the sensors show up in Home Assistant."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    discovery_prefix: Annotated[str, Field(pattern=r"^[^#+]+$")] = "homeassistant"
    # Display names. The entity IDs stay the same whatever the names are.
    name_battery_power: Name = "Battery power"
    name_grid_power: Name = "Grid power"
    name_soc: Name = "Battery level"
    name_cost: Name = "Cost"
    name_status: Name = "Status"


class Slot(BaseModel):
    """One quarter-hour of a schedule."""

    start: datetime
    battery_w: float  # positive when discharging
    grid_w: float  # positive when importing
    soc: float  # level at the end of the quarter-hour
    cost: float


class PlanResult(BaseModel):
    status: Literal["optimal", "feasible", "error"]
    message: str = ""
    total_cost: float | None = None
    baseline_cost: float | None = None
    savings: float | None = None  # against the baseline, corrected for the end level
    solve_ms: float = 0
    reserve_shortfall: float = 0  # largest gap below the reserve, 0-1
    soc_final_shortfall: float = 0  # how far below soc_final it ends, 0-1
    schedule: list[Slot] = []


class Violation(BaseModel):
    """A limit that a schedule breaks in one quarter-hour."""

    limit: str
    start: datetime
    value: float
    bound: float


class Evaluation(BaseModel):
    total_cost: float
    baseline_cost: float
    savings: float
    schedule: list[Slot]
    violations: list[Violation]
