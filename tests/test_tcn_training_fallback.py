import unittest

from utils.tcn_prepare_data import patient_split_for_tcn


class FallbackPatientSplitTests(unittest.TestCase):
    def test_explicit_holdouts_leave_other_patients_for_training(self):
        train, validation, test = patient_split_for_tcn(
            ["1P", "11P", "15P", "2P"],
            validation_patient="11P",
            test_patient="15P",
        )

        self.assertEqual(train, ["1P", "2P"])
        self.assertEqual(validation, ["11P"])
        self.assertEqual(test, ["15P"])

    def test_explicit_holdouts_must_be_distinct(self):
        with self.assertRaisesRegex(ValueError, "must be different"):
            patient_split_for_tcn(["11P"], validation_patient="11P", test_patient="11P")

    def test_explicit_holdouts_must_have_usable_data(self):
        with self.assertRaisesRegex(ValueError, "no usable data"):
            patient_split_for_tcn(["11P"], validation_patient="11P", test_patient="15P")


if __name__ == "__main__":
    unittest.main()
