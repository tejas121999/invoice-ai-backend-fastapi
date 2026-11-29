import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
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
from app.routers import invoice_router
from app.services.invoice_service import process_invoice_service
from app.utils.invoice_status import InvoiceStatus


TEST_SECRET = "invoice-auth-test-secret-key-32-characters"


class InvoiceAuthenticationHttpTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        User.__table__.create(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.uploader = User(
            name="Original Invoice Uploader",
            email="invoice-uploader@example.test",
            passwordHash="unused-in-test",
            role="operator",
        )
        self.user = User(
            name="Invoice Operator",
            email="invoice-operator@example.test",
            passwordHash="unused-in-test",
            role="operator",
        )
        self.db.add_all([self.uploader, self.user])
        self.db.commit()
        self.db.refresh(self.uploader)
        self.db.refresh(self.user)

        app = FastAPI()
        app.include_router(invoice_router.router)

        def override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.secret_patch = patch.object(
            settings, "JWT_SECRET_KEY", SecretStr(TEST_SECRET)
        )
        self.secret_patch.start()
        self.invoice = SimpleNamespace(
            id=15,
            fileName="invoice.pdf",
            filePath="uploads/invoices/invoice.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus=InvoiceStatus.PROCESSED.value,
            uploadedAt=datetime(2026, 1, 1, 12, 0),
            rawText="invoice text",
            uploadedBy=self.uploader.id,
            paidAmount=Decimal("375.50"),
            paymentStatus="partially_paid",
            lastPaymentAt=datetime(2026, 1, 2, 9, 30),
        )
        self.extracted = SimpleNamespace(
            updatedAt=datetime(2026, 1, 1, 12, 5),
            extractedFieldsJson={"invoiceNumber": "INV-15"},
            confidenceJson={"invoiceNumber": 0.99},
            reviewedFieldsJson={"invoiceNumber": "INV-15"},
            isReviewed=True,
            reviewedBy=self.user.id,
        )
        self.token = create_access_token(self.user.id)

    def tearDown(self):
        self.secret_patch.stop()
        self.client.close()
        self.db.close()
        self.engine.dispose()

    def request_specs(self):
        return [
            ("post", "/api/invoices/upload", {
                "data": {"uploadedBy": str(self.user.id)},
                "files": {"file": ("invoice.pdf", b"pdf", "application/pdf")},
            }),
            ("get", "/api/invoices/", {}),
            ("get", "/api/invoices/metrics/summary", {}),
            ("get", "/api/invoices/15", {}),
            ("get", "/api/invoices/15/result", {}),
            ("put", "/api/invoices/15/review", {
                "json": {"poNumber": "PO-15", "reviewedBy": 999999},
            }),
            ("post", "/api/invoices/15/process", {}),
            ("get", "/api/invoices/15/features", {}),
        ]

    def assert_all_endpoints_reject(self, headers: dict[str, str]) -> None:
        for method, path, kwargs in self.request_specs():
            with self.subTest(method=method.upper(), path=path):
                response = self.client.request(method, path, headers=headers, **kwargs)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers.get("www-authenticate"), "Bearer")

    def test_all_invoice_endpoints_reject_missing_token(self):
        self.assert_all_endpoints_reject({})

    def test_all_invoice_endpoints_reject_invalid_token(self):
        self.assert_all_endpoints_reject({"Authorization": "Bearer invalid-token"})

    def test_all_invoice_endpoints_reject_expired_token(self):
        expired = create_access_token(self.user.id, expires_delta=timedelta(seconds=-1))
        self.assert_all_endpoints_reject({"Authorization": f"Bearer {expired}"})

    def test_invoice_endpoint_rejects_token_for_deleted_user(self):
        token = create_access_token(999999)

        response = self.client.get(
            "/api/invoices/",
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 401)

    def service_patches(self):
        upload = AsyncMock(return_value=self.invoice)
        list_service = Mock(return_value={
            "invoices": [self.invoice],
            "pagination": {
                "page": 1,
                "limit": 10,
                "total_records": 1,
                "total_pages": 1,
            },
        })
        summary = Mock(return_value={
            "totalInvoices": 1,
            "uploaded": 0,
            "processing": 0,
            "processed": 1,
            "reviewed": 0,
            "failed": 0,
        })
        get_invoice = Mock(return_value=self.invoice)
        result = Mock(return_value={
            "invoice": self.invoice,
            "extracted_data": self.extracted,
        })
        review = Mock(return_value={
            "invoice": self.invoice,
            "extracted_data": self.extracted,
        })
        process = AsyncMock(return_value={
            "invoiceId": self.invoice.id,
            "processingStatus": self.invoice.processingStatus,
        })
        features = Mock(return_value={
            "invoiceId": self.invoice.id,
            "comparedInvoices": 0,
            "comparisons": [],
        })
        return {
            "upload": upload,
            "list": list_service,
            "summary": summary,
            "get": get_invoice,
            "result": result,
            "review": review,
            "process": process,
            "features": features,
        }

    def test_valid_token_allows_all_endpoints_and_preserves_responses(self):
        services = self.service_patches()
        headers = {"Authorization": f"Bearer {self.token}"}
        with (
            patch.object(invoice_router, "upload_invoice_service", services["upload"]),
            patch.object(invoice_router, "list_invoice_service", services["list"]),
            patch.object(invoice_router, "get_invoice_summary_service", services["summary"]),
            patch.object(invoice_router, "get_invoice_services", services["get"]),
            patch.object(invoice_router, "get_invoice_result_services", services["result"]),
            patch.object(invoice_router, "review_invoice_service", services["review"]),
            patch.object(invoice_router, "process_invoice_service", services["process"]),
            patch.object(
                invoice_router,
                "generate_invoice_features_service",
                services["features"],
            ),
        ):
            upload = self.client.post(
                "/api/invoices/upload",
                headers=headers,
                data={"uploadedBy": "999999"},
                files={"file": ("invoice.pdf", b"pdf", "application/pdf")},
            )
            listing = self.client.get("/api/invoices/", headers=headers)
            summary = self.client.get("/api/invoices/metrics/summary", headers=headers)
            detail = self.client.get("/api/invoices/15", headers=headers)
            result = self.client.get("/api/invoices/15/result", headers=headers)
            review = self.client.put(
                "/api/invoices/15/review",
                headers=headers,
                json={"poNumber": "PO-15", "reviewedBy": 999999},
            )
            process = self.client.post("/api/invoices/15/process", headers=headers)
            features = self.client.get("/api/invoices/15/features", headers=headers)

        responses = [upload, listing, summary, detail, result, review, process, features]
        self.assertTrue(all(response.status_code == 200 for response in responses))
        self.assertEqual(upload.json(), {
            "success": True,
            "message": "Invoice uploaded successfully",
            "invoiceId": 15,
            "fileName": "invoice.pdf",
            "filePath": "uploads/invoices/invoice.pdf",
            "uploadStatus": "uploaded",
            "processingStatus": InvoiceStatus.PROCESSED.value,
        })
        self.assertEqual(set(listing.json()), {"invoices", "pagination"})
        listed_invoice = listing.json()["invoices"][0]
        self.assertEqual(listed_invoice["paidAmount"], "375.50")
        self.assertEqual(listed_invoice["paymentStatus"], "partially_paid")
        self.assertEqual(listed_invoice["lastPaymentAt"], "2026-01-02T09:30:00")
        self.assertEqual(set(summary.json()), {"success", "message", "data"})
        self.assertEqual(set(detail.json()), {
            "id", "fileName", "filePath", "fileType", "uploadStatus",
            "processingStatus", "uploadedAt", "paidAmount", "paymentStatus",
            "lastPaymentAt", "invoiceTotal", "currency", "paymentSummary",
            "paymentSummaryUnavailableReason",
        })
        self.assertEqual(detail.json()["paidAmount"], "375.50")
        self.assertEqual(detail.json()["paymentStatus"], "partially_paid")
        self.assertEqual(detail.json()["lastPaymentAt"], "2026-01-02T09:30:00")
        self.assertEqual(set(result.json()), {"success", "message", "data"})
        self.assertEqual(set(review.json()), {"success", "message", "data"})
        self.assertEqual(set(process.json()), {"success", "message", "data"})
        self.assertEqual(set(features.json()), {"success", "message", "data"})
        self.assertEqual(set(features.json()["data"]), {
            "invoiceId", "comparedInvoices", "comparisons",
        })

        self.assertEqual(services["upload"].await_args.kwargs["uploadedBy"], self.user.id)
        self.assertEqual(services["review"].call_args.kwargs["review_data"]["reviewedBy"], self.user.id)
        self.assertEqual(
            services["process"].await_args.kwargs["authenticated_user_id"],
            self.user.id,
        )
        self.assertEqual(self.invoice.uploadedBy, self.uploader.id)
        self.assertNotEqual(self.invoice.uploadedBy, self.user.id)


class SharedInvoiceAccessIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()
        self.uploader = User(
            name="User A - Uploader",
            email="uploader@example.test",
            passwordHash="unused-in-test",
            role="operator",
        )
        self.actor = User(
            name="User B - Actor",
            email="actor@example.test",
            passwordHash="unused-in-test",
            role="operator",
        )
        self.db.add_all([self.uploader, self.actor])
        self.db.flush()
        self.invoice = Invoice(
            fileName="shared-invoice.pdf",
            filePath="uploads/invoices/shared-invoice.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus=InvoiceStatus.PROCESSED.value,
            uploadedBy=self.uploader.id,
            uploadedAt=datetime(2026, 1, 1, 12, 0),
            rawText="shared invoice text",
        )
        self.db.add(self.invoice)
        self.db.flush()
        self.extracted = ExtractedInvoiceData(
            invoiceId=self.invoice.id,
            invoiceNumber="SHARED-1",
            vendorName="Shared Vendor",
            totalAmount=100,
            currency="INR",
            extractedFieldsJson={"invoiceNumber": "SHARED-1"},
            confidenceJson={"invoiceNumber": 0.99},
            reviewedFieldsJson={},
            isReviewed=False,
        )
        self.db.add(self.extracted)
        self.db.commit()

        app = FastAPI()
        app.include_router(invoice_router.router)

        def override_get_db():
            yield self.db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)
        self.secret_patch = patch.object(
            settings, "JWT_SECRET_KEY", SecretStr(TEST_SECRET)
        )
        self.secret_patch.start()
        self.actor_token = create_access_token(self.actor.id)
        self.headers = {"Authorization": f"Bearer {self.actor_token}"}

    def tearDown(self):
        self.secret_patch.stop()
        self.client.close()
        self.db.close()
        self.engine.dispose()

    def test_user_b_can_access_and_act_on_user_a_invoice(self):
        invoice_id = self.invoice.id
        listing = self.client.get("/api/invoices/", headers=self.headers)
        detail = self.client.get(
            f"/api/invoices/{invoice_id}", headers=self.headers
        )
        result = self.client.get(
            f"/api/invoices/{invoice_id}/result", headers=self.headers
        )

        extraction = Mock()
        extraction.model_dump.return_value = {
            "data": {
                "rawText": "reprocessed shared invoice text",
                "fields": {
                    "invoiceNumber": "SHARED-1",
                    "vendorName": "Shared Vendor",
                    "totalAmount": 100,
                    "currency": "INR",
                },
                "confidence": {"invoiceNumber": 0.99},
                "errors": [],
            }
        }
        with patch(
            "app.services.invoice_service.extract_invoice",
            AsyncMock(return_value=extraction),
        ):
            process = self.client.post(
                f"/api/invoices/{invoice_id}/process", headers=self.headers
            )

        review = self.client.put(
            f"/api/invoices/{invoice_id}/review",
            headers=self.headers,
            json={"paymentTerms": "Net 30", "reviewedBy": self.uploader.id},
        )
        with patch(
            "app.services.feature_engineering_service."
            "get_duplicate_frequency_counts",
            return_value={
                "vendorOccurrenceCount": 0,
                "invoiceNumberOccurrenceCount": 0,
                "vendorInvoiceOccurrenceCount": 0,
            },
        ):
            features = self.client.get(
                f"/api/invoices/{invoice_id}/features", headers=self.headers
            )

        self.db.refresh(self.invoice)
        self.db.refresh(self.extracted)
        self.assertEqual(self.invoice.uploadedBy, self.uploader.id)
        self.assertEqual(self.extracted.reviewedBy, self.actor.id)

        status_codes = {
            "list": listing.status_code,
            "detail": detail.status_code,
            "result": result.status_code,
            "review": review.status_code,
            "features": features.status_code,
            "process": process.status_code,
        }
        self.assertEqual(status_codes, {key: 200 for key in status_codes})
        self.assertEqual(listing.json()["invoices"][0]["id"], invoice_id)
        self.assertEqual(detail.json()["id"], invoice_id)
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.uploadedBy, self.uploader.id)
        process_audits = self.db.query(AuditLog).filter(
            AuditLog.entity == "Invoice",
            AuditLog.entityId == invoice_id,
            AuditLog.action == "PROCESS",
        ).all()
        self.assertEqual(len(process_audits), 1)
        self.assertEqual(process_audits[0].performedBy, self.actor.id)

    def test_upload_persists_authenticated_actor_not_client_uploader(self):
        with patch(
            "app.services.invoice_service.save_invoice_file",
            AsyncMock(return_value={
                "fileName": "new-shared-invoice.pdf",
                "filePath": "uploads/invoices/new-shared-invoice.pdf",
                "fileType": "application/pdf",
            }),
        ):
            response = self.client.post(
                "/api/invoices/upload",
                headers=self.headers,
                data={"uploadedBy": str(self.uploader.id)},
                files={
                    "file": (
                        "new-shared-invoice.pdf",
                        b"pdf",
                        "application/pdf",
                    )
                },
            )

        self.assertEqual(response.status_code, 200)
        created = self.db.query(Invoice).filter(
            Invoice.id == response.json()["invoiceId"]
        ).one()
        self.assertEqual(created.uploadedBy, self.actor.id)
        create_audit = self.db.query(AuditLog).filter(
            AuditLog.entity == "Invoice",
            AuditLog.entityId == created.id,
            AuditLog.action == "CREATE",
        ).one()
        self.assertEqual(create_audit.performedBy, self.actor.id)


