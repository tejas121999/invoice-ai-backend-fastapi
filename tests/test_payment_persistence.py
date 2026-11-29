import importlib.util
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.models.user import User


class PaymentPersistenceTests(unittest.TestCase):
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
            name="Payment Operator",
            email="payment@example.com",
            passwordHash="hash",
            role="operator",
        )
        self.invoice = Invoice(
            fileName="invoice.pdf",
            filePath="uploads/invoices/invoice.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus="reviewed",
        )
        self.db.add_all([self.user, self.invoice])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def make_payment(self, **overrides) -> Payment:
        values = {
            "invoiceId": self.invoice.id,
            "amount": Decimal("125.50"),
            "currency": "INR",
            "idempotencyKey": "attempt-001",
            "createdBy": self.user.id,
            "attemptedAt": datetime(2026, 11, 28, 12, 0),
            "statusUpdatedAt": datetime(2026, 11, 28, 12, 0),
        }
        values.update(overrides)
        return Payment(**values)

    def assert_integrity_error(self, payment: Payment) -> None:
        self.db.add(payment)
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()

    def test_payment_creation_and_invoice_relationship(self):
        payment = self.make_payment()
        self.db.add(payment)
        self.db.commit()
        self.db.refresh(payment)

        self.assertEqual(payment.invoiceId, self.invoice.id)
        self.assertEqual(payment.invoice.id, self.invoice.id)
        self.assertEqual(payment.creator.id, self.user.id)
        self.assertIsNone(payment.status)
        self.assertIsNone(Payment.__table__.c.status.default)

    def test_multiple_independent_attempts_for_one_invoice(self):
        first = self.make_payment(
            idempotencyKey="attempt-001",
            status="failed",
        )
        retry = self.make_payment(
            idempotencyKey="attempt-002",
            status="pending",
        )
        self.db.add_all([first, retry])
        self.db.commit()

        self.db.refresh(self.invoice)
        self.assertEqual(
            sorted(payment.idempotencyKey for payment in self.invoice.payments),
            ["attempt-001", "attempt-002"],
        )

    def test_only_approved_statuses_are_accepted(self):
        for index, status in enumerate(("pending", "successful", "failed")):
            with self.subTest(status=status):
                payment = self.make_payment(
                    idempotencyKey=f"valid-status-{index}",
                    status=status,
                )
                self.db.add(payment)
                self.db.commit()

        self.assert_integrity_error(
            self.make_payment(
                idempotencyKey="invalid-status",
                status="reversed",
            )
        )

    def test_amount_must_be_positive(self):
        for amount in (Decimal("0"), Decimal("-1.00")):
            with self.subTest(amount=amount):
                self.assert_integrity_error(
                    self.make_payment(
                        idempotencyKey=f"invalid-amount-{amount}",
                        amount=amount,
                    )
                )

    def test_idempotency_key_is_unique(self):
        self.db.add(self.make_payment(idempotencyKey="same-request"))
        self.db.commit()

        self.assert_integrity_error(
            self.make_payment(idempotencyKey="same-request")
        )

    def test_invoice_and_user_foreign_keys_are_enforced(self):
        self.assert_integrity_error(
            self.make_payment(
                invoiceId=999999,
                idempotencyKey="missing-invoice",
            )
        )
        self.assert_integrity_error(
            self.make_payment(
                createdBy=999999,
                idempotencyKey="missing-user",
            )
        )

    def test_new_invoice_has_payment_summary_defaults(self):
        self.db.refresh(self.invoice)

        self.assertEqual(self.invoice.paidAmount, Decimal("0.00"))
        self.assertEqual(self.invoice.paymentStatus, "unpaid")
        self.assertIsNone(self.invoice.lastPaymentAt)

    def test_simplified_payment_fields_are_optional_for_legacy_records(self):
        payment = self.make_payment()
        self.db.add(payment)
        self.db.commit()

        self.assertIsNone(payment.paymentDate)
        self.assertIsNone(payment.voidedAt)
        self.assertIsNone(payment.voidedBy)
        self.assertIsNone(payment.voidReason)

        payment.paymentDate = date(2026, 11, 29)
        self.db.commit()
        self.db.refresh(payment)
        self.assertEqual(payment.paymentDate, date(2026, 11, 29))

    def test_void_metadata_must_be_set_together(self):
        incomplete_states = (
            {"voidedAt": datetime(2026, 11, 29, 10, 0)},
            {"voidedBy": self.user.id},
            {"voidReason": "Recorded incorrectly"},
            {
                "voidedAt": datetime(2026, 11, 29, 10, 0),
                "voidedBy": self.user.id,
            },
        )
        for index, state in enumerate(incomplete_states):
            with self.subTest(state=state):
                self.assert_integrity_error(
                    self.make_payment(
                        idempotencyKey=f"incomplete-void-{index}",
                        **state,
                    )
                )

        payment = self.make_payment(
            idempotencyKey="complete-void",
            voidedAt=datetime(2026, 11, 29, 10, 0),
            voidedBy=self.user.id,
            voidReason="Recorded incorrectly",
        )
        self.db.add(payment)
        self.db.commit()
        self.db.refresh(payment)

        self.assertEqual(payment.voider.id, self.user.id)
        self.assertEqual(payment.voidReason, "Recorded incorrectly")

    def test_simplified_payment_indexes_are_declared(self):
        index_names = {
            index.name
            for index in Payment.__table__.indexes
        }

        self.assertIn("ix_payments_paymentDate", index_names)
        self.assertIn("ix_payments_invoiceId_voidedAt", index_names)


