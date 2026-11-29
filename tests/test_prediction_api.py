import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.security import get_current_user
from app.routers import prediction_router


APPROVED_FEATURES = {
    "vendorSimilarity": 1.0,
    "invoiceNumberSimilarity": 0.75,
    "exactAmountMatch": True,
    "amountDifference": Decimal("0.00"),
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


def model_result(name: str, prediction: int, probabilities: dict[str, float]):
    artifact = (
        "duplicate_payment_logistic_regression.joblib"
        if name == "Logistic Regression"
        else "duplicate_payment_random_forest.joblib"
    )
    return {
        "model_name": name,
        "predicted_class": prediction,
        "label": "Duplicate" if prediction == 1 else "Not Duplicate",
        "class_probability_estimates": probabilities,
        "probability_warning": "Preliminary and not calibrated.",
        "model_metadata": {
            "artifact_name": artifact,
            "feature_count": 13,
            "feature_names": list(APPROVED_FEATURES),
            "feature_contract_valid": True,
            "classes": [0, 1],
        },
    }


def prediction_response():
    return {
        "first_allocation_id": 101,
        "second_allocation_id": 202,
        "features": dict(APPROVED_FEATURES),
        "missing_feature_inputs": {
            "paymentTermsSimilarity": ["paymentTerms"],
        },
        "logistic_regression": model_result(
            "Logistic Regression",
            1,
            {"0": 0.25, "1": 0.75},
        ),
        "random_forest": model_result(
            "Random Forest",
            0,
            {"0": 0.6, "1": 0.4},
        ),
    }


class DuplicatePaymentPredictionApiTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(prediction_router.router)
        self.db = object()

        def override_get_db():
            yield self.db

        self.app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.user = SimpleNamespace(id=7, email="prediction@example.test")
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self):
        self.client.close()

    def authenticate(self):
        self.app.dependency_overrides[get_current_user] = lambda: self.user

    def post_valid(self):
        return self.client.post(
            "/api/predictions/duplicate-payment",
            headers=self.headers,
            json={
                "first_allocation_id": 101,
                "second_allocation_id": 202,
            },
        )

    def assert_service_error_preserved(
        self,
        status_code: int,
        detail,
    ) -> None:
        self.authenticate()
        error = HTTPException(status_code=status_code, detail=detail)
        with patch(
            "app.routers.prediction_router.predict_duplicate_payment",
            side_effect=error,
        ):
            response = self.post_valid()

        self.assertEqual(response.status_code, status_code)
        self.assertEqual(response.json()["detail"], detail)

    def test_authenticated_request_returns_both_model_outputs(self):
        self.authenticate()
        with patch(
            "app.routers.prediction_router.predict_duplicate_payment",
            return_value=prediction_response(),
        ) as service:
            response = self.post_valid()

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["first_allocation_id"], 101)
        self.assertEqual(body["second_allocation_id"], 202)
        self.assertEqual(len(body["features"]), 13)
        self.assertIn("logistic_regression", body)
        self.assertIn("random_forest", body)
        self.assertEqual(
            body["logistic_regression"]["class_probability_estimates"],
            {"0": 0.25, "1": 0.75},
        )
        self.assertIn("missing_feature_inputs", body)
        service.assert_called_once_with(self.db, 101, 202)

    def test_missing_authentication_token_is_rejected(self):
        response = self.client.post(
            "/api/predictions/duplicate-payment",
            json={
                "first_allocation_id": 101,
                "second_allocation_id": 202,
            },
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers.get("www-authenticate"), "Bearer")

    def test_invalid_allocation_ids_are_rejected(self):
        self.authenticate()
        for payload in (
            {"first_allocation_id": 0, "second_allocation_id": 2},
            {"first_allocation_id": 1, "second_allocation_id": -2},
            {"first_allocation_id": "not-an-integer", "second_allocation_id": 2},
        ):
            with self.subTest(payload=payload), patch(
                "app.routers.prediction_router.predict_duplicate_payment"
            ) as service:
                response = self.client.post(
                    "/api/predictions/duplicate-payment",
                    headers=self.headers,
                    json=payload,
                )
                self.assertEqual(response.status_code, 422)
                service.assert_not_called()

    def test_identical_allocation_ids_are_rejected(self):
        self.authenticate()
        with patch(
            "app.routers.prediction_router.predict_duplicate_payment"
        ) as service:
            response = self.client.post(
                "/api/predictions/duplicate-payment",
                headers=self.headers,
                json={
                    "first_allocation_id": 101,
                    "second_allocation_id": 101,
                },
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("different", str(response.json()["detail"]))
        service.assert_not_called()

    def test_allocation_not_found_error_is_preserved(self):
        self.assert_service_error_preserved(
            404,
            {
                "message": "One or more payment allocations were not found.",
                "missing_allocation_ids": [101],
            },
        )

    def test_ineligible_allocation_error_is_preserved(self):
        self.assert_service_error_preserved(
            400,
            {
                "message": "Payment allocation pair is not eligible for feature generation.",
                "errors": [],
            },
        )

    def test_model_loading_error_is_preserved(self):
        self.assert_service_error_preserved(
            503,
            {"message": "ML model artifact is unavailable."},
        )

    def test_prediction_service_error_is_preserved(self):
        self.assert_service_error_preserved(
            500,
            {"message": "ML model prediction failed."},
        )

    def test_route_is_registered_with_exact_method_and_path(self):
        matching = [
            route
            for route in self.app.routes
            if route.path == "/api/predictions/duplicate-payment"
        ]

        self.assertEqual(len(matching), 1)
        self.assertIn("POST", matching[0].methods)

    def test_openapi_documents_prediction_endpoint(self):
        response = self.client.get("/openapi.json")

        self.assertEqual(response.status_code, 200)
        operation = response.json()["paths"][
            "/api/predictions/duplicate-payment"
        ]["post"]
        self.assertEqual(operation["operationId"], "predict_duplicate_payment_endpoint_api_predictions_duplicate_payment_post")
        self.assertEqual(operation["responses"]["200"]["description"], "Successful Response")


if __name__ == "__main__":
    unittest.main()