class InvoiceProcessingAuditTests(unittest.IsolatedAsyncioTestCase):
    async def test_processing_audit_uses_authenticated_actor(self):
        invoice = SimpleNamespace(
            id=31,
            filePath="uploads/invoices/process.pdf",
            processingStatus=InvoiceStatus.UPLOADED.value,
            uploadedBy=8,
        )
        db = Mock()
        extraction = Mock()
        extraction.model_dump.return_value = {
            "data": {
                "rawText": "text",
                "fields": {},
                "confidence": {},
                "errors": [],
            }
        }

        def transition(db, invoice, new_status, user_id=None, reason=None):
            invoice.processingStatus = new_status.value
            return invoice

        with (
            patch("app.services.invoice_service.get_invoice_by_id", return_value=invoice),
            patch("app.services.invoice_service.change_invoice_status", side_effect=transition) as status_change,
            patch("app.services.invoice_service.extract_invoice", AsyncMock(return_value=extraction)),
            patch("app.services.invoice_service.save_extract_result", return_value={"invoice": invoice}),
            patch("app.services.invoice_service.save_audit_log") as audit,
            patch("app.services.invoice_service.log_performance"),
        ):
            await process_invoice_service(
                db=db,
                invoice_id=invoice.id,
                authenticated_user_id=42,
            )

        self.assertEqual(invoice.uploadedBy, 8)
        self.assertTrue(status_change.call_args_list)
        self.assertTrue(
            all(call.kwargs["user_id"] == 42 for call in status_change.call_args_list)
        )
        process_audits = [
            call for call in audit.call_args_list if call.kwargs["action"] == "PROCESS"
        ]
        self.assertEqual(len(process_audits), 1)
        self.assertEqual(process_audits[0].kwargs["user_id"], 42)

    async def test_failed_processing_audit_uses_authenticated_actor(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        db = Session()
        uploader = User(
            name="Failure Uploader",
            email="failure-uploader@example.test",
            passwordHash="unused-in-test",
            role="operator",
        )
        actor = User(
            name="Failure Actor",
            email="failure-actor@example.test",
            passwordHash="unused-in-test",
            role="operator",
        )
        db.add_all([uploader, actor])
        db.flush()
        invoice = Invoice(
            fileName="failed-invoice.pdf",
            filePath="uploads/invoices/failed-invoice.pdf",
            fileType="application/pdf",
            uploadStatus="uploaded",
            processingStatus=InvoiceStatus.UPLOADED.value,
            uploadedBy=uploader.id,
        )
        db.add(invoice)
        db.commit()

        try:
            with (
                patch(
                    "app.services.invoice_service.extract_invoice",
                    AsyncMock(side_effect=RuntimeError("extraction failed")),
                ),
                patch("app.services.invoice_service.log_performance"),
            ):
                with self.assertRaises(HTTPException) as raised:
                    await process_invoice_service(
                        db=db,
                        invoice_id=invoice.id,
                        authenticated_user_id=actor.id,
                    )

            self.assertEqual(raised.exception.status_code, 500)
            db.refresh(invoice)
            self.assertEqual(invoice.uploadedBy, uploader.id)
            self.assertEqual(invoice.processingStatus, InvoiceStatus.FAILED.value)
            failure_audits = db.query(AuditLog).filter(
                AuditLog.entity == "Invoice",
                AuditLog.entityId == invoice.id,
                AuditLog.action == "STATUS_CHANGE",
                AuditLog.newData["processingStatus"].as_string()
                == InvoiceStatus.FAILED.value,
            ).all()
            self.assertEqual(len(failure_audits), 1)
            self.assertEqual(failure_audits[0].performedBy, actor.id)
        finally:
            db.close()
            engine.dispose()
