"""Reads the options the user set in Home Assistant. Defaults and limits live in models.py."""

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError

from wattplan.models import Broker, SensorSettings, Settings

# Option name -> field name. The names in Settings are used as they are.
SETTINGS_OPTIONS = {name: name for name in Settings.model_fields}
SENSOR_OPTIONS = {
    "mqtt_discovery_prefix" if name == "discovery_prefix" else name: name
    for name in SensorSettings.model_fields
}
BROKER_OPTIONS = {f"mqtt_{name}": name for name in Broker.model_fields}


class OptionsError(Exception):
    """One or more options are wrong. The problems never contain the values."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Options:
    settings: Settings
    sensors: SensorSettings
    manual_broker: Broker | None
    ignored: list[str]  # options WattPlan does not know


def parse_options(raw: object) -> Options:
    if not isinstance(raw, dict):
        raise OptionsError(["the options must be a JSON object"])
    problems: list[str] = []

    def build(model: type[BaseModel], names: dict[str, str], **extra: str) -> BaseModel | None:
        given = {field: raw[option] for option, field in names.items() if option in raw}
        try:
            return model.model_validate(extra | given)
        except ValidationError as err:
            options = {field: option for option, field in names.items()}
            problems.extend(f"{options[e['loc'][0]]}: {e['msg']}" for e in err.errors())
            return None

    # The form in Home Assistant may leave an optional field as an empty text.
    raw = {
        option: value
        for option, value in raw.items()
        if not (option in BROKER_OPTIONS and value in ("", None))
    }
    settings = build(Settings, SETTINGS_OPTIONS)
    sensors = build(SensorSettings, SENSOR_OPTIONS)
    broker = build(Broker, BROKER_OPTIONS, host="none")  # so that the rest is always checked
    if problems:
        raise OptionsError(problems)
    known = {*SETTINGS_OPTIONS, *SENSOR_OPTIONS, *BROKER_OPTIONS}
    return Options(
        settings=settings,
        sensors=sensors,
        manual_broker=broker if "mqtt_host" in raw else None,
        ignored=sorted(set(raw) - known),
    )


def load_options(path: Path) -> Options:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as err:
        raise OptionsError([f"cannot read {path}: {err.strerror}"]) from err
    except ValueError as err:
        raise OptionsError([f"{path} is not valid JSON"]) from err
    return parse_options(raw)
