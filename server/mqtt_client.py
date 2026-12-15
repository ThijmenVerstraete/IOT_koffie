"""Everything that talks to the MQTT broker. Knows nothing about Flask or the database.

Topics (zoals in MQTT Explorer, payload = platte tekst, geen JSON):
  machine -> server : sensor/afstand      "39.7"   afstand tot het water in cm (= waterniveau)
  machine -> server : sensor/temperatuur  "85.2"   koffietemperatuur in °C
  server -> machine : relais/status       "ON"/"OFF"  zet-koffie-knop
  server -> machine : servo/hoek          "180" / "0" hoek (koffie 180, choco CHOCO_DOSE_ANGLE) van de servo in graden
"""
import os
import threading
import time

import paho.mqtt.client as paho
from dotenv import load_dotenv

load_dotenv()

MQTT_HOST = os.getenv("MQTT_HOST")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))

# Optional prefix, e.g. "koffie" -> "koffie/sensor/afstand". Empty = topics as in MQTT Explorer.
_prefix = os.getenv("MQTT_TOPIC_PREFIX", "").strip("/")
_p = f"{_prefix}/" if _prefix else ""
TOPIC_DISTANCE = f"{_p}sensor/afstand"
TOPIC_TEMPERATURE = f"{_p}sensor/temperatuur"
TOPIC_RELAY = f"{_p}relais/status"
TOPIC_SERVO = f"{_p}servo/hoek"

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
STRENGTHS = (1, 2, 3)
RELAY_PULSE_SECONDS = float(os.getenv("RELAY_PULSE_SECONDS", "1"))
# Hoe lang het echt duurt voor het kopje vol is na het indrukken van de knop.
# Standaard even lang als de relaispuls; meet het en zet het in .env als het afwijkt.
BREW_FILL_SECONDS = float(os.getenv("BREW_FILL_SECONDS", str(RELAY_PULSE_SECONDS)))

_client = None
_on_sensor_value = None  # callback given to start(): called with (name, float)
_brew_lock = threading.Lock()  # only one brew sequence at a time


class MqttOffline(Exception):
    """No connection to the broker."""


class MqttPublishFailed(Exception):
    """The broker connection exists but the message could not be sent."""


class MachineBusy(Exception):
    """A brew sequence is already running."""


def is_connected():
    return _client is not None and _client.is_connected()


def is_busy():
    return _brew_lock.locked()


def _publish(topic, value):
    if not is_connected():
        raise MqttOffline()
    info = _client.publish(topic, str(value), qos=1)
    if info.rc != paho.MQTT_ERR_SUCCESS:
        raise MqttPublishFailed()


def set_relay(on):
    """Zet het relais (de zet-koffie-knop) aan of uit."""
    _publish(TOPIC_RELAY, RELAY_ON if on else RELAY_OFF)


def set_servo(angle):
    """Draai de servo naar een hoek (0-180 graden)."""
    _publish(TOPIC_SERVO, int(angle))


def brew_timing(strength):
    """How long each phase of start_brew() takes, so the website can animate along."""
    return {
        "dose_seconds": SERVO_SECONDS_PER_STRENGTH * strength,  # servo open, cup still empty
        "fill_seconds": BREW_FILL_SECONDS,  # relay pressed, cup filling
    }


def _finish_brew(strength):
    """Runs in a background thread after start_brew() turned the servo; holds _brew_lock."""
    try:
        # 1. Servo blijft open: hoe langer open, hoe meer koffie = sterker
        time.sleep(SERVO_SECONDS_PER_STRENGTH * strength)
        set_servo(SERVO_REST_ANGLE)
        # 2. Op de zet-koffie-knop "drukken"
        set_relay(True)
        time.sleep(RELAY_PULSE_SECONDS)
        set_relay(False)
    except (MqttOffline, MqttPublishFailed) as err:
        print(f"MQTT: brew sequence aborted: {type(err).__name__}")
    finally:
        _brew_lock.release()


def start_brew(strength, drink="koffie"):
    """Start the brew sequence (servo dosing, then relay). Returns immediately.
    Raises MqttOffline / MqttPublishFailed / MachineBusy."""
    if strength not in STRENGTHS:
        raise ValueError("strength must be 1-3")
    if drink not in DOSE_ANGLES:
        raise ValueError(f"drink must be one of {sorted(DOSE_ANGLES)}")
    if not is_connected():
        raise MqttOffline()
    if not _brew_lock.acquire(blocking=False):
        raise MachineBusy()
    try:
        set_servo(DOSE_ANGLES[drink])  # first step synchronously, so errors reach the caller
    except Exception:
        _brew_lock.release()
        raise
    # Rest of the sequence (wait, servo back, relay) in the background
    threading.Thread(target=_finish_brew, args=(strength,), daemon=True).start()


def on_connect(client, userdata, flags, reason_code, properties):
    print("CONNACK received: %s" % (reason_code))
    if not reason_code.is_failure:
        # in on_connect, so it is redone after a reconnect
        client.subscribe([(TOPIC_DISTANCE, 1), (TOPIC_TEMPERATURE, 1)])


def on_message(client, userdata, msg):
    names = {TOPIC_DISTANCE: "distance", TOPIC_TEMPERATURE: "temperature"}
    name = names.get(msg.topic)
    if name is None or _on_sensor_value is None:
        return
    try:
        value = float(msg.payload.decode().strip())
    except (UnicodeDecodeError, ValueError):
        print(f"MQTT: ignoring invalid value on {msg.topic}: {msg.payload!r}")
        return
    try:
        _on_sensor_value(name, value)
    except Exception as err:  # never let a bad message kill the MQTT thread
        print(f"MQTT: error while handling {msg.topic}: {err}")


def start(on_sensor_value):
    """Connect in a background thread. on_sensor_value(name, value) is called per sensor
    message, with name "distance" (cm) or "temperature" (°C)."""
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
