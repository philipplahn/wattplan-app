"""What the sensors say at a given time. Pure logic: no clock and no MQTT in here."""

import json
from datetime import datetime, timedelta

from wattplan.models import SLOT_MINUTES, PlanResult, SensorSettings

STALE_AFTER = timedelta(minutes=40)
SLOT = timedelta(minutes=SLOT_MINUTES)
SERVICE_TOPIC = "wattplan/availability"
ONLINE, OFFLINE = "online", "offline"
STATUSES = ["waiting", "optimal", "feasible", "error", "stale"]

Message = tuple[str, str]  # topic, payload


def compact(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def discovery(settings: SensorSettings, version: str) -> Message:
    """One retained message that describes the device and all its sensors."""
    power = {
        "device_class": "power",
        "state_class": "measurement",
        "unit_of_measurement": "W",
        "suggested_display_precision": 0,
    }
    # The level has no device_class "battery": it is a plan, not the state of a real battery.
    sensors = {
        "battery_power": power | {"icon": "mdi:home-battery"},
        "grid_power": power | {"icon": "mdi:transmission-tower"},
        "soc": {
            "state_class": "measurement",
            "unit_of_measurement": "%",
            "suggested_display_precision": 1,
            "icon": "mdi:battery-clock",
        },
        "cost": {
            "device_class": "monetary",
            "unit_of_measurement": settings.currency,
            "suggested_display_precision": 2,
        },
        "ev_power": power | {"icon": "mdi:ev-station"},
        "status": {"device_class": "enum", "options": STATUSES, "icon": "mdi:calendar-clock"},
    }
    components = {}
    for key, details in sensors.items():
        topics = [SERVICE_TOPIC]
        if key != "status":
            topics.append(f"wattplan/{key}/availability")
        components[key] = {
            "platform": "sensor",
            "unique_id": f"wattplan_{key}",
            "default_entity_id": f"sensor.wattplan_{key}",
            "name": getattr(settings, f"name_{key}"),
            "state_topic": f"wattplan/{key}/state",
            "json_attributes_topic": f"wattplan/{key}/attributes",
            "availability": [{"topic": topic} for topic in topics],
            "availability_mode": "all",
        } | details
    payload = {
        "device": {"identifiers": ["wattplan"], "name": "WattPlan", "sw_version": version},
        "origin": {"name": "WattPlan", "sw_version": version},
        "components": components,
    }
    return f"{settings.discovery_prefix}/device/wattplan/config", compact(payload)


class SensorBoard:
    """Remembers the last good plan and the last failure, and turns them into messages."""

    def __init__(self) -> None:
        self._plan: PlanResult | None = None
        self._calculated_at: datetime | None = None
        self._failure: str | None = None

    def plan_finished(self, result: PlanResult, now: datetime) -> bool:
        """False if the plan was left out, because its schedule does not cover the time now."""
        if result.status == "error":
            self._failure = result.message
        elif self._slot_index(result, now) is None:
            return False
        else:
            self._plan, self._calculated_at, self._failure = result, now, None
        return True

    def next_change(self, now: datetime) -> datetime:
        """When `messages` may next give something else, if no plan arrives before that."""
        change = now - (now - datetime.min.replace(tzinfo=now.tzinfo)) % SLOT + SLOT
        if self._calculated_at is not None and now < self._calculated_at + STALE_AFTER:
            change = min(change, self._calculated_at + STALE_AFTER)
        return change

    @staticmethod
    def _slot_index(plan: PlanResult | None, now: datetime) -> int | None:
        if plan is None:
            return None
        index = (now - plan.schedule[0].start) // SLOT
        return index if 0 <= index < len(plan.schedule) else None

    def _status(self, now: datetime) -> tuple[str, str]:
        if self._plan is None:
            if self._failure is not None:
                return "error", self._failure
            return "waiting", "No plan since WattPlan started"
        reason = ""
        if now - self._calculated_at >= STALE_AFTER:
            reason = f"No new plan for {STALE_AFTER.seconds // 60} minutes"
        elif self._slot_index(self._plan, now) is None:
            reason = "The plan does not cover the current time"
        if reason:
            return "stale", f"{reason}. {self._failure}" if self._failure else reason
        if self._failure is not None:
            return "error", self._failure
        return self._plan.status, self._plan.message

    def messages(self, now: datetime) -> list[Message]:
        """All sensor topics, in the order they must be published."""
        plan, index = self._plan, self._slot_index(self._plan, now)
        status, message = self._status(now)
        visible = index is not None and status != "stale"
        found: list[Message] = []

        def add(key: str, state: object, attributes: dict | None) -> None:
            """No attributes means unavailable, and wipes any old retained value."""
            if attributes is None:
                found.append((f"wattplan/{key}/availability", OFFLINE))
                found.append((f"wattplan/{key}/state", ""))
                found.append((f"wattplan/{key}/attributes", "{}"))
            else:
                # Attributes first: an automation that starts when the state changes may read them.
                found.append((f"wattplan/{key}/attributes", compact(attributes)))
                found.append((f"wattplan/{key}/state", str(state)))
                found.append((f"wattplan/{key}/availability", ONLINE))

        columns = {
            "battery_power": lambda slot: round(slot.battery_w),
            "grid_power": lambda slot: round(slot.grid_w),
            "soc": lambda slot: round(slot.soc * 100, 1),
        }
        for key, value in columns.items():
            if not visible:
                add(key, None, None)
            else:
                rows = [{"start": s.start.isoformat(), "value": value(s)} for s in plan.schedule]
                add(key, rows[index]["value"], {"plan": rows})
        if not visible:
            add("cost", None, None)
        else:
            costs = {
                "baseline_cost": round(plan.baseline_cost, 2),
                "savings": round(plan.savings, 2),
            }
            add("cost", round(plan.total_cost, 2), costs)

        # Unavailable means that WattPlan does not know, and must never look like 0: do not charge.
        if not visible or plan.ev_mode is None:
            add("ev_power", None, None)
        else:
            rows = [{"start": s.start.isoformat(), "value": round(s.ev_w)} for s in plan.schedule]
            limit = plan.schedule[index].ev_limit_w
            car = {
                "mode": plan.ev_mode,
                "limit_w": None if limit is None else round(limit),  # never 0, which means wait
                "energy_wh": round(plan.ev_energy_wh),
                "sun_wh": round(plan.ev_sun_wh),
                "shortfall_wh": round(plan.ev_shortfall_wh),
                "waiting_wh": round(plan.ev_waiting_wh),
                "skipped_wh": round(plan.ev_skipped_wh),
                "cost": round(plan.ev_cost, 2),
            }
            add("ev_power", rows[index]["value"], car | {"plan": rows})

        details = {
            "calculated_at": plan
            and self._calculated_at.astimezone(plan.schedule[0].start.tzinfo).isoformat(
                timespec="seconds"
            ),
            "solve_ms": plan and round(plan.solve_ms),
            "message": message,
        }
        found.append(("wattplan/status/attributes", compact(details)))
        found.append(("wattplan/status/state", status))
        return found
