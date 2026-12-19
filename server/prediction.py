"""Predicts when the next coffee request will come (admin only, see api.py).

Based on ai/main.py: a RandomForest learns 'seconds until the next request' from
the time of day, the order itself and the recent intervals between orders.
No Flask objects in here; errors are raised as ApiError."""
import threading
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from handlers import ApiError, get_db

MINIMUM_REQUESTS = 20
TEST_FRACTION = 0.2  # newest 20% of the orders is used to measure the error
FEATURES = [
    "hour",
    "minute",
    "day_of_week",
    "cups",
    "strength",
    "water_used",
    "interval",          # time since the order before this one
    "average_interval",  # average of the last 5 intervals
]

_cache = {"key": None, "result": None}
_lock = threading.Lock()


def _load_requests():
    with get_db() as conn:
        df = pd.read_sql_query(
            # Local time, so 'hour' matches the hour people actually order at
            "SELECT id, datetime(requested_at, 'localtime') AS requested_at, cups, strength, water_used "
            "FROM coffee_requests ORDER BY requested_at ASC, id ASC",
            conn,
        )
    df["requested_at"] = pd.to_datetime(df["requested_at"])
    return df


def _add_features(df):
    """One row per order, with only what is known at the moment of that order."""
    df = df.copy()
    df["hour"] = df["requested_at"].dt.hour
    df["minute"] = df["requested_at"].dt.minute
    df["day_of_week"] = df["requested_at"].dt.dayofweek
    df["interval"] = df["requested_at"].diff().dt.total_seconds()
    df["average_interval"] = df["interval"].rolling(window=5, min_periods=1).mean()
    # Target: seconds until the next order (empty for the newest order)
    df["target"] = df["requested_at"].shift(-1).sub(df["requested_at"]).dt.total_seconds()
    return df


def _new_model():
    return RandomForestRegressor(n_estimators=100, max_depth=5, random_state=42)


def _train(X, y):
    # Intervals range from seconds to a whole night: learning the log keeps the
    # long overnight gaps from dominating the model.
    model = _new_model()
    model.fit(X, np.log1p(y))
    return model


def _predict(model, X):
    return np.expm1(model.predict(X)).clip(min=0)


def _evaluate(train):
    """Train on the oldest orders, test on the newest ones (split on time, not random)."""
    split = int(len(train) * (1 - TEST_FRACTION))
    old, new = train.iloc[:split], train.iloc[split:]
    model = _train(old[FEATURES], old["target"])
    error = np.abs(_predict(model, new[FEATURES]) - new["target"])
    # Baseline: always guess the median interval. The model should beat this.
    baseline = np.abs(old["target"].median() - new["target"])
    return {
        "model_mae_s": round(float(error.median())),
        "baseline_mae_s": round(float(baseline.median())),
        "test_size": len(new),
    }


def _build():
    df = _add_features(_load_requests())
    train = df.dropna(subset=FEATURES + ["target"])
    if len(train) < MINIMUM_REQUESTS:
        raise ApiError(
            f"Te weinig data: {len(train)} bruikbare bestellingen, minstens {MINIMUM_REQUESTS} nodig",
            409,
        )

    model = _train(train[FEATURES], train["target"])
    last = df.iloc[-1]
    seconds = float(_predict(model, df[FEATURES].tail(1))[0])
    predicted_at = last["requested_at"] + timedelta(seconds=seconds)

    importances = sorted(
        zip(FEATURES, model.feature_importances_), key=lambda f: f[1], reverse=True
    )
    return {
        "predicted_at": predicted_at.strftime("%Y-%m-%d %H:%M:%S"),  # local time
        "predicted_interval_s": round(seconds),
        "last_request_at": last["requested_at"].strftime("%Y-%m-%d %H:%M:%S"),
        "median_interval_s": round(float(train["target"].median())),
        "training_size": len(train),
        "evaluation": _evaluate(train),
        "top_features": [{"name": n, "importance": round(float(i), 3)} for n, i in importances[:3]],
    }


def get_prediction():
    """Prediction for the next order. Retrains only when there are new orders."""
    with get_db() as conn:
        key = conn.execute("SELECT COUNT(*), MAX(id) FROM coffee_requests").fetchone()
    with _lock:
        if _cache["key"] != key:
            _cache["result"] = _build()
            _cache["key"] = key
        result = dict(_cache["result"])
    now = datetime.now()
    result["now"] = now.strftime("%Y-%m-%d %H:%M:%S")
    result["overdue"] = result["predicted_at"] < result["now"]
    return result
