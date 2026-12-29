"""Keeps the MQTT sensors up to date. The rest of WattPlan never waits for the broker.

Everything is retained and sent with QoS 0. Nothing is queued while the broker is away: on every
connection the current state is sent from scratch, so an old value can never arrive late.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime

import paho.mqtt.client as paho

from wattplan.messages import OFFLINE, ONLINE, SERVICE_TOPIC, discovery, messages
from wattplan.models import Broker, PlanResult, SensorSettings
from wattplan.sensors import SensorBoard

log = logging.getLogger("uvicorn.error")


class MqttPublisher:
    def __init__(
        self,
        find_broker: Callable[[], Broker | None],
        sensors: SensorSettings,
        version: str,
        clock: Callable[[], datetime],
        max_sleep_s: float = 10,  # so that a jump in the system clock is noticed
        find_again_s: float = 10,  # between attempts to find a broker, or a login that works
    ) -> None:
        self._find_broker = find_broker
        self._find_again_s = find_again_s
        self._clock = clock
        self._max_sleep_s = max_sleep_s
        self._discovery = discovery(sensors, version)
        self._board = SensorBoard()
        self._sent: dict[str, str] = {}
        self._connected = False
        self._last_problem = ""
        self._lock = threading.Lock()  # protects everything above
        self._wake = threading.Event()
        self._stopping = False
        self._ticker = threading.Thread(target=self._tick, name="sensors", daemon=True)

        self._broker: Broker | None = None
        self._broker_lock = threading.Lock()  # protects the broker and starting and stopping it
        self._refused = threading.Event()
        self._stopped = threading.Event()
        self._finder = threading.Thread(target=self._find, name="find-broker", daemon=True)

        # With a fixed client ID, the broker sends the last will of a crashed WattPlan before it
        # lets the new one in. With a random ID it could arrive later and hide the sensors.
        self._client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id="wattplan")
        self._client.will_set(SERVICE_TOPIC, OFFLINE, qos=1, retain=True)
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.on_connect = self._on_connect
        self._client.on_connect_fail = self._on_connect_fail
        self._client.on_disconnect = self._on_disconnect

    def start(self) -> None:
        """Returns at once. Finding the broker, and connecting, happens in the background."""
        self._ticker.start()
        self._finder.start()

    def stop(self) -> None:
        self._stopping = True
        self._stopped.set()
        self._refused.set()
        self._wake.set()
        self._ticker.join()
        with self._lock:
            farewell = None
            if self._connected:
                farewell = self._client.publish(SERVICE_TOPIC, OFFLINE, retain=True)
        if farewell is not None:
            try:
                farewell.wait_for_publish(timeout=2)
            except (RuntimeError, ValueError):
                log.info("MQTT: the connection was lost while stopping")
        with self._broker_lock:
            self._disconnect()

    def _find(self) -> None:
        """Look for a broker until there is one, and again whenever it refuses the login."""
        while not self._stopping:
            try:
                broker = self._find_broker()
                if broker is not None and broker != self._broker:
                    with self._broker_lock:
                        if not self._stopping:
                            self._disconnect()
                            self._connect(broker)
            except Exception:
                log.exception("MQTT: could not look for a broker")
            else:
                if self._broker is not None:
                    self._refused.wait()
                    self._refused.clear()
            self._stopped.wait(self._find_again_s)

    def _connect(self, broker: Broker) -> None:
        password = broker.password.get_secret_value() if broker.password else None
        self._client.username_pw_set(broker.username, password)
        self._client.connect_async(broker.host, broker.port, keepalive=30)
        self._client.loop_start()
        self._broker = broker

    def _disconnect(self) -> None:
        if self._broker is not None:
            self._client.disconnect()
            self._client.loop_stop()
            self._broker = None

    def plan_finished(self, result: PlanResult) -> None:
        """Never raises: a problem with the sensors must not cost the caller the plan."""
        try:
            with self._lock:
                used = self._board.plan_finished(result, self._clock())
                self._publish_changes()
            if not used:
                first = result.schedule[0].start.isoformat()
                log.warning(
                    "The sensors keep the previous plan: this one starts %s and has %d "
                    "quarter-hours, so it does not cover the current time",
                    first,
                    len(result.schedule),
                )
        except Exception:
            log.exception("MQTT: could not update the sensors")
        self._wake.set()

    def _tick(self) -> None:
        """Publish again whenever time alone changes what the sensors should say."""
        while not self._stopping:
            sleep_s = self._max_sleep_s
            try:
                with self._lock:
                    # Read before publishing: a change that happens meanwhile must not be missed.
                    next_change = self._board.next_change(self._clock())
                    self._publish_changes()
                    until_change = (next_change - self._clock()).total_seconds()
                sleep_s = max(0.001, min(until_change, sleep_s))
            except Exception:
                log.exception("MQTT: could not update the sensors")
            self._wake.wait(sleep_s)
            self._wake.clear()

    def _publish_changes(self) -> None:
        if not self._connected:
            return
        for topic, payload in messages(self._board, self._clock()):
            if self._sent.get(topic) != payload:
                self._client.publish(topic, payload, retain=True)
                self._sent[topic] = payload

    def _on_connect(self, client, _userdata, _flags, reason_code, _properties) -> None:
        if reason_code.is_failure:
            self._report_problem(f"the broker refused the connection ({reason_code})")
            self._refused.set()
            return
        with self._lock:
            self._connected = True
            self._last_problem = ""
            self._sent.clear()
            client.publish(*self._discovery, retain=True)
            self._publish_changes()
            # Last, so that values from an earlier run are gone before the sensors show.
            client.publish(SERVICE_TOPIC, ONLINE, retain=True)
        log.info("MQTT: connected to %s:%d", client.host, client.port)

    def _on_connect_fail(self, _client, _userdata) -> None:
        self._report_problem("cannot reach the broker")

    def _on_disconnect(self, _client, _userdata, _flags, reason_code, _properties) -> None:
        with self._lock:
            was_connected, self._connected = self._connected, False
        if was_connected and not self._stopping:
            self._report_problem(f"lost the connection ({reason_code})")

    def _report_problem(self, problem: str) -> None:
        """Log a problem once, not on every attempt."""
        if problem != self._last_problem:
            self._last_problem = problem
            log.warning("MQTT: %s, trying again in the background", problem)
