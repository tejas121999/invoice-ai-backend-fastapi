import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import settings
from app.core.database import get_db
from app.core.security import create_access_token, get_current_user
from app.routers.invoice_router import get_invoice_result, router


class InvoiceResultHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides[get_db] = lambda: object()
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def tearDown(self):
        self.client.close()

    def authorize(self):
        self.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)

    @patch("app.services.invoice_service.get_extracted_invoice_data_by_invoice_id")
    @patch("app.services.invoice_service.get_invoice_by_id", return_value=None)
    def test_missing_invoice_returns_not_found_detail(self, get_invoice, get_extracted):
        self.authorize()
        response = self.client.get("/api/invoices/999/result")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Invoice not found."})
        get_invoice.assert_called_once()
        get_extracted.assert_not_called()

    @patch("app.services.invoice_service.save_extract_result")
    @patch("app.routers.invoice_router.process_invoice_service")
    @patch("app.services.invoice_service.get_extracted_invoice_data_by_invoice_id", return_value=None)
    @patch("app.services.invoice_service.get_invoice_by_id", return_value=SimpleNamespace(id=42))
    def test_existing_invoice_without_extraction_returns_not_found(
        self, get_invoice, get_extracted, process_invoice, save_extraction
    ):
        self.authorize()
        response = self.client.get("/api/invoices/42/result")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json(),
            {"detail": "Invoice extraction result not found. Please process the invoice first."},
        )
        get_invoice.assert_called_once()
        get_extracted.assert_called_once()
        process_invoice.assert_not_called()
        save_extraction.assert_not_called()

    @patch("app.services.invoice_service.get_extracted_invoice_data_by_invoice_id")
    @patch("app.services.invoice_service.get_invoice_by_id")
    def test_existing_invoice_result_preserves_response(self, get_invoice, get_extracted):
        self.authorize()
        get_invoice.return_value = SimpleNamespace(
            id=42, processingStatus="processed", fileName="invoice.pdf",
            filePath="uploads/invoices/invoice.pdf", uploadedAt=None, rawText="Invoice text",
        )
        get_extracted.return_value = SimpleNamespace(
            updatedAt=None, extractedFieldsJson={"invoiceNumber": "INV-42"},
            confidenceJson={"invoiceNumber": 0.95}, reviewedFieldsJson={}, isReviewed=False,
        )
        response = self.client.get("/api/invoices/42/result")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["fields"], {"invoiceNumber": "INV-42"})
        self.assertEqual(response.json()["data"]["rawText"], "Invoice text")
        self.assertFalse(response.json()["data"]["isReviewed"])

    @patch("app.services.invoice_service.get_invoice_by_id")
    def test_authentication_remains_required(self, get_invoice):
        response = self.client.get("/api/invoices/999/result")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["www-authenticate"], "Bearer")
        get_invoice.assert_not_called()

    @patch("app.services.invoice_service.get_invoice_by_id", return_value=None)
    @patch("app.core.security.get_user_by_id", return_value=SimpleNamespace(id=7))
    def test_valid_authenticated_user_reaches_missing_invoice_response(self, get_user, get_invoice):
        with patch.object(settings, "JWT_SECRET_KEY", SecretStr("isolated-test-key-not-a-real-credential")):
            token = create_access_token(7)
            response = self.client.get(
                "/api/invoices/999/result", headers={"Authorization": f"Bearer {token}"}
            )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Invoice not found."})
        get_user.assert_called_once()
        get_invoice.assert_called_once()

    @patch("app.services.invoice_service.get_invoice_by_id", side_effect=RuntimeError("test failure"))
    def test_unexpected_error_is_not_converted_to_404(self, get_invoice):
        self.authorize()
        response = self.client.get("/api/invoices/999/result")
        self.assertEqual(response.status_code, 500)
        get_invoice.assert_called_once()


