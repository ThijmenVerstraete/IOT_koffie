"""The logic behind the requests: machine state, database and business rules.
No Flask request/response objects in here; errors are raised as ApiError."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

from dotenv import load_dotenv

import mqtt_client

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DATABASE", os.path.join(BASE_DIR, "database.db"))
SCHEMA_PATH = os.path.join(BASE_DIR, "schema.sql")

WATER_PER_CUP = 10
# Afstand (cm) gemeten door sensor/afstand bij een leeg en een vol reservoir
WATER_DIST_EMPTY_CM = float(os.getenv("WATER_DIST_EMPTY_CM", "40"))
WATER_DIST_FULL_CM = float(os.getenv("WATER_DIST_FULL_CM", "5"))
machine = {"temperature": 20.0, "water": 80, "distance": None, "slider": None}


class ApiError(Exception):
    """Raised by handlers; api.py turns it into a JSON error response."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# ---- Database ---------------------------------------------------------------
@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    """Create the tables if needed and restore the last known machine state."""
    with get_db() as conn:
        with open(SCHEMA_PATH) as f:
            conn.executescript(f.read())
        # Older databases were created before the drink column existed
        columns = [row[1] for row in conn.execute("PRAGMA table_info(coffee_requests)")]
        if "drink" not in columns:
            conn.execute("ALTER TABLE coffee_requests ADD COLUMN drink TEXT NOT NULL DEFAULT 'koffie'")
        if "user_id" not in columns:
            conn.execute("ALTER TABLE coffee_requests ADD COLUMN user_id INTEGER REFERENCES users (id)")
        # Latest known value per column (a row may only contain some of them)
        for key, column in (("temperature", "temperature"), ("water", "water_level"), ("slider", "slider")):
            row = conn.execute(
                f"SELECT {column} FROM sensor_data WHERE {column} IS NOT NULL "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row:
                machine[key] = row[0]


def save_sensor_reading(conn, temperature=None, water=None, slider=None):
    conn.execute(
        "INSERT INTO sensor_data (temperature, water_level, slider) VALUES (?, ?, ?)",
        (temperature, water, slider),
    )

# ---- Request handlers -------------------------------------------------------
@contextmanager
def _mqtt_errors():
    """Turn MQTT exceptions into ApiErrors."""
    try:
        yield
    except mqtt_client.MqttOffline:
        raise ApiError("Machine not reachable (MQTT offline)", 503)
    except mqtt_client.MqttPublishFailed:
        raise ApiError("Could not send the command to the machine", 502)
    except mqtt_client.MachineBusy:
        raise ApiError("The machine is already brewing", 409)


def get_status():
    return {**machine, "mqtt": mqtt_client.is_connected(), "busy": mqtt_client.is_busy()}


def brew_coffee(data, user):
    """Validate the request, send the command over MQTT and record it."""
    try:
        cups = int(data.get("cups", 1))
        strength = int(data.get("strength", 2))
        drink = data.get("drink", "koffie")
    except (TypeError, ValueError, AttributeError):
        raise ApiError("cups and strength must be numbers")
    if not 1 <= cups <= 6 or not 1 <= strength <= 3:
        raise ApiError("cups must be 1-6 and strength 1-3")
    if drink not in mqtt_client.DOSE_ANGLES:
        raise ApiError(f"drink must be one of: {', '.join(mqtt_client.DOSE_ANGLES)}")

    water_used = cups * WATER_PER_CUP
    if machine["water"] < water_used:
        raise ApiError("Not enough water")

    with _mqtt_errors():
        mqtt_client.start_brew(strength, drink)

    machine["water"] -= water_used  # the board's next sensor message corrects this

    with get_db() as conn:
        conn.execute(
            "INSERT INTO coffee_requests (cups, strength, water_used, drink, user_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (cups, strength, water_used, drink, user["id"]),
        )
        save_sensor_reading(conn, machine["temperature"], machine["water"], machine["slider"])

    return {
        "ok": True,
        "cups": cups,
        "strength": strength,
        "drink": drink,
        **mqtt_client.brew_timing(strength),
    }


def distance_to_water_percent(distance_cm):
    """Ultrasone sensor zit boven het reservoir: hoe kleiner de afstand, hoe voller."""
    span = WATER_DIST_EMPTY_CM - WATER_DIST_FULL_CM
    percent = (WATER_DIST_EMPTY_CM - distance_cm) / span * 100
    return round(min(100.0, max(0.0, percent)), 1)


def handle_sensor_message(name, value):
    """Called by mqtt_client per sensor message: name is "distance" (cm) or "temperature" (°C)."""
    if name == "temperature":
        machine["temperature"] = value
        with get_db() as conn:
            save_sensor_reading(conn, temperature=value)
    elif name == "distance":
        machine["distance"] = value
        machine["water"] = distance_to_water_percent(value)
        with get_db() as conn:
            save_sensor_reading(conn, water=machine["water"])


def set_relay(data):
    """Manual control (admin): {"on": true/false}."""
    on = data.get("on") if isinstance(data, dict) else None
    if not isinstance(on, bool):
        raise ApiError("on must be true or false")
    with _mqtt_errors():
        mqtt_client.set_relay(on)
    return {"ok": True, "on": on}


def set_servo(data):
    """Manual control (admin): {"angle": 0-180}."""
    try:
        angle = int(data.get("angle"))
    except (TypeError, ValueError, AttributeError):
        raise ApiError("angle must be a number")
    if not 0 <= angle <= 180:
        raise ApiError("angle must be 0-180")
    with _mqtt_errors():
        mqtt_client.set_servo(angle)
    return {"ok": True, "angle": angle}


def get_stats(period):
    """Cups of coffee per hour (last 24 h) or per day (last 7 days), local time."""
    now = datetime.now()
    if period == "hour":
        fmt, step, count, since = "%Y-%m-%d %H:00", timedelta(hours=1), 24, "-25 hours"
        first = now.replace(minute=0, second=0, microsecond=0) - step * (count - 1)
    elif period == "day":
        fmt, step, count, since = "%Y-%m-%d", timedelta(days=1), 7, "-8 days"
        first = now.replace(hour=0, minute=0, second=0, microsecond=0) - step * (count - 1)
    else:
        raise ApiError("period must be 'hour' or 'day'")

    with get_db() as conn:
        rows = conn.execute(
            "SELECT strftime(?, requested_at, 'localtime') AS bucket, SUM(cups) "
            "FROM coffee_requests WHERE requested_at >= datetime('now', ?) "
            "GROUP BY bucket",
            (fmt, since),
        ).fetchall()
    totals = dict(rows)

    labels = [(first + step * i).strftime(fmt) for i in range(count)]
    return {"period": period, "labels": labels, "cups": [totals.get(b, 0) for b in labels]}
