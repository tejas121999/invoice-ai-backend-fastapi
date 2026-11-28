import unittest
from datetime import timedelta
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
from app.models.user import User
from app.routers import payment_router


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
        )
        self.db.add(self.extraction)
        self.db.commit()

        app = FastAPI()
        app.include_router(payment_router.router)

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
            ("patch", "/api/payments/999999/status", {
                "json": {"status": "successful"},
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
        self.assertEqual(payload["invoiceId"], self.invoice.id)
        self.assertEqual(payload["createdBy"], self.actor.id)
        self.assertNotIn("created_by", payload)
        self.assertEqual(self.invoice.uploadedBy, self.uploader.id)

        uploader_headers = {
            "Authorization": f"Bearer {create_access_token(self.uploader.id)}"
        }
        detail = self.client.get(
            f"/api/payments/{payload['id']}", headers=uploader_headers
        )
        listing = self.client.get(
            f"/api/invoices/{self.invoice.id}/payments",
            headers=uploader_headers,
        )

        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["id"], payload["id"])
        self.assertEqual(listing.status_code, 200)
        self.assertEqual([item["id"] for item in listing.json()], [payload["id"]])

    def test_status_update_records_authenticated_actor_and_preserves_creator(self):
        payment_id = self.create_payment("status-audit").json()["id"]
        original_creator = self.db.query(Payment).filter(
            Payment.id == payment_id
        ).one().createdBy

        response = self.client.patch(
            f"/api/payments/{payment_id}/status",
            headers=self.headers,
            json={"status": "successful", "payment_reference": "SETTLED-1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "successful")
        payment = self.db.query(Payment).filter(Payment.id == payment_id).one()
        self.assertEqual(payment.createdBy, original_creator)
        audit = self.db.query(AuditLog).filter(
            AuditLog.entity == "Payment",
            AuditLog.entityId == payment_id,
            AuditLog.action == "STATUS_CHANGE",
        ).one()
        self.assertEqual(audit.performedBy, self.actor.id)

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
        self.assertEqual(first.json()["id"], repeated.json()["id"])
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            self.db.query(Payment).filter(Payment.idempotencyKey == "idempotent-api").count(),
            1,
        )

    def test_unreviewed_invoice_is_rejected(self):
        self.extraction.isReviewed = False
        self.db.commit()

        response = self.create_payment("unreviewed")

        self.assertEqual(response.status_code, 400)
        self.assertIn("reviewed", response.json()["detail"].lower())

    def test_invalid_and_terminal_status_transitions_are_rejected(self):
        payment_id = self.create_payment("transitions").json()["id"]
        pending_update = self.client.patch(
            f"/api/payments/{payment_id}/status",
            headers=self.headers,
            json={"status": "pending"},
        )
        completed = self.client.patch(
            f"/api/payments/{payment_id}/status",
            headers=self.headers,
            json={"status": "successful"},
        )
        repeated = self.client.patch(
            f"/api/payments/{payment_id}/status",
            headers=self.headers,
            json={"status": "failed"},
        )

        self.assertEqual(pending_update.status_code, 422)
        self.assertEqual(completed.status_code, 200)
        self.assertEqual(repeated.status_code, 400)

    def test_missing_payment_and_invoice_return_404(self):
        missing_payment = self.client.get(
            "/api/payments/999999", headers=self.headers
        )
        missing_invoice = self.client.get(
            "/api/invoices/999999/payments", headers=self.headers
        )

        self.assertEqual(missing_payment.status_code, 404)
        self.assertEqual(missing_invoice.status_code, 404)

    def test_audit_failure_rolls_back_payment_update(self):
        payment_id = self.create_payment("audit-rollback").json()["id"]

        with patch(
            "app.services.payment_service.save_audit_log",
            side_effect=RuntimeError("audit failure"),
        ):
            response = self.client.patch(
                f"/api/payments/{payment_id}/status",
                headers=self.headers,
                json={"status": "successful"},
            )

        self.assertEqual(response.status_code, 500)
        self.db.expire_all()
        payment = self.db.query(Payment).filter(Payment.id == payment_id).one()
        self.db.refresh(self.invoice)
        self.assertEqual(payment.status, "pending")
        self.assertEqual(self.invoice.paidAmount, Decimal("0.00"))
        self.assertEqual(self.invoice.paymentStatus, "unpaid")
        self.assertEqual(
            self.db.query(AuditLog).filter(
                AuditLog.entity == "Payment",
                AuditLog.entityId == payment_id,
            ).count(),
            0,
        )
