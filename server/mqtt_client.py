"""Everything that talks to the MQTT broker (HiveMQ). Knows nothing about Flask or the database."""
import json
import os

import paho.mqtt.client as paho
from dotenv import load_dotenv

load_dotenv()

# PSoC -> server : coffee/sensor         {"temperature": 85.2, "water": 64, "slider": 40} (any subset)
# server -> PSoC : coffee/command/brew   {"cups":2,"strength":3}
MQTT_HOST = os.getenv("MQTT_HOST")             # the <broker-host> from HiveMQ
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_PREFIX = os.getenv("MQTT_TOPIC_PREFIX", "coffee")
TOPIC_SENSOR = f"{MQTT_PREFIX}/sensor"
TOPIC_BREW = f"{MQTT_PREFIX}/command/brew"

_client = None
_on_sensor_message = None  # callback given to start(): called with the raw payload (bytes)


class MqttOffline(Exception):
    """No connection to the broker."""


class MqttPublishFailed(Exception):
    """The broker connection exists but the message could not be sent."""


def is_connected():
    return _client is not None and _client.is_connected()


def publish_brew(cups, strength):
    """Send the brew command to the machine. Raises MqttOffline / MqttPublishFailed."""
    if not is_connected():
        raise MqttOffline()
    payload = json.dumps({"cups": cups, "strength": strength}, separators=(",", ":"))
    info = _client.publish(TOPIC_BREW, payload, qos=1)
    if info.rc != paho.MQTT_ERR_SUCCESS:
        raise MqttPublishFailed()

    print("published")


def on_connect(client, userdata, flags, reason_code, properties):
    print("CONNACK received: %s" % (reason_code))
    if not reason_code.is_failure:
        client.subscribe(TOPIC_SENSOR, qos=1)  # in on_connect, so it is redone after a reconnect


def on_message(client, userdata, msg):
    if msg.topic == TOPIC_SENSOR and _on_sensor_message:
        try:
            _on_sensor_message(msg.payload)
        except Exception as err:  # never let a bad message kill the MQTT thread
            print(f"MQTT: error while handling {msg.topic}: {err}")


def start(on_sensor_message):
    """Connect in a background thread. on_sensor_message(payload: bytes) is called per sensor message."""
    global _client, _on_sensor_message
    _on_sensor_message = on_sensor_message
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