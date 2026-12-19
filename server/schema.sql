-- Every "brew coffee" request from the web page
CREATE TABLE IF NOT EXISTS coffee_requests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    requested_at TEXT    NOT NULL DEFAULT (datetime('now')),   -- UTC
    cups         INTEGER NOT NULL CHECK (cups BETWEEN 1 AND 6),
    strength     INTEGER NOT NULL CHECK (strength BETWEEN 1 AND 3),  -- 1 mild, 2 medium, 3 strong
    water_used   INTEGER NOT NULL,                             -- % of the tank
    drink        TEXT    NOT NULL DEFAULT 'koffie',            -- 'koffie' or 'choco'
    user_id      INTEGER REFERENCES users (id),                -- who pressed the button
    machine_id   TEXT    REFERENCES machines (id)              -- which machine (NULL: before there were two)
);

-- Readings from the machine / PSoC board
CREATE TABLE IF NOT EXISTS sensor_data (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TEXT    NOT NULL DEFAULT (datetime('now')),    -- UTC
    temperature REAL,                                          -- degrees Celsius
    water_level REAL,                                          -- % of the tank
    slider      INTEGER,                                       -- CapSense slider 0-100 (no longer used)
    machine_id  TEXT    REFERENCES machines (id),              -- which machine
    ambient     REAL                                           -- room temperature, degrees Celsius
);

-- The coffee machines. id = first part of their MQTT topics (psoc1, psoc2),
-- name = nickname chosen by an admin (e.g. "Keuken"). Rows are added at startup from MACHINES.
CREATE TABLE IF NOT EXISTS machines (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_coffee_requests_time ON coffee_requests (requested_at);
CREATE INDEX IF NOT EXISTS idx_sensor_data_time     ON sensor_data (recorded_at);

-- Accounts (created with: python create_users.py)
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,                     -- used to log in, lowercase
    display_name  TEXT    NOT NULL,
    password_hash TEXT    NOT NULL,                            -- werkzeug hash, never the password itself
    role          TEXT    NOT NULL CHECK (role IN ('user', 'admin'))
);

-- Login tokens: only a SHA-256 hash of the token is stored
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT    PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),     -- UTC
    expires_at TEXT    NOT NULL                                -- UTC
);
CREATE INDEX IF NOT EXISTS idx_tokens_user ON tokens (user_id);
