
import sqlite3
import pandas as pd

from datetime import datetime, timedelta
from sklearn.ensemble import RandomForestRegressor


# ============================================================
# CONFIGURATION
# ============================================================

DATABASE = "../server/database.db"

MINIMUM_REQUESTS = 20

FEATURES = [
    "hour",
    "minute",
    "day_of_week",
    "cups",
    "strength",
    "water_used",
    "previous_interval",
    "average_interval"
]


# ============================================================
# DATABASE
# ============================================================

def get_coffee_data():

    conn = sqlite3.connect(DATABASE)

    df = pd.read_sql_query("""
        SELECT requested_at, cups, strength, water_used
        FROM coffee_requests
        ORDER BY requested_at ASC
    """, conn)

    conn.close()

    df["requested_at"] = pd.to_datetime(df["requested_at"])

    return df


# ============================================================
# FEATURE ENGINEERING
# ============================================================

def prepare_data(df):

    df = df.copy()

    # Time features
    df["hour"] = df["requested_at"].dt.hour
    df["minute"] = df["requested_at"].dt.minute
    df["day_of_week"] = df["requested_at"].dt.dayofweek

    # Time between consecutive requests
    df["interval"] = (
        df["requested_at"].diff().dt.total_seconds()
    )

    # Previous interval
    df["previous_interval"] = df["interval"].shift(1)

    # Average of previous intervals
    df["average_interval"] = (
        df["interval"]
        .shift(1)
        .rolling(window=5, min_periods=1)
        .mean()
    )

    # Target: time until next request
    df["target"] = (
        df["requested_at"].shift(-1) -
        df["requested_at"]
    ).dt.total_seconds()

    # Remove rows without sufficient historical information
    df = df.dropna()

    return df


# ============================================================
# MODEL TRAINING
# ============================================================

def train_model(df):

    if len(df) < MINIMUM_REQUESTS:
        print(
            f"Not enough data: {len(df)} requests. "
            f"Need at least {MINIMUM_REQUESTS}."
        )
        return None

    X = df[FEATURES]
    y = df["target"]

    model = RandomForestRegressor(
        n_estimators=100,
        max_depth=5,
        random_state=42
    )

    model.fit(X, y)

    print("Model trained successfully.")

    return model


# ============================================================
# PREDICTION
# ============================================================

def predict_next_request(model, df):

    if model is None:
        return None

    last = df.iloc[-1]

    # Build input from latest request
    now = datetime.now()

    previous_interval = last["interval"]

    average_interval = (
        df["interval"].tail(5).mean()
    )

    input_data = pd.DataFrame([{
        "hour": now.hour,
        "minute": now.minute,
        "day_of_week": now.weekday(),
        "cups": last["cups"],
        "strength": last["strength"],
        "water_used": last["water_used"],
        "previous_interval": previous_interval,
        "average_interval": average_interval
    }])

    # Predict seconds until next request
    predicted_seconds = model.predict(input_data)[0]

    predicted_seconds = max(0, predicted_seconds)

    predicted_time = now + timedelta(
        seconds=predicted_seconds
    )

    print("\n--- COFFEE PREDICTION ---")
    print(f"Predicted interval: {predicted_seconds / 60:.1f} minutes")
    print(f"Next request expected: {predicted_time.strftime('%H:%M:%S')}")

    return predicted_time


# ============================================================
# MAIN
# ============================================================

def main():

    df = get_coffee_data()

    if df.empty:
        print("No coffee requests found.")
        return

    print(f"Loaded {len(df)} coffee requests.")

    # Prepare training data
    training_data = prepare_data(df)

    # Train model
    model = train_model(training_data)

    if model is None:
        return

    # Predict next request
    predict_next_request(model, training_data)


if __name__ == "__main__":
    main()
