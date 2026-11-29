import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import joblib
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.adapters.synthetic_csv_adapter import (
    AllocationRecord,
    InvoiceRecord,
    PaymentRecord,
    SupplierRecord,
    SyntheticPairRecord,
    SyntheticPilotData,
)
from app.core.database import Base
from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation
from app.models.user import User
from app.services.pair_feature_engineering_service import (
    generate_invoice_pair_features,
    generate_payment_pair_features,
)
from app.services.production_pair_feature_adapter import (
    APPROVED_FEATURE_NAMES,
    _production_payment_record,
    generate_production_pair_features,
)
from app.services.duplicate_payment_prediction_service import predict_duplicate_payment


FORBIDDEN_FEATURES = {
    "label",
    "label_status",
    "rationale_code",
    "rationale_text",
    "reviewer_id_masked",
    "review_confidence",
    "evidence_source",
    "synthetic_scenario",
    "synthetic_ground_truth_label",
    "underlying_obligation_id",
    "split_name",
    "supplier_cluster_id",
    "generator_seed",
    "generator_metadata",
    "allocationId",
    "allocation_id",
    "first_allocation_id",
    "second_allocation_id",
}


class ProductionPairFeatureAdapterTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.user = User(
            name="Feature Operator",
            email="production-features@example.com",
            passwordHash="hash",
        )
        self.db.add(self.user)
        self.invoice_a = self.make_invoice("invoice-a")
        self.invoice_b = self.make_invoice("invoice-b")
        self.db.add_all([self.invoice_a, self.invoice_b])
        self.db.flush()
        self.extraction_a = self.make_extraction(
            self.invoice_a.id,
            invoice_number="INV-001",
            vendor_name="Acme Supplies",
            invoice_date=date(2026, 11, 1),
            total_amount=Decimal("200.00"),
            currency="INR",
            payment_terms="Net 30",
        )
        self.extraction_b = self.make_extraction(
            self.invoice_b.id,
            invoice_number="INV-002",
            vendor_name="Acme Supplies",
            invoice_date=date(2026, 11, 6),
            total_amount=Decimal("200.00"),
            currency="INR",
            payment_terms="Net 30 days",
        )
        self.db.add_all([self.extraction_a, self.extraction_b])
        self.db.flush()
        self.payment_a = self.make_payment(
            self.invoice_a,
            key="feature-payment-a",
            amount=Decimal("200.00"),
            reference="PAY-001",
            payment_run_id="RUN-100",
        )
        self.payment_b = self.make_payment(
            self.invoice_b,
            key="feature-payment-b",
            amount=Decimal("200.00"),
            reference="PAY-001-COPY",
            payment_run_id="RUN-100",
        )
        self.db.add_all([self.payment_a, self.payment_b])
        self.db.flush()
        self.allocation_a = self.make_allocation(
            self.payment_a,
            self.invoice_a,
            Decimal("75.00"),
        )
        self.allocation_b = self.make_allocation(
            self.payment_b,
            self.invoice_b,
            Decimal("60.00"),
        )
        self.db.add_all([self.allocation_a, self.allocation_b])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    @staticmethod
    def make_invoice(label: str) -> Invoice:
        return Invoice(
            fileName=f"{label}.pdf",
            filePath=f"uploads/invoices/{label}.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus="reviewed",
        )

    @staticmethod
    def make_extraction(
        invoice_id: int,
        *,
        invoice_number: str,
        vendor_name: str,
        invoice_date: date,
        total_amount: Decimal,
        currency: str,
        payment_terms: str,
    ) -> ExtractedInvoiceData:
        extracted_fields = {
            "invoiceNumber": invoice_number,
            "vendorName": vendor_name,
            "invoiceDate": invoice_date.isoformat(),
            "totalAmount": str(total_amount),
            "currency": currency,
            "paymentTerms": payment_terms,
        }
        return ExtractedInvoiceData(
            invoiceId=invoice_id,
            invoiceNumber=invoice_number,
            vendorName=vendor_name,
            invoiceDate=invoice_date,
            totalAmount=total_amount,
            currency=currency,
            extractedFieldsJson=extracted_fields,
            reviewedFieldsJson={"currency": currency, "totalAmount": str(total_amount)},
            reviewedData={},
            isReviewed=True,
        )

    def make_payment(
        self,
        invoice: Invoice,
        *,
        key: str,
        amount: Decimal,
        reference: str | None,
        payment_run_id: str | None,
    ) -> Payment:
        return Payment(
            invoiceId=invoice.id,
            amount=amount,
            currency="INR",
            idempotencyKey=key,
            createdBy=self.user.id,
            paymentReference=reference,
            paymentRunId=payment_run_id,
            attemptedAt=datetime(2026, 11, 20, 8, 0),
            statusUpdatedAt=datetime(2026, 11, 20, 8, 0),
            paymentDate=date(2026, 11, 20),
        )

    @staticmethod
    def make_allocation(
        payment: Payment,
        invoice: Invoice,
        amount: Decimal,
    ) -> PaymentAllocation:
        return PaymentAllocation(
            paymentId=payment.id,
            invoiceId=invoice.id,
            allocatedAmount=amount,
        )

    def generate(self):
        return generate_production_pair_features(
            self.db,
            self.allocation_a.id,
            self.allocation_b.id,
        )

    def remove_extraction_field(self, extraction, field_name: str) -> None:
        reviewed_fields = dict(extraction.reviewedFieldsJson or {})
        reviewed_fields.pop(field_name, None)
        extraction.reviewedFieldsJson = reviewed_fields
        reviewed_data = dict(extraction.reviewedData or {})
        reviewed_data.pop(field_name, None)
        extraction.reviewedData = reviewed_data
        extracted_fields = dict(extraction.extractedFieldsJson or {})
        extracted_fields.pop(field_name, None)
        extraction.extractedFieldsJson = extracted_fields
        if hasattr(extraction, field_name):
            setattr(extraction, field_name, None)
        self.db.commit()

    def expected_from_equivalent_synthetic_inputs(self):
        invoice_a = InvoiceRecord(
            invoice_id="a",
            supplier_id="a",
            source_document_id="a-source",
            invoice_number="INV-001",
            vendor_name="Acme Supplies",
            vendor_name_reviewed=None,
            invoice_date=date(2026, 11, 1),
            due_date=None,
            subtotal=None,
            tax_amount=None,
            total_amount=Decimal("200.00"),
            currency="INR",
            payment_terms="Net 30",
            po_number=None,
            is_reviewed=True,
            ocr_confidence=None,
            invoice_status=None,
        )
        invoice_b = InvoiceRecord(
            invoice_id="b",
            supplier_id="b",
            source_document_id="b-source",
            invoice_number="INV-002",
            vendor_name="Acme Supplies",
            vendor_name_reviewed=None,
            invoice_date=date(2026, 11, 6),
            due_date=None,
            subtotal=None,
            tax_amount=None,
            total_amount=Decimal("200.00"),
            currency="INR",
            payment_terms="Net 30 days",
            po_number=None,
            is_reviewed=True,
            ocr_confidence=None,
            invoice_status=None,
        )
        payment_a = PaymentRecord(
            payment_id="payment-a",
            supplier_id="a",
            payment_date=None,
            paid_amount=None,
            payment_currency="INR",
            payment_reference="PAY-001",
            bank_transaction_id_masked=None,
            payment_status="paid",
            payment_run_id="RUN-100",
            payment_posted_at=None,
            settlement_event="settled",
        )
        payment_b = PaymentRecord(
            payment_id="payment-b",
            supplier_id="b",
            payment_date=None,
            paid_amount=None,
            payment_currency="INR",
            payment_reference="PAY-001-COPY",
            bank_transaction_id_masked=None,
            payment_status="paid",
            payment_run_id="RUN-100",
            payment_posted_at=None,
            settlement_event="settled",
        )
        allocation_a = AllocationRecord(
            allocation_id="allocation-a",
            invoice_id="a",
            payment_id="payment-a",
            allocated_amount=Decimal("75.00"),
            allocation_status="confirmed_paid",
            allocation_source="synthetic",
            settlement_event="settled",
        )
        allocation_b = AllocationRecord(
            allocation_id="allocation-b",
            invoice_id="b",
            payment_id="payment-b",
            allocated_amount=Decimal("60.00"),
            allocation_status="confirmed_paid",
            allocation_source="synthetic",
            settlement_event="settled",
        )
        supplier_a = SupplierRecord("a", "", "", None, None, None)
        supplier_b = SupplierRecord("b", "", "", None, None, None)
        pair = SyntheticPairRecord(
            pair_id="expected",
            invoice_a=invoice_a,
            invoice_b=invoice_b,
            supplier_a=supplier_a,
            supplier_b=supplier_b,
            payment_a=payment_a,
            payment_b=payment_b,
            allocation_a=allocation_a,
            allocation_b=allocation_b,
            extraction_id_a="a",
            extraction_id_b="b",
            pair_decision_timestamp=None,
            dataset_version=None,
            split_name=None,
        )
        pilot = SyntheticPilotData(
            suppliers={"a": supplier_a, "b": supplier_b},
            invoices={"a": invoice_a, "b": invoice_b},
            payments={"payment-a": payment_a, "payment-b": payment_b},
            allocations={
                "allocation-a": allocation_a,
                "allocation-b": allocation_b,
            },
            pairs={"expected": pair},
            pair_labels={},
            pair_features={},
            manifest={},
            validation_report={},
        )
        return {
            **generate_invoice_pair_features(pair),
            **generate_payment_pair_features(pair, pilot),
        }

    def test_valid_pair_generates_thirteen_features_in_exact_order(self):
        result = self.generate()

        self.assertEqual(list(result["features"]), list(APPROVED_FEATURE_NAMES))
        self.assertEqual(len(result["features"]), 13)
        self.assertEqual(result["feature_names"], list(APPROVED_FEATURE_NAMES))
        self.assertEqual(result["features"]["paidAmountMatch"], False)
        self.assertEqual(result["features"]["paidAmountSimilarity"], 0.8)
        self.assertEqual(result["features"]["samePaymentRun"], True)
        self.assertEqual(result["features"]["partialPaymentRatio"], 0.3)

    def test_values_match_equivalent_synthetic_formulas(self):
        expected = self.expected_from_equivalent_synthetic_inputs()

        self.assertEqual(self.generate()["features"], expected)

    def test_active_pair_prediction_and_legacy_timestamp_feature_parity(self):
        before = self.generate()["features"]
        self.payment_a.successfulAt = datetime(2026, 11, 25, 16)
        self.db.commit()
        self.assertEqual(self.generate()["features"], before)
        result = predict_duplicate_payment(
            self.db, self.allocation_a.id, self.allocation_b.id
        )
        self.assertEqual(result["features"], before)
        self.assertEqual(len(result["features"]), 13)

    def test_reviewed_fields_take_precedence_over_extracted_fields(self):
        self.extraction_a.reviewedFieldsJson = {
            "vendorName": "Reviewed Vendor",
            "invoiceNumber": "REVIEWED-001",
            "invoiceDate": "2026-10-01",
            "totalAmount": "250.00",
            "currency": "USD",
            "paymentTerms": "Due on receipt",
        }
        self.extraction_a.reviewedData = dict(self.extraction_a.reviewedFieldsJson)
        self.extraction_a.currency = "USD"
        self.extraction_b.currency = "USD"
        self.extraction_b.reviewedFieldsJson = {"currency": "USD", "totalAmount": "200.00"}
        self.payment_a.currency = "USD"
        self.payment_b.currency = "USD"
        self.db.commit()

        features = self.generate()["features"]

        self.assertNotEqual(features["vendorSimilarity"], 1.0)
        self.assertNotEqual(features["invoiceNumberSimilarity"], 1.0)
        self.assertFalse(features["exactAmountMatch"])
        self.assertEqual(features["amountDifference"], Decimal("50.00"))
        self.assertEqual(features["amountSimilarity"], 0.8)
        self.assertEqual(features["dateDifferenceDays"], 36)
        self.assertTrue(features["currencyMatch"])
        self.assertNotEqual(features["paymentTermsSimilarity"], 1.0)

    def test_missing_vendor_information_preserves_approved_behavior(self):
        self.remove_extraction_field(self.extraction_a, "vendorName")

        result = self.generate()

        self.assertEqual(result["features"]["vendorSimilarity"], 0.0)
        self.assertIn("vendorSimilarity", result["missing_feature_inputs"])

    def test_missing_invoice_number_preserves_approved_behavior(self):
        self.remove_extraction_field(self.extraction_a, "invoiceNumber")

        result = self.generate()

        self.assertEqual(result["features"]["invoiceNumberSimilarity"], 0.0)
        self.assertIn("invoiceNumberSimilarity", result["missing_feature_inputs"])

    def test_missing_invoice_date_returns_none(self):
        self.remove_extraction_field(self.extraction_a, "invoiceDate")

        result = self.generate()

        self.assertIsNone(result["features"]["dateDifferenceDays"])
        self.assertIn("dateDifferenceDays", result["missing_feature_inputs"])

    def test_missing_payment_terms_returns_none(self):
        self.remove_extraction_field(self.extraction_a, "paymentTerms")

        result = self.generate()

        self.assertIsNone(result["features"]["paymentTermsSimilarity"])
        self.assertIn("paymentTermsSimilarity", result["missing_feature_inputs"])

    def test_missing_reviewed_invoice_amount_is_rejected(self):
        self.remove_extraction_field(self.extraction_a, "totalAmount")
        with self.assertRaises(HTTPException) as error:
            self.generate()
        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("total", error.exception.detail.lower())

    def test_ocr_total_is_not_substituted_and_invalid_reviewed_values_rejected(self):
        for value in (None, "NaN", "Infinity", "0", "-1"):
            fields = {"currency": "INR"}
            if value is not None:
                fields["totalAmount"] = value
            self.extraction_a.reviewedFieldsJson = fields
            self.extraction_a.reviewedData = {}
            self.db.commit()
            with self.subTest(value=value), self.assertRaises(HTTPException) as error:
                self.generate()
            self.assertEqual(error.exception.status_code, 400)
            self.assertIn("total", error.exception.detail.lower())

    def test_invoice_aggregates_match_training_and_exclude_voided_allocations(self):
        extra_payment = self.make_payment(
            self.invoice_a, key="extra-payment", amount=Decimal("25.00"),
            reference="EXTRA", payment_run_id=None,
        )
        self.db.add(extra_payment)
        self.db.flush()
        extra = self.make_allocation(extra_payment, self.invoice_a, Decimal("25.00"))
        self.db.add(extra)
        self.db.commit()
        features = self.generate()["features"]
        self.assertEqual(features["paidAmountSimilarity"], 0.6)
        same_invoice = generate_production_pair_features(self.db, self.allocation_a.id, extra.id)
        self.assertTrue(same_invoice["features"]["paidAmountMatch"])
        self.assertEqual(same_invoice["features"]["partialPaymentRatio"], 0.5)
        user_id = self.user.id
        extra_payment.voidedAt = datetime(2026, 11, 29, 12)
        extra_payment.voidedBy = user_id
        extra_payment.voidReason = "Incorrect entry"
        self.db.commit()
        self.assertEqual(self.generate()["features"]["paidAmountSimilarity"], 0.8)
        self.assertIsNotNone(self.db.get(PaymentAllocation, extra.id))

    def test_invalid_active_sibling_allocation_rejects_features(self):
        extra_payment = self.make_payment(
            self.invoice_a, key="legacy-extra", amount=Decimal("25.00"),
            reference=None, payment_run_id=None,
        )
        extra_payment.status = "failed"
        self.db.add(extra_payment)
        self.db.flush()
        self.db.add(self.make_allocation(extra_payment, self.invoice_a, Decimal("25.00")))
        self.db.commit()
        with self.assertRaises(HTTPException) as error:
            self.generate()
        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("invalid active", error.exception.detail["message"])

    def test_missing_optional_values_work_with_both_saved_models(self):
        self.payment_a.paymentReference = None
        self.payment_b.paymentReference = None
        self.payment_a.paymentRunId = None
        self.payment_b.paymentRunId = None
        self.remove_extraction_field(self.extraction_a, "paymentTerms")
        self.remove_extraction_field(self.extraction_a, "invoiceDate")
        result = predict_duplicate_payment(self.db, self.allocation_a.id, self.allocation_b.id)
        self.assertIsNone(result["features"]["paymentReferenceSimilarity"])
        self.assertIsNone(result["features"]["samePaymentRun"])
        self.assertIsNone(result["features"]["dateDifferenceDays"])
        for model in ("logistic_regression", "random_forest"):
            self.assertEqual(result[model]["model_metadata"]["feature_count"], 13)

    def test_exact_reviewed_amounts_and_normalized_currency(self):
        self.extraction_a.reviewedFieldsJson = {"currency": " inr ", "totalAmount": "999999999999.98"}
        self.extraction_b.reviewedFieldsJson = {"currency": "INR", "totalAmount": "999999999999.99"}
        self.db.commit()
        features = self.generate()["features"]
        self.assertTrue(features["currencyMatch"])
        self.assertFalse(features["exactAmountMatch"])
        self.assertEqual(features["amountDifference"], Decimal("0.01"))

    def test_payment_date_maps_to_selected_payment_but_is_not_an_invoice_date_feature(self):
        before = self.generate()["features"]
        self.payment_a.paymentDate = date(2026, 11, 19)
        self.db.commit()
        mapped = _production_payment_record(self.allocation_a, "p", "i")
        self.assertEqual(mapped.payment_date, date(2026, 11, 19))
        self.assertEqual(self.generate()["features"]["dateDifferenceDays"], before["dateDifferenceDays"])

    def test_missing_reviewed_currency_rejects_pair(self):
        self.remove_extraction_field(self.extraction_a, "currency")
        with self.assertRaises(HTTPException) as error:
            self.generate()
        self.assertEqual(error.exception.status_code, 400)

    def test_ineligible_pairs_never_reach_feature_formulas(self):
        for scenario in ("legacy", "missing-date", "future-date", "same-allocation"):
            with self.subTest(scenario=scenario):
                self.payment_a.status = "failed" if scenario == "legacy" else None
                self.payment_a.paymentDate = (
                    None if scenario == "missing-date" else
                    date(2999, 1, 1) if scenario == "future-date" else date(2026, 11, 20)
                )
                self.db.commit()
                second_id = self.allocation_a.id if scenario == "same-allocation" else self.allocation_b.id
                with patch("app.services.production_pair_feature_adapter.generate_invoice_pair_features") as invoice_features, \
                     patch("app.services.production_pair_feature_adapter.generate_payment_pair_features") as payment_features:
                    with self.assertRaises(HTTPException) as error:
                        generate_production_pair_features(self.db, self.allocation_a.id, second_id)
                    self.assertEqual(error.exception.status_code, 400)
                    invoice_features.assert_not_called()
                    payment_features.assert_not_called()

    def test_missing_payment_reference_returns_none(self):
        self.payment_a.paymentReference = None
        self.db.commit()

        result = self.generate()

        self.assertIsNone(result["features"]["paymentReferenceSimilarity"])
        self.assertIn("paymentReferenceSimilarity", result["missing_feature_inputs"])

    def test_missing_payment_run_id_returns_none_not_false(self):
        self.payment_a.paymentRunId = None
        self.db.commit()

        result = self.generate()

        self.assertIsNone(result["features"]["samePaymentRun"])
        self.assertIn("samePaymentRun", result["missing_feature_inputs"])

    def test_partial_payment_ratio_uses_selected_allocations_and_invoice_totals(self):
        self.allocation_a.allocatedAmount = Decimal("50.00")
        self.allocation_b.allocatedAmount = Decimal("80.00")
        self.extraction_a.totalAmount = Decimal("200.00")
        self.extraction_b.totalAmount = Decimal("160.00")
        self.extraction_b.reviewedFieldsJson = {"currency": "INR", "totalAmount": "160.00"}
        self.db.commit()

        self.assertEqual(
            self.generate()["features"]["partialPaymentRatio"],
            0.25,
        )

    def test_voided_payment_is_rejected(self):
        self.payment_a.voidedBy = self.user.id
        self.payment_a.voidReason = "Incorrect entry"
        self.payment_a.voidedAt = datetime(2026, 11, 29, 12)
        self.db.commit()

        with self.assertRaises(HTTPException) as error:
            self.generate()

        self.assertEqual(error.exception.status_code, 400)
        with self.assertRaises(HTTPException) as prediction_error:
            predict_duplicate_payment(self.db, self.allocation_a.id, self.allocation_b.id)
        self.assertEqual(prediction_error.exception.status_code, 400)

    def test_missing_allocation_is_rejected(self):
        with self.assertRaises(HTTPException) as error:
            generate_production_pair_features(self.db, 999999, self.allocation_b.id)

        self.assertEqual(error.exception.status_code, 404)

    def test_inconsistent_allocation_relationship_is_rejected(self):
        inconsistent = self.make_allocation(
            self.payment_a,
            self.invoice_b,
            Decimal("20.00"),
        )
        self.db.add(inconsistent)
        self.db.commit()

        with self.assertRaises(HTTPException) as error:
            generate_production_pair_features(
                self.db,
                inconsistent.id,
                self.allocation_b.id,
            )

        self.assertEqual(error.exception.status_code, 400)

    def test_ground_truth_and_metadata_do_not_enter_feature_dictionary(self):
        features = self.generate()["features"]

        self.assertTrue(set(features).isdisjoint(FORBIDDEN_FEATURES))
        self.assertEqual(set(features), set(APPROVED_FEATURE_NAMES))

    def test_repeated_calls_are_deterministic(self):
        self.assertEqual(self.generate(), self.generate())

    def test_both_model_artifacts_expect_exact_approved_feature_order(self):
        project_root = Path(__file__).resolve().parents[1]
        for artifact_name in (
            "duplicate_payment_logistic_regression.joblib",
            "duplicate_payment_random_forest.joblib",
        ):
            with self.subTest(artifact=artifact_name):
                model = joblib.load(
                    project_root / "benchmarks" / "results" / artifact_name
                )
                imputer = model.named_steps["imputer"]
                self.assertEqual(
                    list(imputer.feature_names_in_),
                    list(APPROVED_FEATURE_NAMES),
                )
                self.assertEqual(imputer.n_features_in_, 13)


if __name__ == "__main__":
    unittest.main()
