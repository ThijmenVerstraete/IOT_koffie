"""Accounts and login tokens. No Flask request objects in here.

Flow: POST /api/login with username + password -> random token (returned once).
The browser sends it as 'Authorization: Bearer <token>'. The database only stores
a SHA-256 hash of the token, so a leaked database does not leak valid tokens."""
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from handlers import ApiError, get_db

TOKEN_HOURS = float(os.getenv("TOKEN_HOURS", "12"))
ROLE_LEVEL = {"user": 1, "admin": 2}
# Compared against when the username does not exist, so the response time does not
# reveal which usernames exist.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(16))


def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _utc(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")  # same format as SQLite datetime('now')


def _public(row):
    user_id, username, display_name, role = row
    return {"id": user_id, "username": username, "name": display_name, "role": role}


def create_user(username, display_name, password, role="user"):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO users (username, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
            (username.lower(), display_name, generate_password_hash(password), role),
        )


def set_password(username, password):
    """Change a password and log that user out everywhere. Returns False if unknown user."""
    with get_db() as conn:
        cur = conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (generate_password_hash(password), username.lower()),
        )
        if cur.rowcount:
            conn.execute(
                "DELETE FROM tokens WHERE user_id = (SELECT id FROM users WHERE username = ?)",
                (username.lower(),),
            )
        return cur.rowcount > 0


def login(data):
    """Check username + password. Returns {"token", "expires_at", "user"}."""
    if not isinstance(data, dict):
        raise ApiError("username and password are required")
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))
    if not username or not password:
        raise ApiError("username and password are required")

    with get_db() as conn:
        row = conn.execute(
            "SELECT id, username, display_name, role, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if row is None:
            check_password_hash(_DUMMY_HASH, password)
            raise ApiError("Wrong username or password", 401)
        if not check_password_hash(row[4], password):
            raise ApiError("Wrong username or password", 401)

        token = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
        conn.execute("DELETE FROM tokens WHERE expires_at <= datetime('now')")  # cleanup
        conn.execute(
            "INSERT INTO tokens (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (_hash_token(token), row[0], _utc(expires)),
        )
    return {"token": token, "expires_at": _utc(expires) + "Z", "user": _public(row[:4])}


def user_for_token(token):
    """Return the user belonging to a valid, unexpired token, or None."""
    if not token:
        return None
    with get_db() as conn:
        row = conn.execute(
            "SELECT u.id, u.username, u.display_name, u.role FROM tokens t "
            "JOIN users u ON u.id = t.user_id "
            "WHERE t.token_hash = ? AND t.expires_at > datetime('now')",
            (_hash_token(token),),
        ).fetchone()
    return _public(row) if row else None


def logout(token):
    with get_db() as conn:
        conn.execute("DELETE FROM tokens WHERE token_hash = ?", (_hash_token(token),))