class InvoiceResultReviewedFieldsTests(unittest.TestCase):
    def setUp(self):
        self.invoice = SimpleNamespace(
            id=65,
            processingStatus="reviewed",
            fileName="invoice.pdf",
            filePath="uploads/invoices/invoice.pdf",
            uploadedAt=None,
            rawText="Invoice text"
        )
        self.extracted_fields = {
            "invoiceNumber": "INV-ORIGINAL",
            "vendorName": "Original Vendor",
            "subtotal": 100.0
        }
        self.reviewed_fields = {
            "invoiceNumber": "INV-CORRECTED",
            "vendorName": "Reviewed Vendor",
            "subtotal": 125.0
        }

    def make_extracted_data(self, reviewed_fields):
        return SimpleNamespace(
            updatedAt=None,
            extractedFieldsJson=self.extracted_fields,
            reviewedFieldsJson=reviewed_fields,
            confidenceJson={},
            isReviewed=True
        )

    @patch("app.routers.invoice_router.get_invoice_result_services")
    def test_returns_extracted_and_reviewed_fields_separately(
        self,
        result_service
    ):
        result_service.return_value = {
            "invoice": self.invoice,
            "extracted_data": self.make_extracted_data(
                self.reviewed_fields
            )
        }

        response = get_invoice_result(invoice_id=65, db=object())

        self.assertEqual(
            response["data"]["fields"],
            self.extracted_fields
        )
        self.assertEqual(
            response["data"]["reviewedFieldsJson"],
            self.reviewed_fields
        )
        self.assertNotEqual(
            response["data"]["fields"],
            response["data"]["reviewedFieldsJson"]
        )

    @patch("app.routers.invoice_router.get_invoice_result_services")
    def test_returns_empty_reviewed_fields_when_none_are_stored(
        self,
        result_service
    ):
        result_service.return_value = {
            "invoice": self.invoice,
            "extracted_data": self.make_extracted_data(None)
        }

        response = get_invoice_result(invoice_id=65, db=object())

        self.assertEqual(
            response["data"]["fields"],
            self.extracted_fields
        )
        self.assertEqual(
            response["data"]["reviewedFieldsJson"],
            {}
        )

    @patch("app.routers.invoice_router.get_invoice_result_services")
    def test_returns_dynamic_extracted_confidence_and_partial_reviewed_fields(
        self,
        result_service
    ):
        extracted_fields = {
            **self.extracted_fields,
            "poNumber": "PO-ORIGINAL",
            "vendorGst": "27ABCDE1234F1Z5",
            "paymentTerms": "Net 30",
            "shippingCharges": 10.5,
            "discount": 5.0,
            "vendorAddress": "10 Original Road",
            "paymentReference": "PAY-ORIGINAL"
        }
        confidence = {
            "invoiceNumber": 0.96,
            "poNumber": 0.95,
            "vendorGst": 0.98,
            "paymentTerms": 0.90,
            "shippingCharges": 0.88,
            "discount": 0.87,
            "vendorAddress": 0.84,
            "paymentReference": 0.86
        }
        reviewed_fields = {
            "poNumber": "PO-CORRECTED",
            "paymentTerms": "Due on receipt",
            "vendorAddress": "22 Reviewed Road"
        }
        extracted_data = SimpleNamespace(
            updatedAt=None,
            extractedFieldsJson=extracted_fields,
            reviewedFieldsJson=reviewed_fields,
            confidenceJson=confidence,
            isReviewed=True
        )
        result_service.return_value = {
            "invoice": self.invoice,
            "extracted_data": extracted_data
        }

        response = get_invoice_result(invoice_id=65, db=object())

        self.assertEqual(response["data"]["fields"], extracted_fields)
        self.assertEqual(response["data"]["confidence"], confidence)
        self.assertEqual(
            response["data"]["reviewedFieldsJson"],
            reviewed_fields
        )
        self.assertEqual(
            response["data"]["fields"]["poNumber"],
            "PO-ORIGINAL"
        )
        self.assertEqual(
            response["data"]["reviewedFieldsJson"]["poNumber"],
            "PO-CORRECTED"
        )
        self.assertEqual(
            response["data"]["fields"]["paymentTerms"],
            "Net 30"
        )
        self.assertEqual(
            response["data"]["reviewedFieldsJson"]["paymentTerms"],
            "Due on receipt"
        )
        self.assertEqual(response["data"]["fields"]["invoiceNumber"],
                         "INV-ORIGINAL")
        self.assertEqual(
            response["data"]["reviewedFieldsJson"]["vendorAddress"],
            "22 Reviewed Road"
        )

    @patch("app.routers.invoice_router.get_invoice_result_services")
    def test_empty_extracted_and_reviewed_json_are_returned_as_objects(
        self,
        result_service
    ):
        extracted_data = SimpleNamespace(
            updatedAt=None,
            extractedFieldsJson=None,
            reviewedFieldsJson=None,
            confidenceJson={},
            isReviewed=False
        )
        result_service.return_value = {
            "invoice": self.invoice,
            "extracted_data": extracted_data
        }

        response = get_invoice_result(invoice_id=65, db=object())

        self.assertEqual(response["data"]["fields"], {})
        self.assertEqual(response["data"]["reviewedFieldsJson"], {})
        self.assertEqual(response["data"]["confidence"], {})


if __name__ == "__main__":
    unittest.main()
