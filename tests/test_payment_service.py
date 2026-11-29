import os
import threading
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.invoice import Invoice
from app.models.audit_log import AuditLog
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation
from app.models.user import User
from app.repositories.payment_repository import get_invoice_payment_attempts
from app.services.payment_service import (
    create_payment,
    record_payment,
    void_payment,
    _recalculate_invoice_payment_summary,
    _duplicate_warnings,
)


class PaymentServiceTests(unittest.TestCase):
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
            name="Operator",
            email="operator@example.com",
            passwordHash="hash",
        )
        self.invoice = Invoice(
            fileName="invoice.pdf",
            filePath="uploads/invoice.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus="reviewed",
        )
        self.db.add_all([self.user, self.invoice])
        self.db.flush()
        self.extraction = ExtractedInvoiceData(
            invoiceId=self.invoice.id,
            invoiceNumber="INV-001",
            vendorName="Vendor",
            totalAmount=Decimal("1000.00"),
            currency="INR",
            isReviewed=True,
            reviewedFieldsJson={"totalAmount": "1000.00", "currency": "INR"},
        )
        self.db.add(self.extraction)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def create_attempt(
        self,
        key: str,
        amount=Decimal("250.00"),
        currency="INR",
        confirm_overpayment=False,
    ):
        return create_payment(
            self.db,
            invoice_id=self.invoice.id,
            amount=amount,
            currency=currency,
            idempotency_key=key,
            authenticated_user_id=self.user.id,
            payment_date=date(2026, 11, 28),
            confirm_overpayment=confirm_overpayment,
        )

    def create_attempt_for_invoice(self, invoice_id: int, key: str):
        return create_payment(
            self.db,
            invoice_id=invoice_id,
            amount=Decimal("250.00"),
            currency="INR",
            idempotency_key=key,
            authenticated_user_id=self.user.id,
            payment_date=date(2026, 11, 28),
        )

    def assert_http_status(self, expected: int, callback) -> None:
        with self.assertRaises(HTTPException) as error:
            callback()
        self.assertEqual(error.exception.status_code, expected)

    def test_creates_active_payment_and_matching_allocation(self):
        payment = self.create_attempt("payment-1")

        self.assertEqual(payment.paymentDate, date(2026, 11, 28))
        self.assertEqual(payment.invoiceId, self.invoice.id)
        self.assertEqual(payment.amount, Decimal("250.00"))
        self.assertIsNone(payment.status)
        self.assertIsNone(payment.successfulAt)
        self.assertIsNone(payment.paymentRunId)
        self.assertIsNone(payment.voidedAt)
        allocation = payment.allocations[0]
        self.assertEqual(allocation.paymentId, payment.id)
        self.assertEqual(allocation.invoiceId, self.invoice.id)
        self.assertEqual(allocation.allocatedAmount, payment.amount)
        self.assertEqual(len(get_invoice_payment_attempts(self.db, self.invoice.id)), 1)

    def test_multiple_payments_are_preserved(self):
        first = self.create_attempt("payment-1")
        second = self.create_attempt("payment-2")

        payments = get_invoice_payment_attempts(self.db, self.invoice.id)
        self.assertEqual([payment.id for payment in payments], [first.id, second.id])
        self.assertEqual(
            [payment.voidedAt for payment in payments],
            [None, None],
        )

    def test_multiple_partial_payments_recalculate_summary(self):
        self.create_attempt("payment-1", Decimal("400.00"))
        self.create_attempt("payment-2", Decimal("350.00"))

        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("750.00"))
        self.assertEqual(self.invoice.paymentStatus, "partially_paid")
        self.assertIsNotNone(self.invoice.lastPaymentAt)

    def test_overpayment_is_not_blocked(self):
        self.create_attempt("payment-1", Decimal("1000.00"))
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paymentStatus, "paid")
        self.assertEqual(self.invoice.paidAmount, Decimal("1000.00"))

        self.create_attempt("payment-2", Decimal("100.00"), confirm_overpayment=True)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paymentStatus, "overpaid")
        self.assertEqual(self.invoice.paidAmount, Decimal("1100.00"))

    def test_summary_excludes_voided_payment_and_uses_actual_dates(self):
        older = self.create_attempt("older", Decimal("300.00"))
        newer = create_payment(
            self.db, invoice_id=self.invoice.id, amount=Decimal("700.00"),
            currency="INR", payment_date=date(2026, 11, 29),
            idempotency_key="newer", authenticated_user_id=self.user.id,
        )
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("1000.00"))
        self.assertEqual(self.invoice.lastPaymentAt, datetime(2026, 11, 29))
        newer.voidedBy = self.user.id
        newer.voidReason = "Incorrect entry"
        newer.voidedAt = datetime(2026, 11, 29, 12)
        self.db.flush()
        _recalculate_invoice_payment_summary(self.db, self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("300.00"))
        self.assertEqual(self.invoice.lastPaymentAt, datetime(2026, 11, 28))
        older.voidedBy = self.user.id
        older.voidReason = "Incorrect entry"
        older.voidedAt = datetime(2026, 11, 29, 12)
        self.db.flush()
        _recalculate_invoice_payment_summary(self.db, self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("0.00"))
        self.assertIsNone(self.invoice.lastPaymentAt)

    def test_last_payment_date_uses_actual_date_not_creation_order(self):
        create_payment(
            self.db, invoice_id=self.invoice.id, amount=Decimal("100"),
            currency="INR", payment_date=date(2026, 11, 28),
            idempotency_key="later-date", authenticated_user_id=self.user.id,
        )
        create_payment(
            self.db, invoice_id=self.invoice.id, amount=Decimal("100"),
            currency="INR", payment_date=date(2026, 11, 20),
            idempotency_key="earlier-date", authenticated_user_id=self.user.id,
        )
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.lastPaymentAt, datetime(2026, 11, 28))

    def test_duplicate_rules_require_matching_currency_amount_and_date(self):
        payment = self.create_attempt("first", Decimal("100"))
        for amount, currency, day in (
            (Decimal("101"), "INR", date(2026, 11, 28)),
            (Decimal("100"), "USD", date(2026, 11, 28)),
            (Decimal("100"), "INR", date(2026, 11, 27)),
        ):
            with self.subTest(amount=amount, currency=currency, day=day):
                warnings = _duplicate_warnings(
                    [payment], amount=amount, currency=currency,
                    payment_date=day, reference=" ",
                )
                self.assertEqual(warnings, [])
        warnings = _duplicate_warnings(
            [payment], amount=Decimal("100"), currency="INR",
            payment_date=date(2026, 11, 28), reference=" ",
        )
        self.assertEqual([w.reason for w in warnings], ["EXACT_AMOUNT_CURRENCY_DATE"])
        payment.paymentReference = "Matching"
        self.assertEqual(
            _duplicate_warnings(
                [payment], amount=Decimal("101"), currency="USD",
                payment_date=date(2026, 11, 28), reference=" matching ",
            ),
            [],
        )

    def test_duplicate_detection_is_limited_to_invoice(self):
        other = Invoice(
            fileName="other.pdf", filePath="uploads/other.pdf",
            processingStatus="reviewed",
        )
        self.db.add(other)
        self.db.flush()
        self.db.add(ExtractedInvoiceData(
            invoiceId=other.id, totalAmount=Decimal("1000"),
            currency="INR", isReviewed=True,
            reviewedFieldsJson={"totalAmount": "1000.00", "currency": "INR"},
        ))
        self.db.commit()
        self.create_attempt_for_invoice(other.id, "other")
        result = record_payment(
            self.db, invoice_id=self.invoice.id, amount=Decimal("250"),
            currency="INR", payment_date=date(2026, 11, 28),
            idempotency_key="this", authenticated_user_id=self.user.id,
        )
        self.assertEqual(result.duplicate_warnings, [])

    def test_duplicate_idempotency_request_returns_existing_payment(self):
        first = self.create_attempt("same-request")
        repeated = self.create_attempt("same-request")

        self.assertEqual(first.id, repeated.id)
        self.assertEqual(len(get_invoice_payment_attempts(self.db, self.invoice.id)), 1)

        self.assert_http_status(
            409,
            lambda: self.create_attempt("same-request", Decimal("500.00")),
        )

    def test_payment_date_is_required_and_future_dates_are_rejected(self):
        self.assert_http_status(
            400,
            lambda: create_payment(
                self.db,
                invoice_id=self.invoice.id,
                amount=Decimal("100.00"),
                currency="INR",
                payment_date=None,
                idempotency_key="missing-date",
                authenticated_user_id=self.user.id,
            ),
        )
        self.assert_http_status(
            400,
            lambda: create_payment(
                self.db,
                invoice_id=self.invoice.id,
                amount=Decimal("100.00"),
                currency="INR",
                payment_date=date.today().replace(year=date.today().year + 1),
                idempotency_key="future-date",
                authenticated_user_id=self.user.id,
            ),
        )

    def test_invalid_payment_amounts_are_rejected(self):
        for amount in (Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")):
            with self.subTest(amount=amount):
                self.assert_http_status(
                    400,
                    lambda amount=amount: create_payment(
                        self.db,
                        invoice_id=self.invoice.id,
                        amount=amount,
                        currency="INR",
                        payment_date=date(2026, 11, 28),
                        idempotency_key=f"invalid-{amount}",
                        authenticated_user_id=self.user.id,
                    ),
                )

    def test_missing_invoice_is_rejected(self):
        self.assert_http_status(
            404,
            lambda: self.create_attempt_for_invoice(999999, "missing-invoice"),
        )

    def test_reference_is_optional_and_creation_is_audited(self):
        payment = create_payment(
            self.db,
            invoice_id=self.invoice.id,
            amount=Decimal("100.00"),
            currency="INR",
            payment_date=date(2026, 11, 28),
            idempotency_key="optional-reference",
            authenticated_user_id=self.user.id,
        )

        self.assertIsNone(payment.paymentReference)
        audit = self.db.query(AuditLog).filter(
            AuditLog.entity == "Payment",
            AuditLog.entityId == payment.id,
            AuditLog.action == "CREATE",
        ).one()
        self.assertEqual(audit.performedBy, self.user.id)
        self.assertEqual(audit.newData["paymentDate"], "2026-11-28")

    def test_currency_must_match_reviewed_invoice_currency(self):
        self.assert_http_status(
            400,
            lambda: self.create_attempt("wrong-currency", currency="USD"),
        )

    def test_unreviewed_invoice_is_rejected(self):
        self.extraction.isReviewed = False
        self.db.commit()

        self.assert_http_status(
            400,
            lambda: self.create_attempt("unreviewed-invoice"),
        )

    def test_missing_reviewed_currency_is_rejected(self):
        self.extraction.reviewedFieldsJson = {"totalAmount": "1000.00"}
        self.db.commit()

        self.assert_http_status(
            400,
            lambda: self.create_attempt("missing-currency"),
        )

    def test_allocation_failure_rolls_back_payment(self):
        with patch(
            "app.services.payment_service.create_payment_allocation",
            side_effect=RuntimeError("allocation failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.create_attempt("allocation-rollback")

        self.db.expire_all()
        self.assertEqual(get_invoice_payment_attempts(self.db, self.invoice.id), [])
        self.assertEqual(self.db.query(PaymentAllocation).count(), 0)
        self.assertEqual(self.db.query(AuditLog).count(), 0)

    def test_audit_failure_rolls_back_payment_and_allocation(self):
        with patch(
            "app.services.payment_service.save_audit_log",
            side_effect=RuntimeError("audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.create_attempt("audit-rollback")

        self.db.expire_all()
        self.assertEqual(get_invoice_payment_attempts(self.db, self.invoice.id), [])
        self.assertEqual(self.db.query(PaymentAllocation).count(), 0)
        self.assertEqual(self.db.query(AuditLog).count(), 0)

    def test_unexpected_creation_error_rolls_back_transaction(self):
        with patch(
            "app.services.payment_service.create_payment_record",
            side_effect=RuntimeError("unexpected creation failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.create_attempt("rollback-attempt")

        self.db.expire_all()
        self.assertEqual(
            get_invoice_payment_attempts(self.db, self.invoice.id),
            [],
        )

    def test_summary_failure_rolls_back_payment_creation(self):
        with patch(
            "app.services.payment_service._recalculate_invoice_payment_summary",
            side_effect=RuntimeError("summary failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.create_attempt("payment-1")

        self.db.expire_all()
        self.assertEqual(get_invoice_payment_attempts(self.db, self.invoice.id), [])
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("0.00"))
        self.assertEqual(self.invoice.paymentStatus, "unpaid")

    def test_void_requires_reviewed_financials_if_other_payments_remain(self):
        first = self.create_attempt("financials-first")
        self.create_attempt("financials-second")
        self.extraction.isReviewed = False
        self.db.commit()
        self.assert_http_status(
            400,
            lambda: void_payment(
                self.db, first.id, reason="Correction", authenticated_user_id=self.user.id
            ),
        )
        self.db.refresh(first)
        self.db.refresh(self.invoice)
        self.assertIsNone(first.voidedAt)
        self.assertEqual(self.invoice.paidAmount, Decimal("500.00"))
        self.assertEqual(self.db.query(AuditLog).filter_by(action="VOID").count(), 0)

    def test_void_last_payment_does_not_require_reviewed_financials(self):
        payment = self.create_attempt("financials-last")
        self.extraction.isReviewed = False
        self.db.commit()
        void_payment(self.db, payment.id, reason="Correction", authenticated_user_id=self.user.id)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.paidAmount, Decimal("0"))
        self.assertEqual(self.invoice.paymentStatus, "unpaid")
        self.assertIsNone(self.invoice.lastPaymentAt)


@unittest.skipUnless(
    os.environ.get("PAYMENT_TEST_DATABASE_URL"),
    "PostgreSQL concurrency tests require PAYMENT_TEST_DATABASE_URL",
)
class PostgreSQLPaymentConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(os.environ["PAYMENT_TEST_DATABASE_URL"])
        if self.engine.dialect.name != "postgresql":
            self.skipTest("PAYMENT_TEST_DATABASE_URL must use PostgreSQL")
        self.Session = sessionmaker(bind=self.engine)
        unique = uuid.uuid4().hex
        self.user = User(
            name="Concurrency Operator",
            email=f"concurrency-{unique}@example.com",
            passwordHash="hash",
        )
        self.invoice = Invoice(
            fileName=f"concurrency-{unique}.pdf",
            filePath=f"uploads/concurrency-{unique}.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus="reviewed",
        )
        with self.Session() as db:
            db.add_all([self.user, self.invoice])
            db.flush()
            self.extraction = ExtractedInvoiceData(
                invoiceId=self.invoice.id,
                invoiceNumber=f"CONCURRENT-{unique}",
                vendorName="Concurrency Vendor",
                totalAmount=Decimal("1000.00"),
                currency="INR",
                isReviewed=True,
                reviewedFieldsJson={"totalAmount": "1000.00", "currency": "INR"},
            )
            db.add(self.extraction)
            db.commit()
            self.user_id = self.user.id
            self.invoice_id = self.invoice.id

    def tearDown(self):
        with self.Session() as db:
            for payment in db.query(Payment).filter(Payment.invoiceId == self.invoice_id).all():
                db.delete(payment)
            db.flush()
            extraction = db.query(ExtractedInvoiceData).filter(
                ExtractedInvoiceData.invoiceId == self.invoice_id
            ).first()
            invoice = db.query(Invoice).filter(Invoice.id == self.invoice_id).first()
            user = db.query(User).filter(User.id == self.user_id).first()
            if extraction is not None:
                db.delete(extraction)
            if invoice is not None:
                db.delete(invoice)
            if user is not None:
                db.delete(user)
            db.commit()
        self.engine.dispose()

    def create_attempt(self, key: str, amount: Decimal) -> int:
        with self.Session() as db:
            payment = create_payment(
                db,
                invoice_id=self.invoice_id,
                amount=amount,
                currency="INR",
                payment_date=date.today(),
                idempotency_key=key,
                authenticated_user_id=self.user_id,
            )
            return payment.id

    def test_concurrent_creations_preserve_complete_invoice_summary(self):
        barrier = threading.Barrier(2)

        def create(key: str, amount: Decimal) -> int:
            barrier.wait()
            return self.create_attempt(key, amount)

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(
                    create,
                    f"first-{uuid.uuid4().hex}",
                    Decimal("400.00"),
                ),
                executor.submit(
                    create,
                    f"second-{uuid.uuid4().hex}",
                    Decimal("350.00"),
                ),
            ]
            for future in futures:
                future.result()

        with self.Session() as db:
            invoice = db.query(Invoice).filter(Invoice.id == self.invoice_id).one()
            self.assertEqual(invoice.paidAmount, Decimal("750.00"))
            self.assertEqual(invoice.paymentStatus, "partially_paid")

    def test_concurrent_voids_create_one_audit(self):
        payment_id = self.create_attempt(f"void-{uuid.uuid4().hex}", Decimal("250.00"))
        barrier = threading.Barrier(2)

        def void():
            with self.Session() as db:
                barrier.wait(timeout=10)
                try:
                    void_payment(
                        db, payment_id, reason="Concurrent correction",
                        authenticated_user_id=self.user_id,
                    )
                    return 200
                except HTTPException as exc:
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [executor.submit(void) for _ in range(2)]
            self.assertEqual(sorted(f.result() for f in results), [200, 409])
        with self.Session() as db:
            self.assertEqual(db.query(AuditLog).filter_by(
                entity="Payment", entityId=payment_id, action="VOID"
            ).count(), 1)
            self.assertEqual(db.query(PaymentAllocation).filter_by(paymentId=payment_id).count(), 1)
            self.assertEqual(db.get(Invoice, self.invoice_id).paidAmount, Decimal("0"))

    def test_concurrent_overpayments_require_confirmation(self):
        barrier = threading.Barrier(2)

        def create(key):
            with self.Session() as db:
                barrier.wait(timeout=10)
                try:
                    return record_payment(
                        db, invoice_id=self.invoice_id, amount=Decimal("600.00"),
                        currency="INR", payment_date=date.today(),
                        idempotency_key=key, authenticated_user_id=self.user_id,
                    )
                except HTTPException as exc:
                    return exc

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(create, [uuid.uuid4().hex, uuid.uuid4().hex]))
        errors = [item for item in results if isinstance(item, HTTPException)]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].status_code, 409)
        self.assertEqual(errors[0].detail["code"], "OVERPAYMENT_CONFIRMATION_REQUIRED")
        self.assertEqual(
            Decimal(errors[0].detail["existing_active_paid_amount"]), Decimal("600")
        )
        self.assertEqual(len(errors[0].detail["duplicate_warnings"]), 1)
        with self.Session() as db:
            self.assertEqual(
                db.query(Payment).filter(Payment.invoiceId == self.invoice_id).count(), 1
            )

if __name__ == "__main__":
    unittest.main()
