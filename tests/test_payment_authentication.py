import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.security import create_access_token
from app.models.audit_log import AuditLog
from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation
from app.models.user import User
from app.routers import invoice_router, payment_router
from app.services.payment_allocation_service import (
    get_validated_payment_allocation_pair,
    list_eligible_allocations_service,
)
from app.services.production_pair_feature_adapter import (
    APPROVED_FEATURE_NAMES,
    generate_production_pair_features,
)


TEST_SECRET = "payment-auth-test-secret-key-32-characters"


class PaymentAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.uploader = User(
            name="Invoice Uploader",
            email="payment-uploader@example.test",
            passwordHash="unused",
        )
        self.actor = User(
            name="Payment Actor",
            email="payment-actor@example.test",
            passwordHash="unused",
        )
        self.db.add_all([self.uploader, self.actor])
        self.db.flush()
        self.invoice = Invoice(
            fileName="payment-invoice.pdf",
            filePath="uploads/invoices/payment-invoice.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus="reviewed",
            uploadedBy=self.uploader.id,
        )
        self.db.add(self.invoice)
        self.db.flush()
        self.extraction = ExtractedInvoiceData(
            invoiceId=self.invoice.id,
            invoiceNumber="PAY-INV-1",
            vendorName="Vendor",
            totalAmount=Decimal("500.00"),
            currency="INR",
            isReviewed=True,
            reviewedFieldsJson={"totalAmount": "500.00", "currency": "INR"},
        )
        self.db.add(self.extraction)
        self.db.commit()

        app = FastAPI()
        app.include_router(payment_router.router)
        app.include_router(invoice_router.router)

        def override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app, raise_server_exceptions=False)
        self.secret_patch = patch.object(
            settings, "JWT_SECRET_KEY", SecretStr(TEST_SECRET)
        )
        self.secret_patch.start()
        self.headers = {
            "Authorization": f"Bearer {create_access_token(self.actor.id)}"
        }

    def tearDown(self):
        self.secret_patch.stop()
        self.client.close()
        self.db.close()
        self.engine.dispose()

    def create_payload(self, key="payment-001", amount="250.00"):
        return {
            "amount": amount,
            "currency": "INR",
            "payment_date": "2026-11-28",
            "idempotency_key": key,
            "payment_reference": "BANK-001",
        }

    def create_payment(self, key="payment-001", headers=None):
        return self.client.post(
            f"/api/invoices/{self.invoice.id}/payments",
            headers=headers or self.headers,
            json=self.create_payload(key),
        )

    def payment_paths(self):
        return [
            ("get", "/api/payments/999999", {}),
            ("get", f"/api/invoices/{self.invoice.id}/payments", {}),
            ("post", f"/api/invoices/{self.invoice.id}/payments", {
                "json": self.create_payload(),
            }),
            ("post", "/api/payments/999999/void", {
                "json": {"reason": "incorrect entry"},
            }),
        ]

    def assert_auth_rejected(self, headers):
        for method, path, kwargs in self.payment_paths():
            with self.subTest(path=path, method=method):
                response = self.client.request(method, path, headers=headers, **kwargs)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers.get("www-authenticate"), "Bearer")

    def test_missing_invalid_and_expired_tokens_are_rejected(self):
        expired = create_access_token(
            self.actor.id, expires_delta=timedelta(seconds=-1)
        )
        for headers in (
            {},
            {"Authorization": "Bearer invalid-token"},
            {"Authorization": f"Bearer {expired}"},
        ):
            with self.subTest(headers=headers.get("Authorization", "missing")):
                self.assert_auth_rejected(headers)

    def test_shared_authenticated_user_can_create_list_and_retrieve_payment(self):
        response = self.create_payment()

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        payment_payload = payload["payment"]
        allocation_payload = payload["allocation"]
        self.assertEqual(payment_payload["invoiceId"], self.invoice.id)
        self.assertEqual(payment_payload["createdBy"], self.actor.id)
        self.assertNotIn("created_by", payment_payload)
        self.assertEqual(allocation_payload["paymentId"], payment_payload["id"])
        self.assertEqual(allocation_payload["invoiceId"], self.invoice.id)
        self.assertEqual(
            allocation_payload["allocatedAmount"],
            payment_payload["amount"],
        )
        self.assertEqual(self.invoice.uploadedBy, self.uploader.id)

        uploader_headers = {
            "Authorization": f"Bearer {create_access_token(self.uploader.id)}"
        }
        detail = self.client.get(
            f"/api/payments/{payment_payload['id']}", headers=uploader_headers
        )
        listing = self.client.get(
            f"/api/invoices/{self.invoice.id}/payments",
            headers=uploader_headers,
        )

        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["id"], payment_payload["id"])
        for field in ("status", "failureReason", "attemptedAt", "statusUpdatedAt", "successfulAt"):
            self.assertNotIn(field, detail.json())
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(
            [item["id"] for item in listing.json()],
            [payment_payload["id"]],
        )

    def test_status_endpoint_is_retired(self):
        payment_id = self.create_payment("retired-status").json()["payment"]["id"]
        response = self.client.patch(
            f"/api/payments/{payment_id}/status",
            headers=self.headers,
            json={"status": "successful"},
        )
        self.assertEqual(response.status_code, 404)
        payment = self.db.query(Payment).filter(Payment.id == payment_id).one()
        self.assertIsNone(payment.status)

    def test_void_payment_preserves_records_audit_and_eligibility(self):
        first = self.create_payload("first", amount="100.00")
        first["payment_date"] = "2026-11-27"
        second = self.create_payload("second", amount="150.00")
        second["payment_date"] = "2026-11-28"
        first_response = self.post_payload(first).json()
        second_response = self.post_payload(second).json()
        payment_id = second_response["payment"]["id"]
        allocation_id = second_response["allocation"]["id"]
        creation_audit = self.db.query(AuditLog).filter_by(
            entity="Payment", entityId=payment_id, action="CREATE"
        ).one()
        creation_snapshot = dict(creation_audit.newData)
        response = self.client.post(
            f"/api/payments/{payment_id}/void", headers=self.headers,
            json={"reason": "  Incorrect entry  "},
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["voidReason"], "Incorrect entry")
        self.assertEqual(body["voidedBy"], self.actor.id)
        self.assertIsNotNone(body["voidedAt"])
        payment = self.db.get(Payment, payment_id)
        allocation = self.db.get(PaymentAllocation, allocation_id)
        self.assertIsNotNone(payment)
        self.assertIsNotNone(allocation)
        self.assertEqual(allocation.paymentId, payment_id)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("100.00"))
        self.assertEqual(self.invoice.paymentStatus, "partially_paid")
        self.assertEqual(self.invoice.lastPaymentAt, datetime(2026, 11, 27))
        audit = self.db.query(AuditLog).filter_by(
            entity="Payment", entityId=payment_id, action="VOID"
        ).one()
        self.assertEqual(audit.performedBy, self.actor.id)
        self.assertIsNotNone(audit.createdAt)
        self.assertIsNone(audit.oldData["voidedAt"])
        self.assertEqual(audit.oldData["amount"], "150.00")
        self.assertEqual(audit.newData["voidReason"], "Incorrect entry")
        self.assertEqual(audit.newData["voidedBy"], self.actor.id)
        self.assertEqual(audit.newData["voidedAt"], payment.voidedAt.isoformat())
        self.db.refresh(creation_audit)
        self.assertEqual(creation_audit.newData, creation_snapshot)
        eligible = list_eligible_allocations_service(self.db)
        self.assertEqual([item.id for item in eligible], [first_response["allocation"]["id"]])
        pair = get_validated_payment_allocation_pair(
            self.db, first_response["allocation"]["id"], allocation_id
        )
        self.assertFalse(pair["eligible"])
        self.assertTrue(pair["found"])
        repeated = self.client.post(
            f"/api/payments/{payment_id}/void", headers=self.headers,
            json={"reason": "A different reason"},
        )
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(repeated.json()["detail"]["code"], "PAYMENT_ALREADY_VOIDED")
        self.db.refresh(payment)
        self.assertEqual(payment.voidReason, "Incorrect entry")
        self.assertEqual(self.db.query(AuditLog).filter_by(
            entity="Payment", entityId=payment_id, action="VOID"
        ).count(), 1)

    def test_void_validation_missing_payment_and_last_active_payment(self):
        payment_id = self.create_payment("void-one").json()["payment"]["id"]
        for payload in ({}, {"reason": ""}, {"reason": "   "}, {"reason": "x" * 501}):
            with self.subTest(payload=payload):
                response = self.client.post(
                    f"/api/payments/{payment_id}/void", headers=self.headers, json=payload
                )
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.post(
            "/api/payments/999999/void", headers=self.headers, json={"reason": "x"}
        ).status_code, 404)
        response = self.client.post(
            f"/api/payments/{payment_id}/void", headers=self.headers,
            json={"reason": "x" * 500},
        )
        self.assertEqual(response.status_code, 200)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("0"))
        self.assertEqual(self.invoice.paymentStatus, "unpaid")
        self.assertIsNone(self.invoice.lastPaymentAt)

    def test_void_audit_failure_rolls_back_everything(self):
        payment_id = self.create_payment("rollback-void").json()["payment"]["id"]
        with patch("app.services.payment_service.save_audit_log", side_effect=RuntimeError("audit failure")):
            response = self.client.post(
                f"/api/payments/{payment_id}/void", headers=self.headers,
                json={"reason": "Incorrect entry"},
            )
        self.assertEqual(response.status_code, 500)
        self.db.expire_all()
        payment = self.db.get(Payment, payment_id)
        self.assertIsNone(payment.voidedAt)
        self.assertIsNone(payment.voidedBy)
        self.assertIsNone(payment.voidReason)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("250.00"))
        self.assertEqual(self.invoice.paymentStatus, "partially_paid")
        self.assertIsNotNone(self.invoice.lastPaymentAt)
        self.assertEqual(self.db.query(PaymentAllocation).filter_by(paymentId=payment_id).count(), 1)
        self.assertEqual(self.db.query(AuditLog).filter_by(entityId=payment_id, action="VOID").count(), 0)

    def test_voided_payment_does_not_trigger_duplicate_or_overpayment(self):
        first = self.create_payment("warning-original").json()
        payment_id = first["payment"]["id"]
        response = self.client.post(
            f"/api/payments/{payment_id}/void", headers=self.headers,
            json={"reason": "Incorrect entry"},
        )
        self.assertEqual(response.status_code, 200)
        replacement = self.create_payment("warning-replacement")
        self.assertEqual(replacement.status_code, 201)
        self.assertEqual(replacement.json()["duplicate_warnings"], [])
        self.assertIsNone(replacement.json()["overpayment_warning"])

    def test_invoice_summary_transitions_and_decimal_precision(self):
        def summary():
            response = self.client.get(f"/api/invoices/{self.invoice.id}", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body["fileName"], "payment-invoice.pdf")
            self.assertEqual(Decimal(body["invoiceTotal"]), Decimal("500.00"))
            self.assertEqual(body["currency"], "INR")
            self.assertEqual(Decimal(body["paidAmount"]), Decimal(body["paymentSummary"]["totalPaid"]))
            return body["paymentSummary"]

        self.assertEqual(summary(), {
            "totalPaid": "0.00", "remainingAmount": "500.00",
            "overpaidAmount": "0.00", "paymentStatus": "unpaid", "lastPaymentAt": None,
        })
        first = self.create_payload("precision-first", "0.10")
        first["payment_date"] = "2026-11-27"
        first_id = self.post_payload(first).json()["payment"]["id"]
        second = self.create_payload("precision-second", "0.20")
        second["payment_date"] = "2026-11-28"
        second_id = self.post_payload(second).json()["payment"]["id"]
        current = summary()
        self.assertEqual(Decimal(current["totalPaid"]), Decimal("0.30"))
        self.assertEqual(Decimal(current["remainingAmount"]), Decimal("499.70"))
        self.assertEqual(current["paymentStatus"], "partially_paid")
        self.assertEqual(current["lastPaymentAt"], "2026-11-28")
        full = self.create_payload("precision-full", "499.70")
        full["payment_date"] = "2026-11-26"
        full_id = self.post_payload(full).json()["payment"]["id"]
        self.assertEqual(summary()["paymentStatus"], "paid")
        extra = self.create_payload("precision-extra", "0.01")
        self.assertEqual(self.post_payload(extra).status_code, 409)
        extra["confirm_overpayment"] = True
        extra_id = self.post_payload(extra).json()["payment"]["id"]
        current = summary()
        self.assertEqual(current["paymentStatus"], "overpaid")
        self.assertEqual(Decimal(current["overpaidAmount"]), Decimal("0.01"))
        self.assertEqual(Decimal(current["remainingAmount"]), Decimal("0"))
        for payment_id in (extra_id, second_id, full_id, first_id):
            self.assertEqual(self.client.post(
                f"/api/payments/{payment_id}/void", headers=self.headers,
                json={"reason": "Correction"},
            ).status_code, 200)
            if payment_id == second_id:
                self.assertEqual(summary()["lastPaymentAt"], "2026-11-27")
        self.assertEqual(summary()["paymentStatus"], "unpaid")
        self.assertIsNone(summary()["lastPaymentAt"])
        listing = self.client.get("/api/invoices/", headers=self.headers).json()
        self.assertEqual(listing["invoices"][0]["paymentSummary"], summary())
        self.assertEqual(self.db.query(PaymentAllocation).count(), 4)
        self.assertEqual(self.db.query(AuditLog).filter_by(action="VOID").count(), 4)

    def test_created_partial_and_confirmed_overpayment_allocations_are_predictable(self):
        first = self.post_payload(self.create_payload("pair-first", "300.00")).json()
        second = self.post_payload(self.create_payload("pair-second", "200.00")).json()
        third_payload = self.create_payload("pair-overpayment", "100.00")
        self.assertEqual(self.post_payload(third_payload).status_code, 409)
        third_payload["confirm_overpayment"] = True
        third = self.post_payload(third_payload).json()
        ids = [body["allocation"]["id"] for body in (first, second, third)]
        for body in (first, second, third):
            payment = body["payment"]
            allocations = self.db.query(PaymentAllocation).filter_by(paymentId=payment["id"]).all()
            self.assertEqual(len(allocations), 1)
            self.assertEqual(allocations[0].allocatedAmount, Decimal(payment["amount"]))
            self.assertEqual(allocations[0].invoiceId, self.invoice.id)
        self.assertTrue(set(ids).issubset({item.id for item in list_eligible_allocations_service(self.db)}))
        for pair in ((ids[0], ids[1]), (ids[1], ids[2])):
            self.assertTrue(get_validated_payment_allocation_pair(self.db, *pair)["eligible"])
            features = generate_production_pair_features(self.db, *pair)
            self.assertEqual(tuple(features["features"]), APPROVED_FEATURE_NAMES)
            self.assertEqual(len(features["features"]), 13)

    def test_invoice_summary_rejects_legacy_or_mismatched_active_payments(self):
        payment_id = self.create_payment("legacy-or-currency").json()["payment"]["id"]
        payment = self.db.get(Payment, payment_id)
        for legacy_status in ("pending", "failed", "successful"):
            payment.status = legacy_status
            self.db.commit()
            response = self.client.get(f"/api/invoices/{self.invoice.id}", headers=self.headers)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["detail"]["code"], "LEGACY_PAYMENT_RECONCILIATION_REQUIRED")
            self.assertEqual(self.create_payment("blocked").status_code, 409)
            self.assertEqual(self.client.post(
                f"/api/payments/{payment_id}/void", headers=self.headers,
                json={"reason": "Correction"},
            ).status_code, 409)
        payment.status = None
        payment.currency = "USD"
        self.db.commit()
        response = self.client.get(f"/api/invoices/{self.invoice.id}", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "PAYMENT_CURRENCY_MISMATCH")
        self.assertEqual(self.create_payment("wrong-existing-currency").status_code, 409)

    def test_single_full_payment_and_large_reviewed_total(self):
        response = self.post_payload(self.create_payload("full-payment", "500.00"))
        self.assertEqual(response.status_code, 201)
        body = self.client.get(f"/api/invoices/{self.invoice.id}", headers=self.headers).json()
        self.assertEqual(body["paymentSummary"]["paymentStatus"], "paid")
        self.assertEqual(Decimal(body["paymentSummary"]["remainingAmount"]), 0)
        self.invoice.processingStatus = "Reviewed"
        self.db.commit()
        review = self.client.put(
            f"/api/invoices/{self.invoice.id}/review", headers=self.headers,
            json={"totalAmount": "999999999999.99"},
        )
        self.assertEqual(review.status_code, 200)
        self.db.refresh(self.extraction)
        self.assertEqual(self.extraction.reviewedFieldsJson["totalAmount"], "999999999999.99")
        body = self.client.get(f"/api/invoices/{self.invoice.id}", headers=self.headers).json()
        self.assertEqual(body["invoiceTotal"], "999999999999.99")
        self.assertEqual(Decimal(body["paymentSummary"]["remainingAmount"]), Decimal("999999999499.99"))

    def test_unavailable_reviewed_values_are_not_replaced_by_ocr(self):
        self.extraction.reviewedFieldsJson = {"currency": "INR"}
        self.extraction.reviewedData = {}
        self.db.commit()
        for path in (f"/api/invoices/{self.invoice.id}", "/api/invoices/"):
            response = self.client.get(path, headers=self.headers)
            self.assertEqual(response.status_code, 200)
            body = response.json()
            invoice = body["invoices"][0] if "invoices" in body else body
            self.assertIsNone(invoice["invoiceTotal"])
            self.assertIsNone(invoice["paymentSummary"])
            self.assertIn("total", invoice["paymentSummaryUnavailableReason"].lower())
        self.assertEqual(self.create_payment("no-reviewed-total").status_code, 400)

    def test_review_updates_stored_payment_summary_and_rejects_currency_change(self):
        self.invoice.processingStatus = "Reviewed"
        self.db.commit()
        self.assertEqual(self.create_payment("review-payment").status_code, 201)
        path = f"/api/invoices/{self.invoice.id}/review"
        response = self.client.put(path, headers=self.headers, json={"totalAmount": "200.00"})
        self.assertEqual(response.status_code, 200)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paymentStatus, "overpaid")
        response = self.client.put(path, headers=self.headers, json={"currency": "USD"})
        self.assertEqual(response.status_code, 409)
        self.db.refresh(self.extraction)
        self.assertEqual(self.extraction.reviewedFieldsJson["currency"], "INR")

    def test_idempotent_creation_and_conflicting_retry(self):
        first = self.create_payment("idempotent-api")
        repeated = self.create_payment("idempotent-api")
        conflict = self.client.post(
            f"/api/invoices/{self.invoice.id}/payments",
            headers=self.headers,
            json=self.create_payload("idempotent-api", amount="300.00"),
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(repeated.status_code, 201)
        self.assertEqual(
            first.json()["payment"]["id"],
            repeated.json()["payment"]["id"],
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            self.db.query(Payment).filter(Payment.idempotencyKey == "idempotent-api").count(),
            1,
        )

    def post_payload(self, payload):
        return self.client.post(
            f"/api/invoices/{self.invoice.id}/payments",
            headers=self.headers,
            json=payload,
        )

    def test_duplicate_reference_and_amount_are_warnings_and_do_not_block(self):
        first = self.create_payload("first", amount="100.00")
        first["payment_reference"] = "  AbC-123  "
        first_response = self.post_payload(first)
        self.assertEqual(first_response.status_code, 201)
        second = self.create_payload("second", amount="100.00")
        second["payment_reference"] = "abc-123"
        response = self.post_payload(second)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(
            {item["reason"] for item in body["duplicate_warnings"]},
            {"EXACT_PAYMENT_REFERENCE", "EXACT_AMOUNT_CURRENCY_DATE"},
        )
        self.assertEqual(
            {w["payment_id"] for w in body["duplicate_warnings"]},
            {first_response.json()["payment"]["id"]},
        )
        self.assertIsNone(body["overpayment_warning"])
        self.assertEqual(Decimal(body["invoice_summary"]["projected_total_paid_amount"]), 200)

    def test_unconfirmed_overpayment_is_atomic_and_retry_preserves_idempotency(self):
        first = self.create_payload("first", amount="300.00")
        first["payment_reference"] = " Ref "
        self.assertEqual(self.post_payload(first).status_code, 201)
        second = self.create_payload("second", amount="300.00")
        second["payment_reference"] = "ref"
        response = self.post_payload(second)
        self.assertEqual(response.status_code, 409)
        detail = response.json()["detail"]
        self.assertEqual(detail["code"], "OVERPAYMENT_CONFIRMATION_REQUIRED")
        for field, value in {
            "invoice_total": "500", "existing_active_paid_amount": "300",
            "proposed_payment_amount": "300", "projected_total_paid_amount": "600",
            "projected_overpaid_amount": "100",
        }.items():
            self.assertEqual(Decimal(detail[field]), Decimal(value))
        self.assertEqual(len(detail["duplicate_warnings"]), 2)
        self.assertEqual(self.db.query(Payment).count(), 1)
        self.assertEqual(self.db.query(PaymentAllocation).count(), 1)
        self.assertEqual(self.db.query(AuditLog).count(), 1)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("300"))
        second["confirm_overpayment"] = True
        confirmed = self.post_payload(second)
        self.assertEqual(confirmed.status_code, 201)
        body = confirmed.json()
        self.assertEqual(body["duplicate_warnings"], detail["duplicate_warnings"])
        self.assertEqual(body["overpayment_warning"]["code"], detail["code"])
        self.assertEqual(self.db.query(Payment).count(), 2)
        self.assertEqual(self.db.query(PaymentAllocation).count(), 2)
        self.assertEqual(self.db.query(AuditLog).count(), 2)
        replay = self.post_payload(second)
        self.assertEqual(replay.status_code, 201)
        self.assertEqual(replay.json(), body)
        self.assertEqual(self.db.query(Payment).count(), 2)
        second["confirm_overpayment"] = False
        self.assertEqual(self.post_payload(second).json(), body)

    def test_overpayment_without_duplicates_and_exact_balance(self):
        first = self.create_payload("first", amount="300.00")
        first["payment_reference"] = None
        self.assertEqual(self.post_payload(first).status_code, 201)
        at_balance = self.create_payload("balance", amount="200.00")
        at_balance["payment_reference"] = ""
        response = self.post_payload(at_balance)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["duplicate_warnings"], [])
        self.assertIsNone(response.json()["overpayment_warning"])
        third = self.create_payload("over", amount="50.00")
        third["payment_reference"] = None
        third["payment_date"] = "2026-11-27"
        response = self.post_payload(third)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["duplicate_warnings"], [])
        self.assertEqual(Decimal(response.json()["detail"]["projected_overpaid_amount"]), 50)

    def test_reference_match_alone_and_replay_snapshot_after_new_payment(self):
        first = self.create_payload("first", amount="100.00")
        first["payment_reference"] = " Inv-Ref "
        self.assertEqual(self.post_payload(first).status_code, 201)
        second = self.create_payload("second", amount="150.00")
        second["payment_reference"] = "inv-ref"
        second["payment_date"] = "2026-11-27"
        original = self.post_payload(second)
        self.assertEqual(original.status_code, 201)
        self.assertEqual(
            [warning["reason"] for warning in original.json()["duplicate_warnings"]],
            ["EXACT_PAYMENT_REFERENCE"],
        )
        third = self.create_payload("third", amount="100.00")
        third["payment_reference"] = None
        self.assertEqual(self.post_payload(third).status_code, 201)
        replay = self.post_payload(second)
        self.assertEqual(replay.json(), original.json())
        self.assertEqual(self.db.query(Payment).count(), 3)
        self.extraction.isReviewed = False
        self.db.commit()
        self.assertEqual(self.post_payload(second).json(), original.json())

    def test_voided_payment_excluded_from_duplicate_and_overpayment_checks(self):
        first = self.create_payment("void-test")
        payment = self.db.get(Payment, first.json()["payment"]["id"])
        payment.voidedBy = self.actor.id
        payment.voidReason = "Incorrect entry"
        payment.voidedAt = datetime(2026, 11, 29, 12)
        self.db.commit()
        second = self.create_payload("new", amount="400.00")
        second["payment_reference"] = "bank-001"
        response = self.post_payload(second)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["duplicate_warnings"], [])
        self.assertEqual(Decimal(response.json()["invoice_summary"]["existing_active_paid_amount"]), 0)
        self.assertIsNone(response.json()["overpayment_warning"])

    def test_rejects_fractional_cents_and_non_boolean_confirmation(self):
        payload = self.create_payload("fraction", amount="500.001")
        self.assertEqual(self.post_payload(payload).status_code, 400)
        payload["amount"] = "100.00"
        payload["confirm_overpayment"] = "true"
        self.assertEqual(self.post_payload(payload).status_code, 422)

    def test_payment_date_is_required_and_future_date_is_rejected(self):
        missing = self.create_payload("missing-date")
        missing.pop("payment_date")
        missing_response = self.client.post(
            f"/api/invoices/{self.invoice.id}/payments",
            headers=self.headers,
            json=missing,
        )
        future = self.create_payload("future-date")
        future["payment_date"] = "2999-01-01"
        future_response = self.client.post(
            f"/api/invoices/{self.invoice.id}/payments",
            headers=self.headers,
            json=future,
        )

        self.assertEqual(missing_response.status_code, 422)
        self.assertEqual(future_response.status_code, 400)
        self.assertIn("future", future_response.json()["detail"].lower())

    def test_unreviewed_invoice_is_rejected(self):
        self.extraction.isReviewed = False
        self.db.commit()

        response = self.create_payment("unreviewed")

        self.assertEqual(response.status_code, 400)
        self.assertIn("reviewed", response.json()["detail"].lower())

    def test_missing_payment_and_invoice_return_404(self):
        missing_payment = self.client.get(
            "/api/payments/999999", headers=self.headers
        )
        missing_invoice = self.client.get(
            "/api/invoices/999999/payments", headers=self.headers
        )

        self.assertEqual(missing_payment.status_code, 404)
        self.assertEqual(missing_invoice.status_code, 404)

    def test_audit_failure_rolls_back_payment_creation(self):
        with patch(
            "app.services.payment_service.save_audit_log",
            side_effect=RuntimeError("audit failure"),
        ):
            response = self.create_payment("audit-rollback")

        self.assertEqual(response.status_code, 500)
        self.db.expire_all()
        self.assertEqual(self.db.query(Payment).count(), 0)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("0.00"))
        self.assertEqual(self.invoice.paymentStatus, "unpaid")
        self.assertEqual(self.db.query(AuditLog).count(), 0)
