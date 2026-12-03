import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.database import Base, get_db
from app.core.security import get_current_user
from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation
from app.models.user import User
from app.routers import prediction_router
from app.services.duplicate_risk_dashboard_service import (
    evaluate_duplicate_risk,
    get_dashboard_candidates,
)
from app.services.production_pair_feature_adapter import APPROVED_FEATURE_NAMES


def prediction(logistic="Not Duplicate", forest="Not Duplicate"):
    def result(label):
        return {
            "predicted_class": 1 if label == "Duplicate" else 0,
            "label": label,
            "class_probability_estimates": {"0": 0.4, "1": 0.6},
        }
    return {
        "logistic_regression": result(logistic),
        "random_forest": result(forest),
        "missing_feature_inputs": {"samePaymentRun": ["paymentRunId"]},
    }


class DuplicateRiskDashboardTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        self.users = [
            User(name="First", email="first@example.test", passwordHash="hash"),
            User(name="Second", email="second@example.test", passwordHash="hash"),
        ]
        self.db.add_all(self.users)
        self.db.flush()
        self.invoice = self.add_invoice()
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def add_invoice(self, *, number="INV-1", vendor="Vendor"):
        invoice = Invoice(fileName="test.pdf", filePath="test.pdf")
        self.db.add(invoice)
        self.db.flush()
        self.db.add(ExtractedInvoiceData(
            invoiceId=invoice.id,
            invoiceNumber=number,
            vendorName=vendor,
            isReviewed=True,
            reviewedFieldsJson={"currency": "USD", "totalAmount": "1000.00"},
        ))
        self.db.flush()
        return invoice

    def add_payment(self, *, invoice=None, creator=None, payment_status=None,
                    payment_date=date(2020, 1, 1), voided=False):
        invoice = invoice or self.invoice
        payment = Payment(
            invoiceId=invoice.id,
            amount=Decimal("25.00"),
            currency="USD",
            idempotencyKey=f"test-{self.db.query(Payment).count()}",
            createdBy=(creator or self.users[0]).id,
            status=payment_status,
            paymentDate=payment_date,
        )
        if voided:
            payment.voidedAt = datetime(2020, 1, 2)
            payment.voidedBy = self.users[0].id
            payment.voidReason = "Incorrect"
        self.db.add(payment)
        self.db.flush()
        allocation = PaymentAllocation(
            paymentId=payment.id, invoiceId=invoice.id,
            allocatedAmount=payment.amount,
        )
        self.db.add(allocation)
        self.db.flush()
        return allocation

    def test_zero_and_one_do_not_call_prediction(self):
        with patch("app.services.duplicate_risk_dashboard_service.predict_duplicate_payment") as predict:
            self.assertEqual(evaluate_duplicate_risk(self.db, 10).eligible_payments, 0)
            self.add_payment()
            result = evaluate_duplicate_risk(self.db, 10)
            self.assertEqual((result.eligible_payments, result.evaluated_payment_pairs), (1, 0))
            self.assertEqual(result.pairs, [])
            predict.assert_not_called()

    def test_four_payments_produce_six_unique_pairs_including_same_invoice(self):
        allocations = [self.add_payment() for _ in range(3)]
        allocations.append(self.add_payment(invoice=self.add_invoice(), creator=self.users[1]))
        with patch(
            "app.services.duplicate_risk_dashboard_service.predict_duplicate_payment",
            return_value=prediction(),
        ) as predict:
            result = evaluate_duplicate_risk(self.db, 6)
        calls = [(call.args[1], call.args[2]) for call in predict.call_args_list]
        self.assertEqual(result.evaluated_payment_pairs, 6)
        self.assertEqual(result.eligible_payments, 4)
        self.assertEqual(result.potential_duplicate_pairs, 0)
        self.assertEqual(len(set(calls)), 6)
        self.assertTrue(all(first < second for first, second in calls))
        self.assertIn((allocations[0].id, allocations[1].id), calls)

    def test_voided_legacy_future_and_mismatched_allocations_are_excluded(self):
        valid = self.add_payment()
        self.add_payment(voided=True)
        self.add_payment(payment_status="failed")
        self.add_payment(payment_date=date.today() + timedelta(days=1))
        mismatch = self.add_payment()
        mismatch.invoiceId = self.add_invoice().id
        self.db.flush()
        candidates = get_dashboard_candidates(self.db, 10)
        self.assertEqual([item[0].id for item in candidates], [valid.id])

    def test_multiple_eligible_allocations_for_payment_are_rejected(self):
        allocation = self.add_payment()
        self.db.add(PaymentAllocation(
            paymentId=allocation.paymentId, invoiceId=allocation.invoiceId,
            allocatedAmount=Decimal("1.00"),
        ))
        self.db.flush()
        with self.assertRaises(HTTPException) as error:
            get_dashboard_candidates(self.db, 10)
        self.assertEqual(error.exception.detail["code"], "DUPLICATE_CHECK_INCONSISTENT_ALLOCATIONS")

    def test_model_agreement_and_disagreement(self):
        self.add_payment()
        self.add_payment(invoice=self.add_invoice(number=None, vendor=None))
        for logistic, forest, flagged in (
            ("Duplicate", "Duplicate", 1),
            ("Duplicate", "Not Duplicate", 1),
            ("Not Duplicate", "Duplicate", 1),
            ("Not Duplicate", "Not Duplicate", 0),
        ):
            with self.subTest(logistic=logistic, forest=forest), patch(
                "app.services.duplicate_risk_dashboard_service.predict_duplicate_payment",
                return_value=prediction(logistic, forest),
            ):
                result = evaluate_duplicate_risk(self.db, 1)
                self.assertEqual(result.evaluated_payment_pairs, 1)
                self.assertEqual(result.potential_duplicate_pairs, flagged)
                self.assertEqual(len(result.pairs), flagged)
                if flagged:
                    self.assertIsNone(result.pairs[0].second.invoice_number)
                    self.assertIsNone(result.pairs[0].second.vendor_name)
                    self.assertEqual(result.pairs[0].logistic_regression.label, logistic)
                    self.assertEqual(result.pairs[0].random_forest.label, forest)

    def test_pair_limit_rejects_before_prediction_and_reports_lower_bounds(self):
        for _ in range(3):
            self.add_payment()
        with patch("app.services.duplicate_risk_dashboard_service.predict_duplicate_payment") as predict:
            with self.assertRaises(HTTPException) as error:
                evaluate_duplicate_risk(self.db, 1)
        self.assertEqual(error.exception.detail["code"], "DUPLICATE_CHECK_LIMIT_EXCEEDED")
        self.assertEqual(error.exception.detail["minimum_required_pairs"], 3)
        self.assertNotIn("required_pairs", error.exception.detail)
        predict.assert_not_called()

    def test_provisional_limit_rejects_46_payments_before_prediction(self):
        for _ in range(46):
            self.add_payment()
        with patch("app.services.duplicate_risk_dashboard_service.predict_duplicate_payment") as predict:
            with self.assertRaises(HTTPException) as error:
                evaluate_duplicate_risk(self.db, 1000)
        self.assertEqual(error.exception.detail["minimum_eligible_payments"], 46)
        self.assertEqual(error.exception.detail["minimum_required_pairs"], 1035)
        predict.assert_not_called()

    def test_scan_limit_explicitly_rejects_ineligible_rows(self):
        for _ in range(5):
            self.add_payment(voided=True)
        with patch("app.services.duplicate_risk_dashboard_service.predict_duplicate_payment") as predict:
            with self.assertRaises(HTTPException) as error:
                evaluate_duplicate_risk(self.db, 1)
        self.assertEqual(error.exception.detail["code"], "DUPLICATE_CHECK_CANDIDATE_SCAN_LIMIT_EXCEEDED")
        predict.assert_not_called()

    def test_candidate_pagination_does_not_skip_later_eligible_payments(self):
        for _ in range(100):
            self.add_payment(voided=True)
        first = self.add_payment()
        second = self.add_payment()
        candidates = get_dashboard_candidates(self.db, 100)
        self.assertEqual([item[0].id for item in candidates], [first.id, second.id])

    def test_prediction_failure_does_not_return_partial_result(self):
        for _ in range(3):
            self.add_payment()
        with patch(
            "app.services.duplicate_risk_dashboard_service.predict_duplicate_payment",
            side_effect=[prediction("Duplicate"), HTTPException(status_code=503, detail="model unavailable")],
        ):
            with self.assertRaises(HTTPException) as error:
                evaluate_duplicate_risk(self.db, 3)
        self.assertEqual(error.exception.status_code, 503)

    def test_real_prediction_service_receives_the_approved_feature_contract(self):
        self.add_payment()
        self.add_payment(invoice=self.add_invoice())
        models = {}
        for key in ("logistic_regression", "random_forest"):
            model = Mock()
            model.classes_ = [0, 1]
            model.predict.return_value = [1]
            model.predict_proba.return_value = [[0.25, 0.75]]
            models[key] = {
                "model": model,
                "metadata": {
                    "artifact_name": f"{key}.joblib",
                    "feature_count": 13,
                    "feature_names": list(APPROVED_FEATURE_NAMES),
                    "feature_contract_valid": True,
                    "classes": [0, 1],
                },
            }
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            return_value=models,
        ):
            result = evaluate_duplicate_risk(self.db, 1)
        self.assertEqual(result.potential_duplicate_pairs, 1)
        for loaded in models.values():
            frame = loaded["model"].predict.call_args.args[0]
            self.assertEqual(list(frame.columns), list(APPROVED_FEATURE_NAMES))
            self.assertEqual(len(frame.columns), 13)

    def test_model_loading_failure_is_propagated(self):
        self.add_payment()
        self.add_payment(invoice=self.add_invoice())
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            side_effect=HTTPException(status_code=503, detail="model unavailable"),
        ):
            with self.assertRaises(HTTPException) as error:
                evaluate_duplicate_risk(self.db, 1)
        self.assertEqual(error.exception.status_code, 503)

    def test_invalid_sibling_propagates_real_adapter_error(self):
        self.add_payment()
        self.add_payment(invoice=self.add_invoice())
        self.add_payment(payment_status="failed")
        with patch(
            "app.services.duplicate_payment_prediction_service.get_duplicate_payment_models",
            return_value={},
        ):
            with self.assertRaises(HTTPException) as error:
                evaluate_duplicate_risk(self.db, 3)
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(error.exception.detail["message"], "Invoice contains an invalid active payment allocation.")

    def test_configuration_rejects_nonpositive_pair_limit(self):
        with self.assertRaises(ValueError):
            Settings(DATABASE_URL="sqlite://", DUPLICATE_CHECK_MAX_PAIRS=0)

    def test_endpoint_authentication_shared_access_and_response(self):
        first = self.add_payment(creator=self.users[0])
        second = self.add_payment(creator=self.users[1])
        self.db.commit()
        app = FastAPI()
        app.include_router(prediction_router.router)
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[prediction_router.get_duplicate_check_db] = lambda: self.db
        client = TestClient(app, raise_server_exceptions=False)
        self.assertEqual(client.post("/api/predictions/duplicate-payment/check").status_code, 401)
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=self.users[0].id)
        with patch(
            "app.services.duplicate_risk_dashboard_service.predict_duplicate_payment",
            return_value=prediction("Duplicate"),
        ):
            response = client.post("/api/predictions/duplicate-payment/check")
        client.close()
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["complete"])
        self.assertEqual((body["eligible_payments"], body["evaluated_payment_pairs"],
                          body["potential_duplicate_pairs"]), (2, 1, 1))
        self.assertEqual(body["pairs"][0]["first"]["allocation_id"], first.id)
        self.assertEqual(body["pairs"][0]["second"]["allocation_id"], second.id)
        self.assertEqual(body["pairs"][0]["first"]["amount"], "25.00")
        self.assertTrue(body["evaluated_at"].endswith("Z"))

    def test_endpoint_returns_limit_error_without_partial_counts(self):
        for _ in range(3):
            self.add_payment()
        self.db.commit()
        app = FastAPI()
        app.include_router(prediction_router.router)
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
        app.dependency_overrides[prediction_router.get_duplicate_check_db] = lambda: self.db
        client = TestClient(app, raise_server_exceptions=False)
        with patch.object(prediction_router.settings, "DUPLICATE_CHECK_MAX_PAIRS", 1), patch(
            "app.services.duplicate_risk_dashboard_service.predict_duplicate_payment",
        ) as predict:
            response = client.post("/api/predictions/duplicate-payment/check")
        client.close()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"]["code"], "DUPLICATE_CHECK_LIMIT_EXCEEDED")
        self.assertNotIn("complete", response.json())
        predict.assert_not_called()

    def test_snapshot_dependency_sets_isolation_and_read_only_before_yield(self):
        engine = MagicMock()
        engine.dialect.name = "postgresql"
        connection = engine.connect.return_value
        connection.execution_options.return_value = connection
        connection.__enter__.return_value = connection
        session = MagicMock()
        with patch.object(prediction_router, "engine", engine), patch.object(
            prediction_router, "Session",
        ) as session_class:
            session_class.return_value.__enter__.return_value = session
            dependency = prediction_router.get_duplicate_check_db()
            self.assertIs(next(dependency), session)
            connection.execution_options.assert_called_once_with(isolation_level="REPEATABLE READ")
            connection.begin.assert_called_once()
            connection.exec_driver_sql.assert_called_once_with("SET TRANSACTION READ ONLY")
            with self.assertRaises(StopIteration):
                next(dependency)


if __name__ == "__main__":
    unittest.main()
