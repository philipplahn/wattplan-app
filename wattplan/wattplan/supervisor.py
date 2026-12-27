"""Gets the MQTT login from the Supervisor. This is the only thing WattPlan asks it for."""

import json
import logging
import urllib.error
import urllib.request

from pydantic import ValidationError

from wattplan.models import Broker

log = logging.getLogger("uvicorn.error")
TIMEOUT_S = 5


class BrokerFinder:
    """The broker that the Supervisor knows, or else the one from the options, or else None."""

    def __init__(
        self, token: str | None, manual: Broker | None, url: str = "http://supervisor"
    ) -> None:
        self._token = token
        self._manual = manual
        self._url = url
        self._last_message = ""
        # Without this, a proxy in the environment could get to see the token.
        self._http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def __call__(self) -> Broker | None:
        broker, reason = self._ask_supervisor() if self._token else (None, "no Supervisor here")
        if broker is not None:
            self._say(f"using the broker from the Supervisor, {broker.host}:{broker.port}")
            return broker
        if self._manual is not None:
            where = f"{self._manual.host}:{self._manual.port}"
            self._say(f"using the broker from the options, {where} ({reason})")
            return self._manual
        self._say(f"no broker found ({reason}). Plans work, but there are no sensors yet")
        return None

    def _ask_supervisor(self) -> tuple[Broker | None, str]:
        request = urllib.request.Request(
            f"{self._url}/services/mqtt", headers={"Authorization": f"Bearer {self._token}"}
        )
        try:
            with self._http.open(request, timeout=TIMEOUT_S) as response:
                data = json.load(response)["data"]
                if data.get("ssl"):
                    return None, "the Supervisor's broker needs TLS, which WattPlan cannot do"
                wanted = {name: data.get(name) or None for name in ("username", "password")}
                return Broker(host=data["host"], port=data["port"], **wanted), ""
        except urllib.error.HTTPError as err:
            try:
                message = json.load(err)["message"]
            except (ValueError, KeyError, TypeError):
                message = f"HTTP {err.code}"
            return None, f"the Supervisor says: {message}"
        except OSError:
            return None, "the Supervisor does not answer"
        except (ValidationError, ValueError, KeyError, TypeError, AttributeError):
            return None, "the Supervisor gave an answer WattPlan does not understand"

    def _say(self, message: str) -> None:
        """Log only what is new, this is asked again and again."""
        if message != self._last_message:
            self._last_message = message
            log.info("MQTT: %s", message)
