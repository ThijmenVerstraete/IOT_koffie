"""Everything that talks to the MQTT broker. Knows nothing about Flask or the database.

Elke machine (PSoC-bord) heeft zijn eigen topics onder zijn id, bv. psoc1 en psoc2
(zoals in MQTT Explorer, payload = platte tekst, geen JSON):
  machine -> server : <id>/sensor/afstand      "39.7"   afstand tot het water in cm (= waterniveau)
  machine -> server : <id>/sensor/temperatuur  "85.2"   koffietemperatuur in °C
  machine -> server : <id>/sensor/omgeving     "23.6"   omgevingstemperatuur in °C
  server -> machine : <id>/relais/status       "ON"/"OFF"  zet-koffie-knop
  server -> machine : <id>/servo/hoek          "180" / "0" hoek (koffie 180, choco CHOCO_DOSE_ANGLE) van de servo in graden
"""
import os
import threading
import time

import paho.mqtt.client as paho
from dotenv import load_dotenv

load_dotenv()

MQTT_HOST = os.getenv("MQTT_HOST")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))

# Ids of the machines = first part of their topics. Comma separated, e.g. "psoc1,psoc2"
MACHINES = [m.strip() for m in os.getenv("MACHINES", "psoc1,psoc2").split(",") if m.strip()]

# Optional prefix, e.g. "koffie" -> "koffie/psoc1/sensor/afstand". Empty = topics as in MQTT Explorer.
_prefix = os.getenv("MQTT_TOPIC_PREFIX", "").strip("/")
_p = f"{_prefix}/" if _prefix else ""


def _topic(machine, suffix):
    return f"{_p}{machine}/{suffix}"


# Sensor topic -> (machine, name), name as passed to the on_sensor_value callback
SENSOR_SUFFIXES = {
    "sensor/afstand": "distance",
    "sensor/temperatuur": "temperature",
    "sensor/omgeving": "ambient",
}
_sensor_topics = {
    _topic(m, suffix): (m, name) for m in MACHINES for suffix, name in SENSOR_SUFFIXES.items()
}

RELAY_ON = os.getenv("RELAY_ON", "ON")
RELAY_OFF = os.getenv("RELAY_OFF", "OFF")

SERVO_REST_ANGLE = int(os.getenv("SERVO_REST_ANGLE", "0"))
# Elke drank heeft zijn eigen hoek (ander vakje/reservoir)
DOSE_ANGLES = {
    "koffie": int(os.getenv("SERVO_DOSE_ANGLE", "180")),
    "choco": int(os.getenv("CHOCO_DOSE_ANGLE", "90")),
}
# Servo blijft SERVO_SECONDS_PER_STRENGTH * sterkte seconden open (mild 1 s, medium 2 s, sterk 3 s)
SERVO_SECONDS_PER_STRENGTH = float(os.getenv("SERVO_SECONDS_PER_STRENGTH", "1"))
# Tijdens het doseren schudt de servo rond de dose-hoek: om de SERVO_WIGGLE_SECONDS
# afwisselend SERVO_WIGGLE_DEGREES erboven en eronder (0 = niet schudden)
SERVO_WIGGLE_DEGREES = int(os.getenv("SERVO_WIGGLE_DEGREES", "10"))
SERVO_WIGGLE_SECONDS = float(os.getenv("SERVO_WIGGLE_SECONDS", "0.3"))
STRENGTHS = (1, 2, 3)
RELAY_PULSE_SECONDS = float(os.getenv("RELAY_PULSE_SECONDS", "1"))
# Hoe lang het echt duurt voor het kopje vol is na het indrukken van de knop.
# Standaard even lang als de relaispuls; meet het en zet het in .env als het afwijkt.
BREW_FILL_SECONDS = float(os.getenv("BREW_FILL_SECONDS", str(RELAY_PULSE_SECONDS)))

_client = None
_on_sensor_value = None  # callback given to start(): called with (machine, name, float)
_brew_locks = {m: threading.Lock() for m in MACHINES}  # one brew sequence per machine at a time


class MqttOffline(Exception):
    """No connection to the broker."""


class MqttPublishFailed(Exception):
    """The broker connection exists but the message could not be sent."""


class MachineBusy(Exception):
    """A brew sequence is already running on this machine."""


class UnknownMachine(ValueError):
    """The machine id is not in MACHINES."""


def _check_machine(machine):
    if machine not in _brew_locks:
        raise UnknownMachine(machine)


def is_connected():
    return _client is not None and _client.is_connected()


def is_busy(machine):
    _check_machine(machine)
    return _brew_locks[machine].locked()


def _publish(topic, value):
    if not is_connected():
        raise MqttOffline()
    info = _client.publish(topic, str(value), qos=1)
    if info.rc != paho.MQTT_ERR_SUCCESS:
        raise MqttPublishFailed()


def set_relay(machine, on):
    """Zet het relais (de zet-koffie-knop) van een machine aan of uit."""
    _check_machine(machine)
    _publish(_topic(machine, "relais/status"), RELAY_ON if on else RELAY_OFF)


def set_servo(machine, angle):
    """Draai de servo van een machine naar een hoek (0-180 graden)."""
    _check_machine(machine)
    _publish(_topic(machine, "servo/hoek"), int(angle))


