import argparse
from pathlib import Path

import numpy as np
import pandas as pd

# ---- Configuration ---------------------------------------------------------
INPUT_DIR = Path("datasets/initialData")
OUTPUT_DIR = Path("datasets/processedData")
SEPARATOR = ";"
# ----------------------------------------------------------------------------


def calculate_physiological_curves(input_series, duration_minutes, peak_minutes, step_minutes=5):
    """
    A unified mathematical solver for both Insulin-on-Board (IOB) and Carbs-on-Board (COB).
    Builds the standard bi-exponential activity curve used in open-source Automated
    Insulin Delivery (AID) implementations, then numerically integrates it into a
    "fraction remaining" curve (1.0 at t=0, decaying monotonically to 0.0 at t=duration_minutes).
    """
    if not (0 < peak_minutes < duration_minutes / 2):
        raise ValueError("peak_minutes must be between 0 and duration_minutes/2")

    # Calculate Tau (exponential time constant)
    tau = peak_minutes * (1.0 - peak_minutes / duration_minutes) / (1.0 - 2.0 * peak_minutes / duration_minutes)
    a = 2.0 * tau / duration_minutes
    S = 1.0 / (1.0 - a + (1.0 + a) * np.exp(-duration_minutes / tau))

    total_steps = int(duration_minutes / step_minutes) + 1
    t = np.arange(total_steps) * step_minutes

    # Bell-shaped activity rate, normalized so its integral over [0, duration] = 1
    activity = np.zeros(total_steps)
    interior = (t > 0) & (t < duration_minutes)
    activity[interior] = (
        (S / tau**2) * t[interior] * (1 - t[interior] / duration_minutes)
        * np.exp(-t[interior] / tau)
    )

    # Fraction remaining = 1 - cumulative activity used so far (trapezoidal integration)
    used = np.concatenate([[0.0], np.cumsum((activity[:-1] + activity[1:]) / 2 * step_minutes)])
    curve = np.clip(1.0 - used, 0.0, 1.0)
    curve[-1] = 0.0

    # CRUCIAL: Vectorized convolution sweeps the decay forward in time.
    # The clean slice [:len(raw_inputs)] guarantees perfect row alignment.
    raw_inputs = input_series.fillna(0.0).values
    return np.convolve(raw_inputs, curve)[:len(raw_inputs)]


def calculate_rolling_slope(series, window_size):
    """
    Rolling ordinary-least-squares slope over a fixed trailing window.

    Implemented as a convolution with a precomputed OLS kernel instead of a
    per-window regression, since convolution is much faster at this dataset
    size. Missing values are forward-filled before the slope is computed.
    """
    y = series.ffill().to_numpy()

    x = np.arange(window_size)
    kernel = (x - x.mean()) / np.sum((x - x.mean()) ** 2)

    slopes = np.convolve(y, kernel[::-1], mode="valid")
    return np.concatenate([np.full(window_size - 1, np.nan), slopes])


def add_glucose_velocity(df, window_steps, gap_threshold_minutes, output_col):
    """
    Rolling glucose slope, masked to NaN across any real time gap bigger
    than gap_threshold_minutes (so a forward-filled slope across a dropout
    isn't reported as a real trend).
    """
    df[output_col] = calculate_rolling_slope(df['glucose'], window_size=window_steps)
    gap_minutes = df['time'].diff(periods=window_steps - 1).dt.total_seconds() / 60.0
    df.loc[gap_minutes > gap_threshold_minutes, output_col] = np.nan


def process_dataframe(df):
    """
    Adds physiological on-board curves, glucose velocity/acceleration
    features, and look-ahead glucose targets for model training.
    """
    df['time'] = pd.to_datetime(df['time'])
    df = df.sort_values('time').reset_index(drop=True)

    # On-board curves (unified bi-exponential decay solver)
    df['COB'] = calculate_physiological_curves(df['carb_input'], duration_minutes=150, peak_minutes=40)
    df['IOB'] = calculate_physiological_curves(df['bolus_volume_delivered'], duration_minutes=300, peak_minutes=75)

    # Glucose velocity (mg/dL per 5-min step), masked across real time gaps
    add_glucose_velocity(df, window_steps=3, gap_threshold_minutes=15, output_col='GV_15m')
    add_glucose_velocity(df, window_steps=6, gap_threshold_minutes=30, output_col='GV_30m')

    # Glucose acceleration (change in 15-min velocity, over the last 15 minutes)
    # NaNs from the masking above propagate through automatically
    df['GA_15m'] = df['GV_15m'].diff(periods=3)

    # Look-ahead labels for model training (60 min / 120 min ahead)
    df['glucose_1h'] = df['glucose'].shift(-12)
    df['glucose_2h'] = df['glucose'].shift(-24)

    # Drop rows without enough history for velocity or enough future for labels
    df = df.dropna(subset=['GA_15m', 'GV_30m', 'glucose_1h', 'glucose_2h']).reset_index(drop=True)

    return df


def main() -> None:
    parser = argparse.ArgumentParser(description="Add physiological features and glucose targets to datasets.")
    parser.add_argument("-i", "--input", type=Path, default=INPUT_DIR, help="Input CSV directory")
    parser.add_argument("-o", "--output", type=Path, default=OUTPUT_DIR, help="Processed CSV directory")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    files = sorted(args.input.glob("*.csv"))
    if not files:
        print(f"No CSV files found in '{args.input}'.")
        return
    
    for path in files:
        print(path.name)
        try:
            df = pd.read_csv(path, sep=SEPARATOR)

            # Apply transformations safely in isolation
            df_processed = process_dataframe(df)
            
            df_processed.to_csv(args.output / path.name, sep=SEPARATOR, index=False)
            print(f"  processed: {len(df)} rows, dropped: {len(df)-len(df_processed)} rows")
            
        except Exception as e:
            print(f"Failed to process file {path.name}. Error: {str(e)}")


if __name__ == "__main__":
    main()
