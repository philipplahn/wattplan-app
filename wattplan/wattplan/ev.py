"""When the car charges. Worked out before the battery plan, where the car is part of the load.

Pure functions: no I/O and no clock.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from wattplan.models import SLOT_HOURS, SLOT_MINUTES, EvRequest, PlanRequest, Settings

EXTERNAL_SLOTS = 4  # a car that something else controls is expected to go on for this long
DONE_WH = 1e-6  # less than this left is rounding, and must not use another quarter-hour


class HouseWithCar(Protocol):
    """What the car's schedule depends on: a plan request or a finished session."""

    start: datetime
    prediction_horizon: int
    load_power_forecast: list[float]  # without the car
    pv_power_forecast: list[float]
    load_cost_forecast: list[float]
    prod_price_forecast: list[float]
    ev: EvRequest


@dataclass(frozen=True)
class EvSchedule:
    ev_w: list[float]  # average power in each quarter-hour
    shortfall_wh: float = 0  # missing at ready_by
    waiting_wh: float = 0  # waits for prices that are not published yet
    skipped_wh: float = 0  # extra energy that was too expensive or did not fit


def ev_schedule(request: HouseWithCar, settings: Settings) -> EvSchedule:
    """The car's power in each quarter-hour. `request.ev` must be set."""
    if request.ev.mode == "external":
        return _external(request, request.ev, settings)
    return _planned(request, request.ev, settings)


def add_car(request: PlanRequest, settings: Settings) -> tuple[PlanRequest, EvSchedule | None]:
    """The request with the car as part of the load, for a plan or a price. No car: unchanged."""
    if request.ev is None:
        return request, None
    car = ev_schedule(request, settings)
    load = [w + ev for w, ev in zip(request.load_power_forecast, car.ev_w, strict=True)]
    available = request.battery_discharge_availability
    if not request.ev.battery_may_supply:
        available = [0 if ev > 0 else a for a, ev in zip(available, car.ev_w, strict=True)]
    changes = {"load_power_forecast": load, "battery_discharge_availability": available, "ev": None}
    return request.model_copy(update=changes), car


def _room(request: HouseWithCar, settings: Settings, t: int) -> float:
    """What the import limit leaves for the car when the battery rests."""
    return settings.max_import_w - request.load_power_forecast[t] + request.pv_power_forecast[t]


def _external(request: HouseWithCar, ev: EvRequest, settings: Settings) -> EvSchedule:
    """The caller asks for a new plan when the car starts or stops, so there is no guessing."""
    ev_w = [0.0] * request.prediction_horizon
    if ev.charging_now:
        for t in range(EXTERNAL_SLOTS):
            ev_w[t] = max(min(ev.power_now_w, _room(request, settings, t)), 0.0)
    return EvSchedule(ev_w)


def _planned(request: HouseWithCar, ev: EvRequest, settings: Settings) -> EvSchedule:
    """First what is wanted at once, then the needed energy where it is cheapest, then the extra."""
    slots = request.prediction_horizon
    # In UTC, so that it is right when the clocks change.
    time_left = ev.ready_by.astimezone(UTC) - request.start.astimezone(UTC)
    slots_to_deadline = time_left // timedelta(minutes=SLOT_MINUTES)

    needed, extra, waiting = ev.energy_needed_wh, ev.energy_extra_wh, 0.0
    if slots_to_deadline > slots:  # past the last known price: only plan what cannot wait
        later = (slots_to_deadline - slots) * settings.ev_max_power_w * SLOT_HOURS
        needed = max(needed - later, ev.energy_now_wh)
        waiting = ev.energy_needed_wh - needed + extra
        extra = 0.0

    cap = [min(settings.ev_max_power_w, _room(request, settings, t)) for t in range(slots)]
    least = max(settings.ev_min_power_w, 1)
    possible = [t for t in range(min(slots, slots_to_deadline)) if cap[t] >= least]

    def price(t: int) -> float:
        """Per kWh. Solar surplus would otherwise be sold, so it costs the sell price."""
        surplus = request.pv_power_forecast[t] - request.load_power_forecast[t]
        sun = min(max(surplus, 0), cap[t]) / cap[t]
        return sun * request.prod_price_forecast[t] + (1 - sun) * request.load_cost_forecast[t]

    def order(t: int) -> tuple[float, int]:
        """A car that already charges should not stop to save next to nothing."""
        keep_going = t == 0 and ev.charging_now
        return price(t) - (settings.ev_keep_charging_margin if keep_going else 0), t

    ev_w = [0.0] * slots

    def fill(candidates: Iterable[int], energy: float) -> float:
        """Use the room left in these quarter-hours, in this order. Returns what did not fit."""
        for t in candidates:
            if energy <= DONE_WH:
                break
            power = min(cap[t] - ev_w[t], energy / SLOT_HOURS)
            ev_w[t] += power
            energy -= power * SLOT_HOURS
        return energy if energy > DONE_WH else 0.0

    cheapest = sorted(possible, key=order)
    shortfall = fill(possible, ev.energy_now_wh)
    shortfall += fill(cheapest, needed - ev.energy_now_wh)
    # The limit is for the real price: the margin only changes the order.
    skipped = 0.0
    if extra:
        skipped = fill([t for t in cheapest if price(t) <= ev.extra_price_limit], extra)
    return EvSchedule(ev_w, shortfall_wh=shortfall, waiting_wh=waiting, skipped_wh=skipped)