class PaymentMigrationTests(unittest.TestCase):
    def test_upgrade_preserves_existing_invoices_and_sets_defaults(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, "
                "name VARCHAR(255) NOT NULL, "
                "email VARCHAR(255) NOT NULL, "
                "passwordHash VARCHAR(255) NOT NULL)"
            ))
            connection.execute(text(
                "CREATE TABLE invoices (id INTEGER PRIMARY KEY, "
                "fileName VARCHAR(512) NOT NULL, "
                "filePath VARCHAR(1024) NOT NULL)"
            ))
            connection.execute(text(
                "INSERT INTO users (id, name, email, passwordHash) "
                "VALUES (1, 'Operator', 'operator@example.com', 'hash')"
            ))
            connection.execute(text(
                "INSERT INTO invoices (id, fileName, filePath) "
                "VALUES (10, 'existing.pdf', 'uploads/existing.pdf')"
            ))

            context = MigrationContext.configure(connection)
            operations = Operations(context)
            migration_path = (
                Path(__file__).resolve().parents[1]
                / "alembic"
                / "versions"
                / "7220ce4e703c_add_payment_persistence.py"
            )
            spec = importlib.util.spec_from_file_location(
                "payment_persistence_migration",
                migration_path,
            )
            if spec is None or spec.loader is None:
                raise RuntimeError("Unable to load payment migration")
            migration = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(migration)
            original_op = migration.op
            original_context = migration.context
            migration.op = operations
            migration.context = SimpleNamespace(is_offline_mode=lambda: False)
            try:
                migration.upgrade()
            finally:
                migration.op = original_op
                migration.context = original_context

            inspector = inspect(connection)
            columns = {
                column["name"]
                for column in inspector.get_columns("invoices")
            }
            self.assertTrue({
                "paidAmount",
                "paymentStatus",
                "lastPaymentAt",
            }.issubset(columns))
            self.assertIn("payments", inspector.get_table_names())

            row = connection.execute(text(
                "SELECT id, fileName, paidAmount, paymentStatus, "
                "lastPaymentAt FROM invoices WHERE id = 10"
            )).mappings().one()
            self.assertEqual(row["fileName"], "existing.pdf")
            self.assertEqual(Decimal(str(row["paidAmount"])), Decimal("0"))
            self.assertEqual(row["paymentStatus"], "unpaid")
            self.assertIsNone(row["lastPaymentAt"])

        engine.dispose()


