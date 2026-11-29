import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd
from fastapi import HTTPException

from app.ml.model_loader import (
    EXPECTED_FEATURE_COUNT,
    clear_model_cache,
    get_duplicate_payment_models,
    load_model_artifact,
    validate_model_contract,
)
from app.services.duplicate_payment_prediction_service import (
    PROBABILITY_WARNING,
    predict_duplicate_payment,
)
from app.services.production_pair_feature_adapter import APPROVED_FEATURE_NAMES


VALID_FEATURES = {
    "vendorSimilarity": 1.0,
    "invoiceNumberSimilarity": 0.75,
    "exactAmountMatch": True,
    "amountDifference": 0,
    "amountSimilarity": 1.0,
    "dateDifferenceDays": 2,
    "currencyMatch": True,
    "paymentTermsSimilarity": None,
    "paidAmountMatch": False,
    "paidAmountSimilarity": 0.8,
    "paymentReferenceSimilarity": 0.9,
    "samePaymentRun": True,
    "partialPaymentRatio": 0.5,
}


def adapter_result(**overrides):
    values = {
        "first_allocation_id": 11,
        "second_allocation_id": 22,
        "feature_names": list(APPROVED_FEATURE_NAMES),
        "features": dict(VALID_FEATURES),
        "missing_feature_inputs": {
            "paymentTermsSimilarity": ("paymentTerms",),
        },
    }
    values.update(overrides)
    return values


def loaded_model(model, name="model.joblib", classes=(0, 1)):
    return {
        "model": model,
        "metadata": {
            "artifact_name": name,
            "feature_count": 13,
            "feature_names": list(APPROVED_FEATURE_NAMES),
            "feature_contract_valid": True,
            "classes": list(classes),
        },
    }


class RecordingModel:
    def __init__(
        self,
        *,
        classes=(0, 1),
        prediction=1,
        probabilities=(0.25, 0.75),
        fail=False,
    ):
        self.classes_ = list(classes)
        self.prediction = prediction
        self.probabilities = probabilities
        self.fail = fail
        self.predict_frames = []
        self.proba_frames = []

    def predict(self, frame):
        self.predict_frames.append(frame.copy(deep=True))
        if self.fail:
            raise RuntimeError("prediction failure")
        return [self.prediction]

    def predict_proba(self, frame):
        self.proba_frames.append(frame.copy(deep=True))
        if self.fail:
            raise RuntimeError("prediction failure")
        return [list(self.probabilities)]


class DuplicatePaymentModelLoaderTests(unittest.TestCase):
    def tearDown(self):
        clear_model_cache()

    def test_both_real_model_artifacts_load_successfully_and_are_cached(self):
        first = get_duplicate_payment_models()
        second = get_duplicate_payment_models()

        self.assertEqual(set(first), {"logistic_regression", "random_forest"})
        for key in first:
            self.assertIs(first[key]["model"], second[key]["model"])
            self.assertEqual(first[key]["metadata"]["feature_count"], 13)
            self.assertTrue(first[key]["metadata"]["feature_contract_valid"])

    def test_missing_model_artifact_is_handled(self):
        missing = Path(tempfile.gettempdir()) / "missing-payment-model.joblib"
        if missing.exists():
            missing.unlink()

        with self.assertRaises(HTTPException) as error:
            load_model_artifact(str(missing), missing.name)

        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(
            error.exception.detail["message"],
            "ML model artifact is unavailable.",
        )

    def test_corrupted_model_artifact_is_handled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "corrupted.joblib"
            path.write_bytes(b"not a valid joblib artifact")

            with self.assertRaises(HTTPException) as error:
                load_model_artifact(str(path), path.name)

        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(
            error.exception.detail["message"],
            "ML model artifact could not be loaded.",
        )

    def test_feature_count_is_validated(self):
        model = SimpleNamespace(
            n_features_in_=EXPECTED_FEATURE_COUNT - 1,
            feature_names_in_=APPROVED_FEATURE_NAMES,
            classes_=[0, 1],
            predict=Mock(),
            predict_proba=Mock(),
        )

        with self.assertRaises(HTTPException) as error:
            validate_model_contract(model, "invalid-count.joblib")

        self.assertIn("feature contract", error.exception.detail["message"])
        self.assertEqual(error.exception.detail["expected_feature_count"], 13)

    def test_feature_names_and_order_are_validated(self):
        wrong_order = list(APPROVED_FEATURE_NAMES)
        wrong_order[0], wrong_order[1] = wrong_order[1], wrong_order[0]
        model = SimpleNamespace(
            n_features_in_=13,
            feature_names_in_=wrong_order,
            classes_=[0, 1],
            predict=Mock(),
            predict_proba=Mock(),
        )

        with self.assertRaises(HTTPException) as error:
            validate_model_contract(model, "invalid-order.joblib")

        self.assertEqual(
            error.exception.detail["expected_feature_names"],
            list(APPROVED_FEATURE_NAMES),
        )
        self.assertIn("order", error.exception.detail["message"])


