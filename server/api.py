"""The HTTP side: routes and token checks. Parses the request, calls handlers.py / auth.py, returns JSON."""
from functools import wraps

from flask import Blueprint, jsonify, render_template, request

import auth
import handlers
import prediction

bp = Blueprint("api", __name__)


# ---- Tokens -----------------------------------------------------------------
def bearer_token():
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def require_role(minimum):
    """Decorator: request needs 'Authorization: Bearer <token>' of a user with at least this role."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = auth.user_for_token(bearer_token())
            if user is None:
                return jsonify(error="Not logged in or session expired"), 401
            if auth.ROLE_LEVEL[user["role"]] < auth.ROLE_LEVEL[minimum]:
                return jsonify(error="Admin rights required"), 403
            request.user = user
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


@bp.route("/login")
def login_page():
    return render_template("login.html")


@bp.route("/api/login", methods=["POST"])
def login():
    return jsonify(auth.login(request.get_json(silent=True)))


@bp.route("/api/logout", methods=["POST"])
@require_role("user")
def logout():
    auth.logout(bearer_token())
    return jsonify(ok=True)


@bp.route("/api/me")
@require_role("user")
def me():
    return jsonify(request.user)


@bp.route("/api/status")
@require_role("user")
def status():
    return jsonify(handlers.get_status())


@bp.route("/api/machines/<machine_id>", methods=["PUT"])
@require_role("admin")
def rename_machine(machine_id):
    return jsonify(handlers.rename_machine(machine_id, request.get_json(silent=True)))


@bp.route("/api/brew", methods=["POST"])
@require_role("user")
def brew():
    return jsonify(handlers.brew_coffee(request.get_json(silent=True), request.user))


@bp.route("/api/stats")
@require_role("user")
def stats():
    return jsonify(handlers.get_stats(request.args.get("period", "day")))


@bp.route("/api/prediction")
@require_role("admin")
def next_order_prediction():
    return jsonify(prediction.get_prediction())


@bp.route("/api/relay", methods=["POST"])
@require_role("admin")
def relay():
    return jsonify(handlers.set_relay(request.get_json(silent=True)))


@bp.route("/api/servo", methods=["POST"])
@require_role("admin")
def servo():
    return jsonify(handlers.set_servo(request.get_json(silent=True)))
