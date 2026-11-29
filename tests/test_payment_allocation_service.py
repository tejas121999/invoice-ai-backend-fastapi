import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation
from app.models.user import User
from app.services.payment_allocation_service import (
    get_payment_allocation_service,
    get_validated_payment_allocation_pair,
    list_eligible_allocations_service,
    list_invoice_allocations_service,
    list_payment_allocations_service,
    validate_payment_allocation,
)


class PaymentAllocationServiceTests(unittest.TestCase):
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
            name="Allocation Operator",
            email="allocation-service@example.com",
            passwordHash="hash",
        )
        self.first_invoice = self.make_invoice("first")
        self.second_invoice = self.make_invoice("second")
        self.db.add_all([self.user, self.first_invoice, self.second_invoice])
        self.db.flush()
        self.first_extraction = self.make_extraction(
            self.first_invoice.id,
            "INV-001",
            "INR",
        )
        self.second_extraction = self.make_extraction(
            self.second_invoice.id,
            "INV-002",
            "INR",
        )
        self.db.add_all([self.first_extraction, self.second_extraction])
        self.db.flush()
        self.first_payment = self.make_payment(
            self.first_invoice,
            "successful-1",
            amount=Decimal("200.00"),
        )
        self.second_payment = self.make_payment(
            self.second_invoice,
            "successful-2",
            amount=Decimal("150.00"),
        )
        self.db.add_all([self.first_payment, self.second_payment])
        self.db.flush()
        self.first_allocation = self.make_allocation(
            self.first_payment,
            self.first_invoice,
            Decimal("75.00"),
        )
        self.second_allocation = self.make_allocation(
            self.second_payment,
            self.second_invoice,
            Decimal("60.00"),
        )
        self.db.add_all([self.first_allocation, self.second_allocation])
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
        invoice_number: str,
        currency: str,
    ) -> ExtractedInvoiceData:
        return ExtractedInvoiceData(
            invoiceId=invoice_id,
            invoiceNumber=invoice_number,
            vendorName="Vendor",
            totalAmount=Decimal("500.00"),
            currency=currency,
            isReviewed=True,
            reviewedFieldsJson={"currency": currency, "totalAmount": "500.00"},
        )

    def make_payment(
        self,
        invoice: Invoice,
        key: str,
        *,
        amount: Decimal = Decimal("100.00"),
        currency: str = "INR",
    ) -> Payment:
        return Payment(
            invoiceId=invoice.id,
            amount=amount,
            currency=currency,
            idempotencyKey=key,
            createdBy=self.user.id,
            attemptedAt=datetime(2026, 11, 29, 8, 0),
            statusUpdatedAt=datetime(2026, 11, 29, 8, 0),
            paymentDate=date(2026, 11, 28),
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

    def test_retrieves_existing_allocation(self):
        allocation = get_payment_allocation_service(
            self.db,
            self.first_allocation.id,
        )

        self.assertEqual(allocation.id, self.first_allocation.id)
        self.assertEqual(allocation.allocatedAmount, Decimal("75.00"))

    def test_allocation_not_found(self):
        with self.assertRaises(HTTPException) as error:
            get_payment_allocation_service(self.db, 999999)

        self.assertEqual(error.exception.status_code, 404)

    def test_lists_allocations_by_invoice(self):
        extra = self.make_allocation(
            self.first_payment,
            self.first_invoice,
            Decimal("25.00"),
        )
        self.db.add(extra)
        self.db.commit()

        allocations = list_invoice_allocations_service(
            self.db,
            self.first_invoice.id,
        )

        self.assertEqual(
            [allocation.id for allocation in allocations],
            [self.first_allocation.id, extra.id],
        )

    def test_lists_allocations_by_payment(self):
        allocations = list_payment_allocations_service(
            self.db,
            self.first_payment.id,
        )

        self.assertEqual(
            [allocation.id for allocation in allocations],
            [self.first_allocation.id],
        )

    def test_retrieves_valid_allocation_pair(self):
        result = get_validated_payment_allocation_pair(
            self.db,
            self.first_allocation.id,
            self.second_allocation.id,
        )

        self.assertTrue(result["found"])
        self.assertTrue(result["eligible"])
        self.assertEqual(
            result["allocation_ids"],
            [self.first_allocation.id, self.second_allocation.id],
        )
        self.assertEqual(
            [allocation.id for allocation in result["allocations"]],
            [self.first_allocation.id, self.second_allocation.id],
        )
        self.assertTrue(all(item["eligible"] for item in result["validations"]))

    def test_missing_first_allocation_returns_clear_not_found_result(self):
        result = get_validated_payment_allocation_pair(
            self.db,
            999998,
            self.second_allocation.id,
        )

        self.assertFalse(result["found"])
        self.assertFalse(result["eligible"])
        self.assertEqual(result["missing_allocation_ids"], [999998])
        self.assertIsNone(result["first_allocation"])
        self.assertTrue(result["validations"][1]["eligible"])

    def test_missing_second_allocation_returns_clear_not_found_result(self):
        result = get_validated_payment_allocation_pair(
            self.db,
            self.first_allocation.id,
            999999,
        )

        self.assertFalse(result["found"])
        self.assertFalse(result["eligible"])
        self.assertEqual(result["missing_allocation_ids"], [999999])
        self.assertIsNone(result["second_allocation"])
        self.assertTrue(result["validations"][0]["eligible"])

    def test_rejects_mismatched_payment_and_allocation_invoice(self):
        mismatched = self.make_allocation(
            self.first_payment,
            self.second_invoice,
            Decimal("20.00"),
        )
        self.db.add(mismatched)
        self.db.commit()

        result = get_validated_payment_allocation_pair(
            self.db,
            mismatched.id,
            self.second_allocation.id,
        )

        first_validation = result["validations"][0]
        self.assertFalse(first_validation["eligible"])
        self.assertIn(
            "Allocation invoiceId must match the associated payment invoiceId.",
            first_validation["errors"],
        )

    def test_lists_active_but_excludes_voided_payments(self):
        self.assertEqual(len(list_eligible_allocations_service(self.db)), 2)
        self.first_payment.voidedBy = self.user.id
        self.first_payment.voidReason = "Incorrect entry"
        self.first_payment.voidedAt = datetime(2026, 11, 29, 12)
        self.db.commit()

        allocations = list_eligible_allocations_service(self.db)

        self.assertEqual(
            [allocation.id for allocation in allocations],
            [self.second_allocation.id],
        )

    def test_rejects_voided_payment(self):
        self.first_payment.voidedBy = self.user.id
        self.first_payment.voidReason = "Incorrect entry"
        self.first_payment.voidedAt = datetime(2026, 11, 29, 12)
        self.db.commit()

        result = get_validated_payment_allocation_pair(
            self.db,
            self.first_allocation.id,
            self.second_allocation.id,
        )

        self.assertFalse(result["validations"][0]["payment_active"])
        self.assertFalse(result["validations"][0]["eligible"])
        reverse = get_validated_payment_allocation_pair(
            self.db, self.second_allocation.id, self.first_allocation.id
        )
        self.assertFalse(reverse["eligible"])
        self.assertIsNotNone(self.db.get(PaymentAllocation, self.first_allocation.id))

    def test_accepts_active_payment(self):
        result = get_validated_payment_allocation_pair(
            self.db,
            self.first_allocation.id,
            self.second_allocation.id,
        )

        self.assertTrue(result["validations"][0]["payment_active"])
        self.assertTrue(result["validations"][0]["eligible"])

    def test_legacy_status_payments_are_ineligible(self):
        for legacy_status in ("pending", "failed", "successful"):
            self.first_payment.status = legacy_status
            self.db.commit()
            self.assertNotIn(self.first_allocation, list_eligible_allocations_service(self.db))
            for ids in ((self.first_allocation.id, self.second_allocation.id),
                        (self.second_allocation.id, self.first_allocation.id)):
                self.assertFalse(get_validated_payment_allocation_pair(self.db, *ids)["eligible"])

    def test_rejects_non_positive_allocation_amount(self):
        for amount in (Decimal("0.00"), Decimal("-0.01")):
            with self.subTest(amount=amount):
                allocation = self.make_allocation(
                    self.first_payment,
                    self.first_invoice,
                    amount,
                )
                allocation.payment = self.first_payment
                allocation.invoice = self.first_invoice

                result = validate_payment_allocation(
                    allocation,
                    invoice_currency="INR",
                )

                self.assertFalse(result["amount_valid"])
                self.assertFalse(result["eligible"])

    def test_rejects_allocation_exceeding_payment_amount(self):
        excessive = self.make_allocation(
            self.first_payment,
            self.first_invoice,
            Decimal("200.01"),
        )
        self.db.add(excessive)
        self.db.commit()

        result = get_validated_payment_allocation_pair(
            self.db,
            excessive.id,
            self.second_allocation.id,
        )

        self.assertFalse(result["validations"][0]["amount_valid"])
        self.assertFalse(result["eligible"])

    def test_rejects_currency_mismatch_when_invoice_currency_exists(self):
        self.first_extraction.reviewedFieldsJson = {"currency": "USD"}
        self.db.commit()

        result = get_validated_payment_allocation_pair(
            self.db,
            self.first_allocation.id,
            self.second_allocation.id,
        )

        self.assertFalse(result["validations"][0]["currency_valid"])
        self.assertFalse(result["eligible"])

    def test_missing_unreviewed_or_mismatched_reviewed_currency_is_rejected(self):
        for reviewed, fields in ((False, {"currency": "INR"}), (True, {}),
                                 (True, {"currency": "USD"})):
            self.first_extraction.isReviewed = reviewed
            self.first_extraction.reviewedFieldsJson = fields
            self.db.commit()
            self.assertNotIn(self.first_allocation, list_eligible_allocations_service(self.db))
            self.assertFalse(get_validated_payment_allocation_pair(
                self.db, self.first_allocation.id, self.second_allocation.id
            )["eligible"])

    def test_missing_and_future_payment_dates_are_rejected(self):
        for value in (None, date.today() + timedelta(days=1)):
            self.first_payment.paymentDate = value
            self.db.commit()
            self.assertNotIn(self.first_allocation, list_eligible_allocations_service(self.db))
            self.assertFalse(get_validated_payment_allocation_pair(
                self.db, self.first_allocation.id, self.second_allocation.id
            )["eligible"])

    def test_same_allocation_cannot_form_a_pair(self):
        result = get_validated_payment_allocation_pair(
            self.db, self.first_allocation.id, self.first_allocation.id
        )
        self.assertTrue(result["found"])
        self.assertFalse(result["eligible"])
        self.assertIn("different", result["errors"][0]["message"])

    def test_missing_payment_and_invoice_are_ineligible(self):
        for missing in ("payment", "invoice"):
            allocation = self.make_allocation(self.first_payment, self.first_invoice, Decimal("10"))
            allocation.payment = self.first_payment if missing != "payment" else None
            allocation.invoice = self.first_invoice if missing != "invoice" else None
            result = validate_payment_allocation(allocation, invoice_currency="INR")
            self.assertFalse(result[f"{missing}_valid"])
            self.assertFalse(result["eligible"])

    def test_invalid_payment_values_are_ineligible(self):
        allocation = self.make_allocation(self.first_payment, self.first_invoice, Decimal("10"))
        allocation.payment = self.first_payment
        allocation.invoice = self.first_invoice
        for attribute, value in (("amount", Decimal("0")), ("currency", " "),
                                 ("paymentDate", "not-a-date")):
            original = getattr(self.first_payment, attribute)
            setattr(self.first_payment, attribute, value)
            with self.subTest(attribute=attribute):
                self.assertFalse(validate_payment_allocation(
                    allocation, invoice_currency="INR"
                )["eligible"])
            setattr(self.first_payment, attribute, original)

    def test_same_invoice_partial_full_and_overpaid_payments_remain_independent(self):
        extra = self.make_payment(self.first_invoice, "extra-payment", amount=Decimal("400"))
        self.db.add(extra)
        self.db.flush()
        allocation = self.make_allocation(extra, self.first_invoice, Decimal("400"))
        self.db.add(allocation)
        self.db.commit()
        for status in ("partially_paid", "paid", "overpaid"):
            self.first_invoice.paymentStatus = status
            self.db.commit()
            eligible = {item.id for item in list_eligible_allocations_service(self.db)}
            self.assertIn(self.first_allocation.id, eligible)
            self.assertIn(allocation.id, eligible)
            self.assertTrue(get_validated_payment_allocation_pair(
                self.db, self.first_allocation.id, allocation.id
            )["eligible"])

    def test_read_operations_do_not_modify_records(self):
        original = (
            self.first_allocation.paymentId,
            self.first_allocation.invoiceId,
            self.first_allocation.allocatedAmount,
            self.first_payment.status,
            self.first_extraction.currency,
        )

        get_payment_allocation_service(self.db, self.first_allocation.id)
        list_invoice_allocations_service(self.db, self.first_invoice.id)
        list_payment_allocations_service(self.db, self.first_payment.id)
        get_validated_payment_allocation_pair(
            self.db,
            self.first_allocation.id,
            self.second_allocation.id,
        )

        self.assertFalse(self.db.new)
        self.assertFalse(self.db.dirty)
        self.assertFalse(self.db.deleted)
        self.assertEqual(
            (
                self.first_allocation.paymentId,
                self.first_allocation.invoiceId,
                self.first_allocation.allocatedAmount,
                self.first_payment.status,
                self.first_extraction.currency,
            ),
            original,
        )


if __name__ == "__main__":
    unittest.main()
