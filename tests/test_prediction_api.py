import math
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

import api.main as backend
from api.data.data import DataManager
from api.prediction import GlucosePredictor, MODEL_NAME


PATIENT_ID = "HUPA0001P"
PREDICTION_PATH = f"/v1/patients/{PATIENT_ID}/prediction"
START = datetime(2018, 6, 25, 8)


def readings(count=12):
    return pd.DataFrame({
        "time": [START + timedelta(minutes=15 * index) for index in range(count)],
        "glucose": [100 + index for index in range(count)],
    })


class PredictionTests(unittest.TestCase):
    def setUp(self):
        self.manager = DataManager()
        self.enterContext(patch.object(backend, "data_manager", self.manager))
        self.enterContext(patch.object(backend, "glucose_predictor", None))
        self.enterContext(patch.object(self.manager, "populate"))
        self.enterContext(patch.object(self.manager, "fetch_live_data"))
        self.predictor = Mock(history_length=12, horizon_minutes=30)
        self.predictor.predict.return_value = 124.7
        self.loader = self.enterContext(patch.object(backend, "GlucosePredictor", return_value=self.predictor))

    def test_forecasts_from_exactly_twelve_readings_with_a_thirty_minute_gap(self):
        history = readings()
        history.loc[1:, "time"] += timedelta(minutes=15)
        self.manager.get_or_create_monitor(PATIENT_ID).add(history)

        with TestClient(backend.app) as client:
            response = client.get(PREDICTION_PATH)

        based_on = history["time"].iloc[-1]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "patient_id": PATIENT_ID,
            "based_on_time": based_on.isoformat(),
            "prediction_time": (based_on + timedelta(minutes=30)).isoformat(),
            "horizon_minutes": 30,
            "predicted_glucose": 124.7,
            "model": MODEL_NAME,
        })
        np.testing.assert_array_equal(self.predictor.predict.call_args.args[0], history["glucose"])

    def test_gap_over_thirty_minutes_does_not_borrow_earlier_readings(self):
        history = readings()
        history.loc[11, "time"] += timedelta(minutes=16)
        self.manager.get_or_create_monitor(PATIENT_ID).add(history)

        with TestClient(backend.app) as client:
            self.assertEqual(client.get(PREDICTION_PATH).status_code, 409)
        self.predictor.predict.assert_not_called()

    def test_invalid_and_duplicate_rows_do_not_count_as_readings(self):
        history = readings(11)
        monitor = self.manager.get_or_create_monitor(PATIENT_ID)
        monitor.add(history)
        extras = pd.DataFrame({
            "time": [history["time"].iloc[-1], "bad time", START + timedelta(hours=3), START + timedelta(hours=3)],
            "glucose": [999, 100, np.nan, np.inf],
        })
        dirty_history = pd.concat([history, extras], ignore_index=True)

        with TestClient(backend.app) as client, patch.object(monitor, "get_history", return_value=dirty_history):
            self.assertEqual(client.get(PREDICTION_PATH).status_code, 409)
            self.predictor.predict.assert_not_called()

            valid_reading = pd.DataFrame({"time": [START + timedelta(minutes=165)], "glucose": [111]})
            dirty_history = pd.concat([dirty_history, valid_reading], ignore_index=True)
            with patch.object(monitor, "get_history", return_value=dirty_history):
                self.assertEqual(client.get(PREDICTION_PATH).status_code, 200)
            np.testing.assert_array_equal(self.predictor.predict.call_args.args[0], np.arange(100, 112))

    def test_forecast_advances_only_after_the_queued_reading_is_accepted(self):
        history = readings()
        new_reading = readings(13).tail(1)
        monitor = self.manager.get_or_create_monitor(PATIENT_ID)
        monitor.add(history)
        self.manager.live_data[PATIENT_ID] = new_reading
        before = monitor.get_history()

        with TestClient(backend.app) as client:
            first = client.get(PREDICTION_PATH)
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.json()["based_on_time"], history["time"].iloc[-1].isoformat())
            pd.testing.assert_frame_equal(monitor.get_history(), before)

            reading = new_reading.iloc[0]
            body = {
                "time": reading["time"].isoformat(),
                "glucose": float(reading["glucose"]),
                "rapid_insulin": 0,
                "meal_insulin": 0,
                "correction_insulin": 0,
                "carbs_grams": 0,
                "carbs_portions": 0,
            }
            posted = client.post(f"/v1/patients/{PATIENT_ID}/readings", json=body)
            self.assertEqual(posted.status_code, 200)
            after = monitor.get_history()
            second = client.get(PREDICTION_PATH)
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.json()["based_on_time"], reading["time"].isoformat())
            self.assertEqual(second.json()["prediction_time"], (reading["time"] + timedelta(minutes=30)).isoformat())
            pd.testing.assert_frame_equal(monitor.get_history(), after)

        self.loader.assert_called_once()
        np.testing.assert_array_equal(self.predictor.predict.call_args.args[0], np.arange(101, 113))

    def test_unknown_patient_and_empty_monitor(self):
        with TestClient(backend.app) as client:
            self.assertEqual(client.get(PREDICTION_PATH).status_code, 404)
            self.manager.get_or_create_monitor(PATIENT_ID)
            self.assertEqual(client.get(PREDICTION_PATH).status_code, 409)

    def test_model_load_failure_does_not_prevent_retrieving_history(self):
        self.loader.side_effect = FileNotFoundError("Missing model weights")
        self.manager.get_or_create_monitor(PATIENT_ID).add(readings())

        with TestClient(backend.app) as client:
            self.assertEqual(client.get(PREDICTION_PATH).status_code, 503)
            self.assertEqual(client.get(f"/v1/patients/{PATIENT_ID}/history").status_code, 200)

    def test_committed_cpu_model_returns_a_finite_prediction(self):
        self.loader.side_effect = GlucosePredictor
        self.manager.get_or_create_monitor(PATIENT_ID).add(readings())

        with TestClient(backend.app) as client:
            response = client.get(PREDICTION_PATH)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(math.isfinite(response.json()["predicted_glucose"]))


if __name__ == "__main__":
    unittest.main()