class DuplicatePaymentPredictionServiceTests(unittest.TestCase):
    def setUp(self):
        self.logistic = RecordingModel(
            classes=[1, 0],
            prediction=1,
            probabilities=(0.8, 0.2),
        )
        self.forest = RecordingModel(
            classes=[0, 1],
            prediction=0,
            probabilities=(0.55, 0.45),
        )
        self.models = {
            "logistic_regression": loaded_model(
                self.logistic,
                "duplicate_payment_logistic_regression.joblib",
                (1, 0),
            ),
            "random_forest": loaded_model(
                self.forest,
                "duplicate_payment_random_forest.joblib",
                (0, 1),
            ),
        }

    def predict(self, features=None):
        source = adapter_result(features=features or dict(VALID_FEATURES))
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            return_value=self.models,
        ), patch(
            "app.services.duplicate_payment_prediction_service.generate_production_pair_features",
            return_value=source,
        ):
            return predict_duplicate_payment(object(), 11, 22)

    def test_invalid_feature_types_and_nonfinite_values_are_rejected(self):
        for name, value in (("vendorSimilarity", "0.5"), ("amountDifference", float("inf")),
                            ("samePaymentRun", 1), ("paidAmountSimilarity", float("nan"))):
            features = dict(VALID_FEATURES)
            features[name] = value
            with self.subTest(name=name), self.assertRaises(HTTPException) as error:
                self.predict(features)
            self.assertEqual(error.exception.status_code, 500)
            self.assertEqual(error.exception.detail["feature_name"], name)
        self.assertEqual(self.logistic.predict_frames, [])
        self.assertEqual(self.forest.predict_frames, [])

    def test_valid_allocation_pair_returns_independent_model_results(self):
        result = self.predict()

        self.assertEqual(result["first_allocation_id"], 11)
        self.assertEqual(result["second_allocation_id"], 22)
        self.assertEqual(
            result["logistic_regression"]["model_name"],
            "Logistic Regression",
        )
        self.assertEqual(
            result["random_forest"]["model_name"],
            "Random Forest",
        )
        self.assertEqual(result["logistic_regression"]["label"], "Duplicate")
        self.assertEqual(result["random_forest"]["label"], "Not Duplicate")
        self.assertEqual(
            result["features"],
            VALID_FEATURES,
        )

    def test_both_models_receive_same_ordered_thirteen_feature_input(self):
        self.predict()

        expected_columns = list(APPROVED_FEATURE_NAMES)
        logistic_frame = self.logistic.predict_frames[0]
        forest_frame = self.forest.predict_frames[0]
        self.assertEqual(list(logistic_frame.columns), expected_columns)
        self.assertEqual(list(forest_frame.columns), expected_columns)
        pd.testing.assert_frame_equal(logistic_frame, forest_frame)
        pd.testing.assert_frame_equal(logistic_frame, self.logistic.proba_frames[0])
        pd.testing.assert_frame_equal(forest_frame, self.forest.proba_frames[0])

    def test_class_labels_use_each_models_actual_classes_order(self):
        result = self.predict()

        self.assertEqual(
            result["logistic_regression"]["class_probability_estimates"],
            {"1": 0.8, "0": 0.2},
        )
        self.assertEqual(
            result["random_forest"]["class_probability_estimates"],
            {"0": 0.55, "1": 0.45},
        )
        self.assertEqual(
            result["logistic_regression"]["predicted_class"],
            1,
        )
        self.assertEqual(
            result["random_forest"]["predicted_class"],
            0,
        )

    def test_preliminary_probability_warning_is_returned(self):
        result = self.predict()

        self.assertIn(
            "not calibrated",
            result["logistic_regression"]["probability_warning"],
        )
        self.assertEqual(
            result["random_forest"]["probability_warning"],
            PROBABILITY_WARNING,
        )

    def test_missing_allocation_error_is_preserved(self):
        adapter_error = HTTPException(
            status_code=404,
            detail={"message": "One or more allocations were not found."},
        )
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            return_value=self.models,
        ), patch(
            "app.services.duplicate_payment_prediction_service.generate_production_pair_features",
            side_effect=adapter_error,
        ):
            with self.assertRaises(HTTPException) as error:
                predict_duplicate_payment(object(), 999, 22)

        self.assertEqual(error.exception.status_code, 404)

    def test_ineligible_allocation_error_is_preserved(self):
        adapter_error = HTTPException(
            status_code=400,
            detail={"message": "Payment allocation pair is not eligible."},
        )
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            return_value=self.models,
        ), patch(
            "app.services.duplicate_payment_prediction_service.generate_production_pair_features",
            side_effect=adapter_error,
        ):
            with self.assertRaises(HTTPException) as error:
                predict_duplicate_payment(object(), 11, 22)

        self.assertEqual(error.exception.status_code, 400)

    def test_feature_adapter_validation_error_is_preserved(self):
        adapter_error = HTTPException(status_code=422, detail="invalid adapter input")
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            return_value=self.models,
        ), patch(
            "app.services.duplicate_payment_prediction_service.generate_production_pair_features",
            side_effect=adapter_error,
        ):
            with self.assertRaises(HTTPException) as error:
                predict_duplicate_payment(object(), 11, 22)

        self.assertIs(error.exception, adapter_error)

    def test_model_prediction_errors_are_structured(self):
        self.logistic.fail = True

        with self.assertRaises(HTTPException) as error:
            self.predict()

        self.assertEqual(error.exception.status_code, 500)
        self.assertEqual(
            error.exception.detail["message"],
            "ML model prediction failed.",
        )

    def test_unmapped_model_output_classes_are_rejected(self):
        self.logistic.classes_ = [2, 3]
        self.logistic.prediction = 2

        with self.assertRaises(HTTPException) as error:
            self.predict()

        self.assertEqual(error.exception.status_code, 500)
        self.assertEqual(
            error.exception.detail["message"],
            "ML model returned an unmapped class label.",
        )

    def test_missing_feature_values_are_accepted_by_real_model_imputers(self):
        clear_model_cache()
        features = dict(VALID_FEATURES)
        features["paymentTermsSimilarity"] = None
        features["paymentReferenceSimilarity"] = None
        features["samePaymentRun"] = None
        with patch(
            "app.services.duplicate_payment_prediction_service.generate_production_pair_features",
            return_value=adapter_result(features=features),
        ):
            result = predict_duplicate_payment(object(), 11, 22)

        self.assertIn(
            result["logistic_regression"]["label"],
            {"Duplicate", "Not Duplicate"},
        )
        self.assertIn(
            result["random_forest"]["label"],
            {"Duplicate", "Not Duplicate"},
        )

    def test_adapter_feature_count_or_order_mismatch_is_rejected(self):
        wrong_names = list(APPROVED_FEATURE_NAMES)
        wrong_names[0], wrong_names[1] = wrong_names[1], wrong_names[0]
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            return_value=self.models,
        ), patch(
            "app.services.duplicate_payment_prediction_service.generate_production_pair_features",
            return_value=adapter_result(feature_names=wrong_names),
        ):
            with self.assertRaises(HTTPException) as error:
                predict_duplicate_payment(object(), 11, 22)

        self.assertEqual(error.exception.status_code, 500)


if __name__ == "__main__":
    unittest.main()
