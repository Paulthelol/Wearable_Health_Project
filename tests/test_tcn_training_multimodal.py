import unittest

import numpy as np
import pandas as pd

from utils.tcn_training_multimodal import (
    CHANNELS,
    build_windows,
    prepare_patient_frame,
    scale_windows,
)


def sample_frame():
    return pd.DataFrame(
        {
            "timestamp": pd.to_datetime(
                [
                    "2020-01-01 00:00",
                    "2020-01-01 00:05",
                    "2020-01-01 00:07",
                    "2020-01-01 00:10",
                    "2020-01-01 00:38",
                    "2020-01-01 00:42",
                ]
            ),
            "glucose": [100, 105, np.nan, 110, 125, 130],
            "heart_rate": [70, np.nan, np.nan, 80, 90, 90],
            "steps": [1, 2, np.nan, 3, 4, 5],
            "calories": [2, 2, np.nan, 2, 2, 2],
            "rapid_insulin": [np.nan, np.nan, 2, 1, 10, np.nan],
            "long_insulin": [np.nan] * 6,
            "carbs_grams": [np.nan, np.nan, 0, np.nan, np.nan, np.nan],
            "carbs_portions": [np.nan] * 6,
        }
    )


class MultimodalTrainingTests(unittest.TestCase):
    def test_windows_skip_missing_targets_and_use_earlier_tied_target(self):
        frames = {f"{number}P": sample_frame() for number in range(1, 4)}
        dataset = build_windows(frames, history_length=3)
        self.assertEqual(len(dataset["y"]), 3)
        np.testing.assert_array_equal(dataset["y"], [125, 125, 125])
        self.assertEqual(dataset["skipped"], {"1P": 2, "2P": 2, "3P": 2})
        self.assertEqual(dataset["X"][0, -1, CHANNELS.index("rapid_insulin")], 3)
        self.assertEqual(dataset["X"][0, -1, CHANNELS.index("carbs_grams_recorded")], 1)

    def test_persistence_fallback_applies_only_to_missing_training_targets(self):
        frames = {f"{number}P": sample_frame() for number in range(1, 4)}
        dataset = build_windows(frames, history_length=3, missing_target="persistence")
        observed = dataset["observed_target"]
        train = dataset["masks"]["train"]
        fallback = train & ~observed

        self.assertEqual(int(fallback.sum()), 2)
        np.testing.assert_array_equal(dataset["y"][fallback], dataset["X"][fallback, -1, 0])
        np.testing.assert_array_equal(dataset["y"][observed], [125, 125, 125])
        self.assertTrue(observed[dataset["masks"]["validation"]].all())
        self.assertTrue(observed[dataset["masks"]["test"]].all())

    def test_explicit_patient_holdouts_keep_fallback_labels_in_training_only(self):
        frames = {f"{number}P": sample_frame() for number in range(1, 4)}
        dataset = build_windows(
            frames,
            history_length=3,
            missing_target="persistence",
            validation_patient="2P",
            test_patient="3P",
        )

        self.assertEqual(dataset["patients"]["train"], ["1P"])
        self.assertEqual(dataset["patients"]["validation"], ["2P"])
        self.assertEqual(dataset["patients"]["test"], ["3P"])
        fallback_train = dataset["masks"]["train"] & ~dataset["observed_target"]
        self.assertGreater(int(fallback_train.sum()), 0)
        for split in ("validation", "test"):
            mask = dataset["masks"][split]
            self.assertGreater(int(mask.sum()), 0)
            self.assertTrue(dataset["observed_target"][mask].all())

    def test_gap_does_not_carry_events_into_next_segment(self):
        frame = sample_frame()
        frame.loc[len(frame)] = [pd.Timestamp("2020-01-01 01:15"), np.nan, np.nan, np.nan, np.nan, 7, np.nan, np.nan, np.nan]
        frame.loc[len(frame)] = [pd.Timestamp("2020-01-01 01:20"), 140, 80, 1, 1, np.nan, np.nan, np.nan, np.nan]
        prepared = prepare_patient_frame(frame)
        self.assertNotEqual(prepared.iloc[-1]["segment"], prepared.iloc[-2]["segment"])
        self.assertEqual(prepared.iloc[-1]["rapid_insulin"], 0)
        self.assertEqual(prepared.iloc[-1]["rapid_insulin_recorded"], 0)

    def test_training_median_and_scaler_exclude_validation_and_test(self):
        frames = {f"{number}P": sample_frame() for number in range(1, 4)}
        dataset = build_windows(frames, history_length=3)
        X = dataset["X"]
        train_mask = dataset["masks"]["train"]
        heart_index = CHANNELS.index("heart_rate")
        X[~train_mask, :, heart_index] = 10000
        scaled, preprocessing = scale_windows(X, train_mask)
        self.assertEqual(preprocessing["sensor_fill"]["heart_rate"], 75)
        self.assertAlmostEqual(preprocessing["scaler"].mean_[heart_index], 75)
        self.assertTrue(np.isfinite(scaled).all())
        self.assertEqual(scaled[train_mask][0, 1, CHANNELS.index("heart_rate_recorded")], 0)

    def test_negative_event_is_rejected(self):
        frame = sample_frame()
        frame.loc[2, "rapid_insulin"] = -1
        with self.assertRaisesRegex(ValueError, "negative"):
            prepare_patient_frame(frame)


if __name__ == "__main__":
    unittest.main()
