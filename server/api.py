"""The HTTP side: routes and API-key checks. Parses the request, calls handlers.py, returns JSON."""
import hmac
import os
from functools import wraps

from dotenv import load_dotenv
from flask import Blueprint, jsonify, render_template, request

import handlers

load_dotenv()

bp = Blueprint("api", __name__)

# Keys staan in een .env
API_KEYS = {
    "admin": os.getenv("ADMIN_API_KEY"),
    "user": os.getenv("USER_API_KEY"),
}
ROLE_LEVEL = {"user": 1, "admin": 2}


# ---- API keys ---------------------------------------------------------------
def role_for_key(key):
    """Return the role belonging to this key, or None. Constant-time compare."""
    found = None
    for role, secret in API_KEYS.items():
        if not secret:
            continue
        if hmac.compare_digest(key.encode(), secret.encode()):
            found = role
    return found


def require_role(minimum):
    """Decorator: request needs a valid 'X-API-Key' header with at least this role."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            key = request.headers.get("X-API-Key", "")
            role = role_for_key(key) if key else None
            if role is None:
                return jsonify(error="Missing or invalid API key"), 401
            if ROLE_LEVEL[role] < ROLE_LEVEL[minimum]:
                return jsonify(error="Admin key required"), 403
            request.role = role
            return view(*args, **kwargs)
        return wrapper
    return decorator


@bp.errorhandler(handlers.ApiError)
def handle_api_error(err):
    return jsonify(error=err.message), err.status


# ---- Routes -----------------------------------------------------------------
@bp.route("/")
def home():
    return render_template("index.html")


@bp.route("/api/status")
def status():
    return jsonify(handlers.get_status())


@bp.route("/api/brew", methods=["POST"])
@require_role("user")
def brew():
    return jsonify(handlers.brew_coffee(request.get_json(force=True)))


@bp.route("/api/stats")
@require_role("user")
def stats():
    return jsonify(handlers.get_stats(request.args.get("period", "day")))


@bp.route("/api/relay", methods=["POST"])
@require_role("admin")
def relay():
    return jsonify(handlers.set_relay(request.get_json(force=True)))


@bp.route("/api/servo", methods=["POST"])
@require_role("admin")
def servo():
    return jsonify(handlers.set_servo(request.get_json(force=True)))