class SimplifiedPaymentMigrationTests(unittest.TestCase):
    @staticmethod
    def load_migration():
        migration_path = (
            Path(__file__).resolve().parents[1]
            / "alembic"
            / "versions"
            / "c3f0a9b2d417_add_payment_date_and_void_metadata.py"
        )
        spec = importlib.util.spec_from_file_location(
            "simplified_payment_migration",
            migration_path,
        )
        if spec is None or spec.loader is None:
            raise RuntimeError("Unable to load simplified payment migration")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        return migration

    def test_upgrade_preserves_existing_payments_and_is_reversible(self):
        engine = create_engine("sqlite:///:memory:")

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(dbapi_connection, connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        migration = self.load_migration()
        self.assertEqual(migration.revision, "c3f0a9b2d417")
        self.assertEqual(migration.down_revision, "b6d4f7a9c201")

        with engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE users (id INTEGER PRIMARY KEY)"
            ))
            connection.execute(text(
                "CREATE TABLE invoices (id INTEGER PRIMARY KEY)"
            ))
            connection.execute(text(
                "CREATE TABLE payments ("
                "id INTEGER PRIMARY KEY, "
                '"invoiceId" INTEGER NOT NULL REFERENCES invoices(id))'
            ))
            connection.execute(text("INSERT INTO users (id) VALUES (1)"))
            connection.execute(text("INSERT INTO invoices (id) VALUES (10)"))
            connection.execute(text(
                'INSERT INTO payments (id, "invoiceId") VALUES (20, 10)'
            ))

            context = MigrationContext.configure(connection)
            operations = Operations(context)
            original_op = migration.op
            migration.op = operations
            upgraded = False
            try:
                migration.upgrade()
                upgraded = True

                inspector = inspect(connection)
                columns = {
                    column["name"]
                    for column in inspector.get_columns("payments")
                }
                self.assertTrue({
                    "paymentDate",
                    "voidedAt",
                    "voidedBy",
                    "voidReason",
                }.issubset(columns))
                index_names = {
                    index["name"]
                    for index in inspector.get_indexes("payments")
                }
                self.assertIn("ix_payments_paymentDate", index_names)
                self.assertIn("ix_payments_invoiceId_voidedAt", index_names)
                self.assertIn(
                    "ck_payments_void_state_consistent",
                    {
                        constraint["name"]
                        for constraint in inspector.get_check_constraints("payments")
                    },
                )
                self.assertIn(
                    "fk_payments_voidedBy_users",
                    {
                        key["name"]
                        for key in inspector.get_foreign_keys("payments")
                    },
                )

                existing = connection.execute(text(
                    'SELECT "paymentDate", "voidedAt", "voidedBy", '
                    '"voidReason" FROM payments WHERE id = 20'
                )).mappings().one()
                self.assertTrue(all(value is None for value in existing.values()))

                with self.assertRaises(IntegrityError):
                    connection.execute(text(
                        'UPDATE payments SET "voidedAt" = CURRENT_TIMESTAMP '
                        "WHERE id = 20"
                    ))
            finally:
                if upgraded:
                    migration.downgrade()
                migration.op = original_op

            inspector = inspect(connection)
            columns = {
                column["name"]
                for column in inspector.get_columns("payments")
            }
            self.assertNotIn("paymentDate", columns)
            self.assertNotIn("voidedAt", columns)
            self.assertNotIn("voidedBy", columns)
            self.assertNotIn("voidReason", columns)

        engine.dispose()


class NullablePaymentStatusMigrationTests(unittest.TestCase):
    def test_requires_empty_tables_before_altering_status(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "alembic" / "versions" / "d8a1e4b7c902_allow_null_payment_status.py"
        )
        spec = importlib.util.spec_from_file_location("nullable_payment_status", path)
        if spec is None or spec.loader is None:
            raise RuntimeError("Unable to load payment status migration")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        self.assertEqual(migration.down_revision, "c3f0a9b2d417")
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE payments (id INTEGER PRIMARY KEY)"))
            connection.execute(text("CREATE TABLE payment_allocations (id INTEGER PRIMARY KEY)"))
            operations = Mock()
            operations.get_bind.return_value = connection
            with patch.object(migration, "op", operations), patch.object(
                migration, "context", SimpleNamespace(is_offline_mode=lambda: False)
            ):
                migration.upgrade()
                operations.alter_column.assert_called_once()
                self.assertTrue(operations.alter_column.call_args.kwargs["nullable"])
                for table in ("payments", "payment_allocations"):
                    operations.alter_column.reset_mock()
                    connection.execute(text(f"INSERT INTO {table} (id) VALUES (1)"))
                    with self.assertRaisesRegex(RuntimeError, "historical records need review"):
                        migration.upgrade()
                    operations.alter_column.assert_not_called()
                    connection.execute(text(f"DELETE FROM {table}"))
        engine.dispose()

    def test_offline_migration_is_rejected(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "alembic" / "versions" / "d8a1e4b7c902_allow_null_payment_status.py"
        )
        spec = importlib.util.spec_from_file_location("nullable_payment_status_offline", path)
        if spec is None or spec.loader is None:
            raise RuntimeError("Unable to load payment status migration")
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with patch.object(
            migration, "context", SimpleNamespace(is_offline_mode=lambda: True)
        ):
            with self.assertRaisesRegex(RuntimeError, "online historical-data checks"):
                migration.upgrade()


if __name__ == "__main__":
    unittest.main()
