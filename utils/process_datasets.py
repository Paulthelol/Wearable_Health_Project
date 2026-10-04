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
    Calculates a rolling line-of-best-fit trend over a fixed window..
    Smoothes out CGM sensor noise to isolate the true directional velocity.
    """
    # 1. Convert to a raw numbers array and fix missing data
    y = series.ffill().values
    n = window_size
    
    # 2. Set up the baseline time steps (e.g., [0, 1, 2])
    x = np.arange(n)
    x_mean = x.mean()
    
    # 3. Calculate the variance denominator for the line formula
    denom = np.sum((x - x_mean) ** 2)
    
    # 4. Turn the standard slope math into a tiny array of weights (the kernel)
    kernel = (x - x_mean) / denom
    
    # 5. Reverse the weights to match how the sliding math moves forward in time
    kernel_reversed = kernel[::-1]
    
    # 6. Slide the weights across the whole data array at maximum speed
    slopes = np.convolve(y, kernel_reversed, mode='valid')
    
    # 7. Fill the first few empty slots with NaNs so the lengths align perfectly
    padding = np.full(n - 1, np.nan)
    return np.concatenate([padding, slopes])


def process_dataframe(df):
    """
    Processes existing features into physiological velocities,
    and engineers multi-horizon machine learning labels.
    """
    df['time'] = pd.to_datetime(df['time'])
    df = df.sort_values('time').reset_index(drop=True)
    
    # 1. Map continuous physiological kinetic columns using the unified solver
    # Carbohydrates: 2.5-hour (150 min) digestion duration, 40-minute absorption peak
    df['COB'] = calculate_physiological_curves(
        df['carb_input'], duration_minutes=150, peak_minutes=40
    )
    # Rapid-Acting Insulin: 5-hour (300 min) duration, 1-hour (75 min) peak action
    df['IOB'] = calculate_physiological_curves(
        df['bolus_volume_delivered'], duration_minutes=300, peak_minutes=75
    )
    
    # 2. ADVANCED GLUCOSE VELOCITY (Robust Linear Slopes)
    #   3 steps = 15 mins, 6 steps = 30 mins. 
    #   This measures true velocity (mg/dL per 5-minute interval) smoothed over time.
    df['GV_15m'] = calculate_rolling_slope(df['glucose'], window_size=3)
    df['GV_30m'] = calculate_rolling_slope(df['glucose'], window_size=6)
    #   Glucose Acceleration (Rate of change of velocity)
    df['GA_5m'] = df['glucose_velocity_15m'].diff(1)
    df['GA_30m'] = df['glucose_velocity_15m'] - df['glucose_velocity_30m']
    
    # 3. MACHINE LEARNING TARGETS (Look-Ahead Labels)
    #   Shifting by a negative number looks forward into the future.
    #   12 steps * 5 mins = 60 mins ahead. 24 steps * 5 mins = 120 mins ahead.
    df['glucose_1h'] = df['glucose'].shift(-12)
    df['glucose_2h'] = df['glucose'].shift(-24)
    
    # 4. Clean Edge Anomalies
    #   Drop rows that don't have enough history for velocity, or enough future for labels
    df = df.dropna(subset=['GV_30m','glucose_2h']).reset_index(drop=True)
    
    return df


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    files = sorted(INPUT_DIR.glob("*.csv"))
    if not files:
        print(f"No CSV files found in '{INPUT_DIR}'.")
        return
    
    for path in files:
        print(path.name)
        try:
            df = pd.read_csv(path, sep=SEPARATOR)

            # Apply transformations safely in isolation
            df_processed = process_dataframe(df)
            
            df_processed.to_csv(OUTPUT_DIR / path.name, sep=SEPARATOR, index=False)
            print(f"  processed: {len(df)} rows, dropped: {len(df)-len(df_processed)} rows")
            
        except Exception as e:
            print(f"Failed to process file {path.name}. Error: {str(e)}")


if __name__ == "__main__":
    main()