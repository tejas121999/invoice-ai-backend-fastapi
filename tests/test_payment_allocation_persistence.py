import importlib.util
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.payment_allocation import PaymentAllocation
from app.models.user import User


class PaymentAllocationPersistenceTests(unittest.TestCase):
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
            email="allocation@example.com",
            passwordHash="hash",
        )
        self.invoice = Invoice(
            fileName="invoice.pdf",
            filePath="uploads/invoices/invoice.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus="reviewed",
        )
        self.db.add_all([self.user, self.invoice])
        self.db.flush()
        self.payment = Payment(
            invoiceId=self.invoice.id,
            amount=Decimal("125.50"),
            currency="INR",
            status="successful",
            idempotencyKey="allocation-attempt-001",
            createdBy=self.user.id,
            attemptedAt=datetime(2026, 11, 29, 8, 0),
            statusUpdatedAt=datetime(2026, 11, 29, 8, 0),
            successfulAt=datetime(2026, 11, 29, 8, 0),
        )
        self.db.add(self.payment)
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def make_allocation(self, **overrides) -> PaymentAllocation:
        values = {
            "paymentId": self.payment.id,
            "invoiceId": self.invoice.id,
            "allocatedAmount": Decimal("75.25"),
        }
        values.update(overrides)
        return PaymentAllocation(**values)

    def assert_allocation_integrity_error(self, allocation) -> None:
        self.db.add(allocation)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_creates_allocation_and_relates_to_payment_and_invoice(self):
        allocation = self.make_allocation()
        self.db.add(allocation)
        self.db.commit()
        self.db.refresh(allocation)

        self.assertEqual(allocation.paymentId, self.payment.id)
        self.assertEqual(allocation.invoiceId, self.invoice.id)
        self.assertEqual(allocation.allocatedAmount, Decimal("75.25"))
        self.assertIsNotNone(allocation.createdAt)
        self.assertIsNotNone(allocation.updatedAt)
        self.assertEqual(allocation.payment.id, self.payment.id)
        self.assertEqual(allocation.invoice.id, self.invoice.id)
        self.assertIn(allocation, self.payment.allocations)
        self.assertIn(allocation, self.invoice.allocations)

    def test_foreign_keys_are_enforced(self):
        self.assert_allocation_integrity_error(
            self.make_allocation(paymentId=999999)
        )
        self.assert_allocation_integrity_error(
            self.make_allocation(invoiceId=999999)
        )

    def test_allocated_amount_must_be_positive(self):
        for amount in (Decimal("0.00"), Decimal("-0.01")):
            with self.subTest(amount=amount):
                self.assert_allocation_integrity_error(
                    self.make_allocation(allocatedAmount=amount)
                )

    def test_allocated_amount_constraint_quotes_camel_case_column(self):
        constraint = next(
            constraint
            for constraint in PaymentAllocation.__table__.constraints
            if constraint.name
            == "ck_payment_allocations_allocated_amount_positive"
        )

        self.assertEqual(str(constraint.sqltext), '"allocatedAmount" > 0')

    def test_payment_run_id_is_nullable(self):
        payment = Payment(
            invoiceId=self.invoice.id,
            amount=Decimal("10.00"),
            currency="INR",
            status="pending",
            idempotencyKey="nullable-run-id",
            createdBy=self.user.id,
        )
        self.db.add(payment)
        self.db.commit()

        self.assertIsNone(payment.paymentRunId)

        payment.paymentRunId = "run-2026-11-29"
        self.db.commit()
        self.db.refresh(payment)
        self.assertEqual(payment.paymentRunId, "run-2026-11-29")

    def test_existing_payment_and_invoice_relationships_are_preserved(self):
        self.db.refresh(self.payment)
        self.db.refresh(self.invoice)

        self.assertEqual(self.payment.invoiceId, self.invoice.id)
        self.assertEqual(self.payment.invoice.id, self.invoice.id)
        self.assertIn(self.payment, self.invoice.payments)

    def test_deleting_payment_cascades_allocations(self):
        allocation = self.make_allocation()
        self.db.add(allocation)
        self.db.commit()
        allocation_id = allocation.id

        self.db.delete(self.payment)
        self.db.commit()

        self.assertIsNone(self.db.get(PaymentAllocation, allocation_id))

    def test_invoice_deletion_is_restricted_with_loaded_or_unloaded_history(self):
        allocation = self.make_allocation()
        self.db.add(allocation)
        self.db.commit()
        payment_id, allocation_id, invoice_id = self.payment.id, allocation.id, self.invoice.id
        for loaded in (False, True):
            with self.subTest(loaded=loaded):
                self.db.expire_all()
                invoice = self.db.get(Invoice, invoice_id)
                if loaded:
                    self.assertEqual(len(invoice.payments), 1)
                    self.assertEqual(len(invoice.allocations), 1)
                self.db.delete(invoice)
                with self.assertRaises(IntegrityError):
                    self.db.commit()
                self.db.rollback()
                self.assertIsNotNone(self.db.get(Invoice, invoice_id))
                self.assertIsNotNone(self.db.get(Payment, payment_id))
                self.assertIsNotNone(self.db.get(PaymentAllocation, allocation_id))

    def test_direct_invoice_deletion_cannot_remove_allocation_history(self):
        other_invoice = Invoice(
            fileName="other.pdf", filePath="uploads/other.pdf",
            fileType="application/pdf", uploadStatus="uploaded", processingStatus="reviewed",
        )
        self.db.add(other_invoice)
        self.db.flush()
        allocation = self.make_allocation(invoiceId=other_invoice.id)
        self.db.add(allocation)
        self.db.commit()
        invoice_id, allocation_id = other_invoice.id, allocation.id
        with self.assertRaises(IntegrityError):
            self.db.execute(text("DELETE FROM invoices WHERE id = :id"), {"id": invoice_id})
            self.db.commit()
        self.db.rollback()
        self.assertIsNotNone(self.db.get(Invoice, invoice_id))
        self.assertIsNotNone(self.db.get(PaymentAllocation, allocation_id))

    def test_invoice_without_payment_history_can_be_deleted(self):
        invoice = Invoice(
            fileName="empty.pdf", filePath="uploads/empty.pdf",
            fileType="application/pdf", uploadStatus="uploaded", processingStatus="reviewed",
        )
        self.db.add(invoice)
        self.db.commit()
        invoice_id = invoice.id
        self.db.delete(invoice)
        self.db.commit()
        self.assertIsNone(self.db.get(Invoice, invoice_id))


