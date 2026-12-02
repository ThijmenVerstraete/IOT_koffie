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
machine = {"temperature": 20.0, "water": 80, "slider": None}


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
def get_status():
    return {**machine, "mqtt": mqtt_client.is_connected()}


def brew_coffee(data):
    """Validate the request, send the command over MQTT and record it."""
    try:
        cups = int(data.get("cups", 1))
        strength = int(data.get("strength", 2))
    except (TypeError, ValueError, AttributeError):
        raise ApiError("cups and strength must be numbers")
    if not 1 <= cups <= 6 or not 1 <= strength <= 3:
        raise ApiError("cups must be 1-6 and strength 1-3")

    water_used = cups * WATER_PER_CUP
    if machine["water"] < water_used:
        raise ApiError("Not enough water")

    try:
        mqtt_client.publish_brew(cups, strength)
    except mqtt_client.MqttOffline:
        raise ApiError("Machine not reachable (MQTT offline)", 503)
    except mqtt_client.MqttPublishFailed:
        raise ApiError("Could not send the command to the machine", 502)

    machine["water"] -= water_used  # the board's next sensor message corrects this

    with get_db() as conn:
        conn.execute(
            "INSERT INTO coffee_requests (cups, strength, water_used) VALUES (?, ?, ?)",
            (cups, strength, water_used),
        )
        save_sensor_reading(conn, machine["temperature"], machine["water"], machine["slider"])

    print("mqtt should work")
    return {"ok": True, "cups": cups, "strength": strength}


def handle_sensor_message(payload):
    """Called by mqtt_client for every message on the sensor topic (payload = bytes)."""
    try:
        data = json.loads(payload)
        temperature = float(data["temperature"]) if "temperature" in data else None
        water = float(data["water"]) if "water" in data else None
        slider = int(data["slider"]) if "slider" in data else None
    except (ValueError, TypeError):
        print(f"MQTT: ignoring invalid sensor message: {payload!r}")
        return False
    if temperature is None and water is None and slider is None:
        return False

    if temperature is not None:
        machine["temperature"] = temperature
    if water is not None:
        machine["water"] = water
    if slider is not None:
        machine["slider"] = slider

    with get_db() as conn:
        save_sensor_reading(conn, temperature, water, slider)
    return True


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
