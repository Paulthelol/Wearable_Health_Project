
-- Health time-series measurements collected at regular intervals.
-- CSV delimiter: semicolon (;)

CREATE TABLE IF NOT EXISTS patients (
    patient_id TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS health_data (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    patient_id TEXT NOT NULL REFERENCES patients(patient_id),
    
    time TIMESTAMP WITHOUT TIME ZONE NOT NULL,

    glucose NUMERIC(8, 3),
    calories NUMERIC(12, 6),
    heart_rate NUMERIC(10, 6),
    steps INTEGER,
    basal_rate NUMERIC(12, 8),
    bolus_volume_delivered NUMERIC(12, 6),
    carb_input NUMERIC(12, 6),

    CONSTRAINT health_data_steps_nonnegative
        CHECK (steps IS NULL OR steps >= 0),

    CONSTRAINT health_data_patient_time_unique
        UNIQUE (patient_id, time)
);

-- Useful for chronological queries and time-window filtering.
CREATE INDEX IF NOT EXISTS idx_health_data_time
    ON health_data (time DESC);