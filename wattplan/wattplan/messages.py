"""What the app sends over MQTT: the description of the sensors, and what they say."""

import json
from datetime import datetime

from wattplan.models import SensorSettings
from wattplan.sensors import STATUSES, SensorBoard

SERVICE_TOPIC = "wattplan/availability"
ONLINE, OFFLINE = "online", "offline"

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


def messages(board: SensorBoard, now: datetime) -> list[Message]:
    """All sensor topics, in the order they must be published."""
    found: list[Message] = []
    for key, state, attributes in board.view(now):
        topic = f"wattplan/{key}"
        if state is None:  # wipes any old retained value
            found.append((f"{topic}/availability", OFFLINE))
            found.append((f"{topic}/state", ""))
            found.append((f"{topic}/attributes", "{}"))
            continue
        # Attributes first: an automation that starts when the state changes may read them.
        found.append((f"{topic}/attributes", compact(attributes)))
        found.append((f"{topic}/state", str(state)))
        if key != "status":  # always available while WattPlan runs
            found.append((f"{topic}/availability", ONLINE))
    return found