def brew_timing(strength):
    """How long start_brew() takes, so the website can animate along.
    Servo and relay start at the same moment, so the phases overlap."""
    dose = round(SERVO_SECONDS_PER_STRENGTH * strength, 3)
    return {
        "dose_seconds": dose,  # servo open
        "fill_seconds": BREW_FILL_SECONDS,  # relay pressed, cup filling (from the same start)
        "total_seconds": max(dose, BREW_FILL_SECONDS),  # until both are done
    }


def _try(action, machine, *args):
    """Run one step; on failure log it and go on, so the other part still stops."""
    try:
        action(machine, *args)
    except (MqttOffline, MqttPublishFailed) as err:
        print(f"MQTT: {action.__name__}{args} on {machine} failed: {type(err).__name__}")


def _wiggle_angles(dose_angle):
    """The two angles the servo alternates between while dosing, within 0-180."""
    return [
        max(0, min(180, dose_angle + SERVO_WIGGLE_DEGREES)),
        max(0, min(180, dose_angle - SERVO_WIGGLE_DEGREES)),
    ]


def _finish_brew(machine, strength, dose_angle, started):
    """Runs in a background thread after start_brew() opened the servo and pressed the relay;
    holds the machine's lock. Until the dose time is over the servo wiggles around the dose
    angle; servo and relay are each stopped after their own time (counted from `started`)."""
    try:
        dose_end = started + SERVO_SECONDS_PER_STRENGTH * strength
        relay_end = started + RELAY_PULSE_SECONDS
        wiggle = SERVO_WIGGLE_DEGREES > 0 and SERVO_WIGGLE_SECONDS > 0
        angles = _wiggle_angles(dose_angle)
        next_wiggle = started + SERVO_WIGGLE_SECONDS
        servo_open, relay_on, step = True, True, 0

        while servo_open or relay_on:
            now = time.monotonic()
            if relay_on and now >= relay_end:
                _try(set_relay, machine, False)  # De zet-koffie-knop weer loslaten
                relay_on = False
            if servo_open and now >= dose_end:
                _try(set_servo, machine, SERVO_REST_ANGLE)  # Klaar met doseren
                servo_open = False
            elif servo_open and wiggle and now >= next_wiggle:
                _try(set_servo, machine, angles[step % 2])  # +10, -10, +10, ...
                step += 1
                next_wiggle += SERVO_WIGGLE_SECONDS
            # Sleep until the next thing that has to happen
            deadlines = []
            if relay_on:
                deadlines.append(relay_end)
            if servo_open:
                deadlines.append(min(dose_end, next_wiggle) if wiggle else dose_end)
            if deadlines:
                time.sleep(max(0.0, min(deadlines) - time.monotonic()))
    finally:
        _brew_locks[machine].release()


def start_brew(machine, strength, drink="koffie"):
    """Start the brew sequence on one machine: servo (dosing) and relay (brew button) at the
    same moment. Returns immediately; the servo wiggles and both are stopped in the background.
    Raises UnknownMachine / MqttOffline / MqttPublishFailed / MachineBusy."""
    _check_machine(machine)
    if strength not in STRENGTHS:
        raise ValueError("strength must be 1-3")
    if drink not in DOSE_ANGLES:
        raise ValueError(f"drink must be one of {sorted(DOSE_ANGLES)}")
    if not is_connected():
        raise MqttOffline()
    lock = _brew_locks[machine]
    if not lock.acquire(blocking=False):
        raise MachineBusy()
    # Both starts synchronously, so errors reach the caller
    dose_angle = DOSE_ANGLES[drink]
    try:
        set_servo(machine, dose_angle)
    except Exception:
        lock.release()
        raise
    try:
        set_relay(machine, True)
    except Exception:
        _try(set_servo, machine, SERVO_REST_ANGLE)  # do not leave the servo open
        lock.release()
        raise
    started = time.monotonic()
    threading.Thread(
        target=_finish_brew, args=(machine, strength, dose_angle, started), daemon=True
    ).start()


def on_connect(client, userdata, flags, reason_code, properties):
    print("CONNACK received: %s" % (reason_code))
    if not reason_code.is_failure:
        # in on_connect, so it is redone after a reconnect
        client.subscribe([(topic, 1) for topic in _sensor_topics])


def on_message(client, userdata, msg):
    if msg.topic not in _sensor_topics or _on_sensor_value is None:
        return
    machine, name = _sensor_topics[msg.topic]
    try:
        value = float(msg.payload.decode().strip())
    except (UnicodeDecodeError, ValueError):
        print(f"MQTT: ignoring invalid value on {msg.topic}: {msg.payload!r}")
        return
    try:
        _on_sensor_value(machine, name, value)
    except Exception as err:  # never let a bad message kill the MQTT thread
        print(f"MQTT: error while handling {msg.topic}: {err}")


def start(on_sensor_value):
    """Connect in a background thread. on_sensor_value(machine, name, value) is called per
    sensor message, with name "distance" (cm), "temperature" or "ambient" (°C)."""
    global _client, _on_sensor_value
    _on_sensor_value = on_sensor_value
    if not MQTT_HOST:
        print("MQTT_HOST is not set: MQTT is disabled (brewing will return 503).")
        return

    client = paho.Client(paho.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    # connect_async + loop_start (instead of connect): the app still starts when the
    # broker is unreachable, and the connection is retried in the background.
    client.connect_async(MQTT_HOST, MQTT_PORT)
    client.loop_start()
    _client = client
    print("mqtt started")