class PaymentAllocationMigrationTests(unittest.TestCase):
    def load_migration(self):
        migration_path = (
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "b6d4f7a9c201_add_payment_allocations.py"
        )
        spec = importlib.util.spec_from_file_location(
            "payment_allocation_migration",
            migration_path,
        )
        if spec is None or spec.loader is None:
            raise RuntimeError("Unable to load payment allocation migration")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        return migration

    def test_upgrade_preserves_payments_and_downgrade_is_reversible(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE invoices (id INTEGER PRIMARY KEY)"
            ))
            connection.execute(text(
                "CREATE TABLE payments (id INTEGER PRIMARY KEY, "
                "invoiceId INTEGER NOT NULL REFERENCES invoices(id))"
            ))
            connection.execute(text("INSERT INTO invoices (id) VALUES (10)"))
            connection.execute(text(
                "INSERT INTO payments (id, invoiceId) VALUES (20, 10)"
            ))

            context = MigrationContext.configure(connection)
            operations = Operations(context)
            migration = self.load_migration()
            original_op = migration.op
            migration.op = operations
            try:
                migration.upgrade()
                inspector = inspect(connection)
                payment_columns = {
                    column["name"]
                    for column in inspector.get_columns("payments")
                }
                self.assertIn("paymentRunId", payment_columns)
                self.assertIn("payment_allocations", inspector.get_table_names())
                check_constraints = inspect(connection).get_check_constraints(
                    "payment_allocations"
                )
                allocation_constraint = next(
                    constraint
                    for constraint in check_constraints
                    if constraint["name"]
                    == "ck_payment_allocations_allocated_amount_positive"
                )
                self.assertIn('"allocatedAmount"', allocation_constraint["sqltext"])
                self.assertEqual(
                    {
                        index["name"]
                        for index in inspector.get_indexes("payment_allocations")
                    },
                    {
                        "ix_payment_allocations_paymentId",
                        "ix_payment_allocations_invoiceId",
                    },
                )
                existing = connection.execute(text(
                    "SELECT id, invoiceId, paymentRunId FROM payments"
                )).mappings().one()
                self.assertEqual(existing["id"], 20)
                self.assertEqual(existing["invoiceId"], 10)
                self.assertIsNone(existing["paymentRunId"])

                migration.downgrade()
            finally:
                migration.op = original_op

            inspector = inspect(connection)
            self.assertNotIn("payment_allocations", inspector.get_table_names())
            self.assertNotIn(
                "paymentRunId",
                {column["name"] for column in inspector.get_columns("payments")},
            )
            remaining = connection.execute(text(
                "SELECT id, invoiceId FROM payments"
            )).mappings().one()
            self.assertEqual(remaining["id"], 20)
            self.assertEqual(remaining["invoiceId"], 10)

        engine.dispose()


if __name__ == "__main__":
    unittest.main()
