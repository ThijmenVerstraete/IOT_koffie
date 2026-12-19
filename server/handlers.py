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
MAX_NAME_LENGTH = 40
# Last known sensor values per machine (None = not received yet)
SENSOR_COLUMNS = {"temperature": "temperature", "ambient": "ambient", "water": "water_level"}
machines = {
    m: {"temperature": None, "ambient": None, "water": None, "distance": None}
    for m in mqtt_client.MACHINES
}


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


def _add_column(conn, table, column, definition):
    """For databases created before the column existed."""
    columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    """Create the tables if needed and restore the last known state of every machine."""
    with get_db() as conn:
        with open(SCHEMA_PATH) as f:
            conn.executescript(f.read())
        _add_column(conn, "coffee_requests", "drink", "TEXT NOT NULL DEFAULT 'koffie'")
        _add_column(conn, "coffee_requests", "user_id", "INTEGER REFERENCES users (id)")
        _add_column(conn, "coffee_requests", "machine_id", "TEXT REFERENCES machines (id)")
        _add_column(conn, "sensor_data", "machine_id", "TEXT REFERENCES machines (id)")
        _add_column(conn, "sensor_data", "ambient", "REAL")
        # New machines start with their id as name; an admin can rename them
        conn.executemany(
            "INSERT OR IGNORE INTO machines (id, name) VALUES (?, ?)",
            [(m, m) for m in mqtt_client.MACHINES],
        )
        # Latest known value per machine and column (a row may only contain some of them)
        for machine_id, state in machines.items():
            for key, column in SENSOR_COLUMNS.items():
                row = conn.execute(
                    f"SELECT {column} FROM sensor_data WHERE machine_id = ? AND {column} IS NOT NULL "
                    "ORDER BY id DESC LIMIT 1",
                    (machine_id,),
                ).fetchone()
                if row:
                    state[key] = row[0]


def save_sensor_reading(conn, machine_id, temperature=None, water=None, ambient=None):
    conn.execute(
        "INSERT INTO sensor_data (machine_id, temperature, water_level, ambient) VALUES (?, ?, ?, ?)",
        (machine_id, temperature, water, ambient),
    )


def _machine_names(conn):
    return dict(conn.execute("SELECT id, name FROM machines"))


def _get_machine_id(data):
    """The 'machine' field of a request body; must be one of the configured machines."""
    machine_id = data.get("machine") if isinstance(data, dict) else None
    if machine_id not in machines:
        raise ApiError(f"machine must be one of: {', '.join(machines)}")
    return machine_id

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
    """All machines (in the order of MACHINES) with their nickname and sensor values."""
    with get_db() as conn:
        names = _machine_names(conn)
    return {
        "mqtt": mqtt_client.is_connected(),
        "machines": [
            {
                "id": machine_id,
                "name": names.get(machine_id, machine_id),
                "busy": mqtt_client.is_busy(machine_id),
                **state,
            }
            for machine_id, state in machines.items()
        ],
    }


def rename_machine(machine_id, data):
    """Admin: give a machine a nickname, e.g. {"name": "Keuken"}."""
    if machine_id not in machines:
        raise ApiError("Unknown machine", 404)
    name = data.get("name") if isinstance(data, dict) else None
    name = name.strip() if isinstance(name, str) else ""
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise ApiError(f"name must be 1-{MAX_NAME_LENGTH} characters")
    with get_db() as conn:
        conn.execute("UPDATE machines SET name = ? WHERE id = ?", (name, machine_id))
    return {"ok": True, "id": machine_id, "name": name}


def brew_coffee(data, user):
    """Validate the request, send the command over MQTT and record it."""
    machine_id = _get_machine_id(data)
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

    state = machines[machine_id]
    water_used = cups * WATER_PER_CUP
    # Unknown water level (no sensor message yet): do not block brewing
    if state["water"] is not None and state["water"] < water_used:
        raise ApiError("Not enough water")

    with _mqtt_errors():
        mqtt_client.start_brew(machine_id, strength, drink)

    if state["water"] is not None:
        state["water"] -= water_used  # the board's next sensor message corrects this

    with get_db() as conn:
        conn.execute(
            "INSERT INTO coffee_requests (cups, strength, water_used, drink, user_id, machine_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (cups, strength, water_used, drink, user["id"], machine_id),
        )
        save_sensor_reading(conn, machine_id, state["temperature"], state["water"], state["ambient"])

    return {
        "ok": True,
        "machine": machine_id,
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


def handle_sensor_message(machine_id, name, value):
    """Called by mqtt_client per sensor message: name is "distance" (cm),
    "temperature" (coffee, °C) or "ambient" (room, °C)."""
    state = machines.get(machine_id)
    if state is None:
        return
    if name == "temperature":
        state["temperature"] = value
        with get_db() as conn:
            save_sensor_reading(conn, machine_id, temperature=value)
    elif name == "ambient":
        state["ambient"] = value
        with get_db() as conn:
            save_sensor_reading(conn, machine_id, ambient=value)
    elif name == "distance":
        state["distance"] = value
        state["water"] = distance_to_water_percent(value)
        with get_db() as conn:
            save_sensor_reading(conn, machine_id, water=state["water"])


def set_relay(data):
    """Manual control (admin): {"machine": "psoc1", "on": true/false}."""
    machine_id = _get_machine_id(data)
    on = data.get("on")
    if not isinstance(on, bool):
        raise ApiError("on must be true or false")
    with _mqtt_errors():
        mqtt_client.set_relay(machine_id, on)
    return {"ok": True, "machine": machine_id, "on": on}


def set_servo(data):
    """Manual control (admin): {"machine": "psoc1", "angle": 0-180}."""
    machine_id = _get_machine_id(data)
    try:
        angle = int(data.get("angle"))
    except (TypeError, ValueError, AttributeError):
        raise ApiError("angle must be a number")
    if not 0 <= angle <= 180:
        raise ApiError("angle must be 0-180")
    with _mqtt_errors():
        mqtt_client.set_servo(machine_id, angle)
    return {"ok": True, "machine": machine_id, "angle": angle}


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
