"""Adapt validated production allocations to the approved pair feature contract."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session
from starlette import status

from app.adapters.synthetic_csv_adapter import (
    AllocationRecord,
    InvoiceRecord,
    PaymentRecord,
    SupplierRecord,
    SyntheticPairRecord,
    SyntheticPilotData,
)
from app.models.extracted_invoice import ExtractedInvoiceData
from app.models.payment_allocation import PaymentAllocation
from app.repositories.invoice_repository import (
    get_extracted_invoice_data_by_invoice_id,
)
from app.services.pair_feature_engineering_service import (
    INVOICE_FEATURE_NAMES,
    PAYMENT_FEATURE_NAMES,
    generate_invoice_pair_features,
    generate_payment_pair_features,
)
from app.services.payment_allocation_service import (
    get_validated_payment_allocation_pair,
    validate_payment_allocation,
)
from app.repositories.payment_allocation_repository import get_allocations_by_invoice_id
from app.services.payment_service import _reviewed_invoice_financials


APPROVED_FEATURE_NAMES = (*INVOICE_FEATURE_NAMES, *PAYMENT_FEATURE_NAMES)


def _has_value(value: Any) -> bool:
    return value is not None and not (
        isinstance(value, str) and not value.strip()
    )


def _json_value(record: ExtractedInvoiceData, attribute: str, field: str) -> Any:
    data = getattr(record, attribute, None)
    if not isinstance(data, dict):
        return None
    value = data.get(field)
    return value if _has_value(value) else None


def _reviewed_value(record: ExtractedInvoiceData, field: str) -> Any:
    if not bool(record.isReviewed):
        return None
    for attribute in ("reviewedFieldsJson", "reviewedData"):
        value = _json_value(record, attribute, field)
        if value is not None:
            return value
    return None


def _extracted_value(record: ExtractedInvoiceData, field: str) -> Any:
    value = _json_value(record, "extractedFieldsJson", field)
    if value is not None:
        return value
    column_value = getattr(record, field, None)
    return column_value if _has_value(column_value) else None


def _resolved_value(record: ExtractedInvoiceData, field: str) -> Any:
    reviewed = _reviewed_value(record, field)
    if reviewed is not None:
        return reviewed

    if bool(record.isReviewed):
        column_value = getattr(record, field, None)
        if _has_value(column_value):
            return column_value
    return _extracted_value(record, field)


def _production_invoice_record(
    allocation: PaymentAllocation,
    extraction: ExtractedInvoiceData | None,
    synthetic_invoice_id: str,
) -> InvoiceRecord:
    if extraction is None:
        return InvoiceRecord(
            invoice_id=synthetic_invoice_id,
            supplier_id=synthetic_invoice_id,
            source_document_id=str(allocation.invoiceId),
            invoice_number=None,
            vendor_name=None,
            vendor_name_reviewed=None,
            invoice_date=None,
            due_date=None,
            subtotal=None,
            tax_amount=None,
            total_amount=None,
            currency=None,
            payment_terms=None,
            po_number=None,
            is_reviewed=False,
            ocr_confidence=None,
            invoice_status=None,
        )

    return InvoiceRecord(
        invoice_id=synthetic_invoice_id,
        supplier_id=synthetic_invoice_id,
        source_document_id=str(allocation.invoiceId),
        invoice_number=_resolved_value(extraction, "invoiceNumber"),
        vendor_name=_extracted_value(extraction, "vendorName"),
        vendor_name_reviewed=_reviewed_value(extraction, "vendorName"),
        invoice_date=_resolved_value(extraction, "invoiceDate"),
        due_date=_resolved_value(extraction, "dueDate"),
        subtotal=_resolved_value(extraction, "subtotal"),
        tax_amount=_resolved_value(extraction, "taxAmount"),
        total_amount=_reviewed_value(extraction, "totalAmount"),
        currency=_reviewed_value(extraction, "currency"),
        payment_terms=_resolved_value(extraction, "paymentTerms"),
        po_number=_resolved_value(extraction, "poNumber"),
        is_reviewed=bool(extraction.isReviewed),
        ocr_confidence=extraction.confidenceScore,
        invoice_status=None,
    )


def _production_payment_record(
    allocation: PaymentAllocation,
    synthetic_payment_id: str,
    synthetic_invoice_id: str,
) -> PaymentRecord:
    payment = allocation.payment
    return PaymentRecord(
        payment_id=synthetic_payment_id,
        supplier_id=synthetic_invoice_id,
        payment_date=payment.paymentDate,
        paid_amount=None,
        payment_currency=payment.currency,
        payment_reference=payment.paymentReference,
        bank_transaction_id_masked=None,
        payment_status="paid",
        payment_run_id=payment.paymentRunId,
        payment_posted_at=None,
        settlement_event="settled",
    )


def _production_allocation_record(
    allocation: PaymentAllocation,
    synthetic_allocation_id: str,
    synthetic_invoice_id: str,
    synthetic_payment_id: str,
) -> AllocationRecord:
    return AllocationRecord(
        allocation_id=synthetic_allocation_id,
        invoice_id=synthetic_invoice_id,
        payment_id=synthetic_payment_id,
        allocated_amount=allocation.allocatedAmount,
        allocation_status="confirmed_paid",
        allocation_source="production_allocation",
        settlement_event="settled",
    )


def _build_approved_formula_inputs(
    first: PaymentAllocation,
    second: PaymentAllocation,
    first_extraction: ExtractedInvoiceData | None,
    second_extraction: ExtractedInvoiceData | None,
    first_allocations: list[PaymentAllocation],
    second_allocations: list[PaymentAllocation],
) -> tuple[SyntheticPairRecord, SyntheticPilotData]:
    first_invoice_id = "production-first-invoice"
    second_invoice_id = "production-second-invoice"
    first_payment_id = "production-first-payment"
    second_payment_id = "production-second-payment"
    first_allocation_id = "production-first-allocation"
    second_allocation_id = "production-second-allocation"

    invoice_a = _production_invoice_record(first, first_extraction, first_invoice_id)
    invoice_b = _production_invoice_record(second, second_extraction, second_invoice_id)
    payment_a = _production_payment_record(
        first,
        first_payment_id,
        first_invoice_id,
    )
    payment_b = _production_payment_record(
        second,
        second_payment_id,
        second_invoice_id,
    )
    allocation_a = _production_allocation_record(
        first,
        first_allocation_id,
        first_invoice_id,
        first_payment_id,
    )
    allocation_b = _production_allocation_record(
        second,
        second_allocation_id,
        second_invoice_id,
        second_payment_id,
    )
    supplier_a = SupplierRecord(
        supplier_id=first_invoice_id,
        supplier_name="",
        supplier_name_normalized="",
        supplier_country=None,
        supplier_tax_id_masked=None,
        supplier_bank_id_masked=None,
    )
    supplier_b = SupplierRecord(
        supplier_id=second_invoice_id,
        supplier_name="",
        supplier_name_normalized="",
        supplier_country=None,
        supplier_tax_id_masked=None,
        supplier_bank_id_masked=None,
    )
    pair = SyntheticPairRecord(
        pair_id="production-pair",
        invoice_a=invoice_a,
        invoice_b=invoice_b,
        supplier_a=supplier_a,
        supplier_b=supplier_b,
        payment_a=payment_a,
        payment_b=payment_b,
        allocation_a=allocation_a,
        allocation_b=allocation_b,
        extraction_id_a=str(first.invoiceId),
        extraction_id_b=str(second.invoiceId),
        pair_decision_timestamp=None,
        dataset_version=None,
        split_name=None,
    )
    payments = {}
    allocations = {}
    for side, invoice_id, records in (
        ("first", first_invoice_id, first_allocations),
        ("second", second_invoice_id, second_allocations),
    ):
        for record in records:
            payment_id = f"{side}-payment-{record.id}"
            allocation_id = f"{side}-allocation-{record.id}"
            payments[payment_id] = _production_payment_record(record, payment_id, invoice_id)
            allocations[allocation_id] = _production_allocation_record(
                record, allocation_id, invoice_id, payment_id
            )
    pilot = SyntheticPilotData(
        suppliers={
            supplier_a.supplier_id: supplier_a,
            supplier_b.supplier_id: supplier_b,
        },
        invoices={
            invoice_a.invoice_id: invoice_a,
            invoice_b.invoice_id: invoice_b,
        },
        payments=payments,
        allocations=allocations,
        pairs={pair.pair_id: pair},
        pair_labels={},
        pair_features={},
        manifest={},
        validation_report={},
    )
    return pair, pilot


def _validated_invoice_allocations(
    db: Session, selected: PaymentAllocation,
) -> list[PaymentAllocation]:
    _, currency, _ = _reviewed_invoice_financials(
        db, selected.invoiceId, invoice=selected.invoice,
    )
    eligible = []
    for allocation in get_allocations_by_invoice_id(db, selected.invoiceId):
        if allocation.payment is not None and allocation.payment.voidedAt is not None:
            continue
        validation = validate_payment_allocation(allocation, invoice_currency=currency)
        if not validation["eligible"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": "Invoice contains an invalid active payment allocation.",
                    "allocation_id": allocation.id,
                    "errors": validation["errors"],
                },
            )
        eligible.append(allocation)
    return eligible


def _missing_feature_inputs(
    pair: SyntheticPairRecord,
) -> dict[str, tuple[str, ...]]:
    first = pair.invoice_a
    second = pair.invoice_b
    first_payment = pair.payment_a
    second_payment = pair.payment_b
    missing: dict[str, tuple[str, ...]] = {}

    if not _has_value(first.vendor_name_reviewed or first.vendor_name) or not _has_value(
        second.vendor_name_reviewed or second.vendor_name
    ):
        missing["vendorSimilarity"] = ("vendorName",)
    if not _has_value(first.invoice_number) or not _has_value(second.invoice_number):
        missing["invoiceNumberSimilarity"] = ("invoiceNumber",)
    if not _has_value(first.total_amount) or not _has_value(second.total_amount):
        for feature in (
            "exactAmountMatch",
            "amountDifference",
            "amountSimilarity",
            "partialPaymentRatio",
        ):
            missing.setdefault(feature, ("totalAmount",))
    if not _has_value(first.currency) or not _has_value(second.currency):
        for feature in (
            "exactAmountMatch",
            "amountDifference",
            "amountSimilarity",
            "currencyMatch",
            "partialPaymentRatio",
        ):
            existing = missing.setdefault(feature, ())
            missing[feature] = (*existing, "currency")
    if not _has_value(first.invoice_date) or not _has_value(second.invoice_date):
        missing["dateDifferenceDays"] = ("invoiceDate",)
    if not _has_value(first.payment_terms) or not _has_value(second.payment_terms):
        missing["paymentTermsSimilarity"] = ("paymentTerms",)
    if (
        first_payment is None
        or second_payment is None
        or not _has_value(first_payment.payment_reference)
        or not _has_value(second_payment.payment_reference)
    ):
        missing["paymentReferenceSimilarity"] = ("paymentReference",)
    if (
        first_payment is None
        or second_payment is None
        or not _has_value(first_payment.payment_run_id)
        or not _has_value(second_payment.payment_run_id)
    ):
        missing["samePaymentRun"] = ("paymentRunId",)
    return {name: missing[name] for name in APPROVED_FEATURE_NAMES if name in missing}


def generate_production_pair_features(
    db: Session,
    first_allocation_id: int,
    second_allocation_id: int,
) -> dict[str, Any]:
    """Generate the approved 13 features for two eligible production allocations."""
    pair_result = get_validated_payment_allocation_pair(
        db,
        first_allocation_id,
        second_allocation_id,
    )
    if not pair_result["found"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": "One or more payment allocations were not found.",
                "allocation_ids": pair_result["allocation_ids"],
                "missing_allocation_ids": pair_result["missing_allocation_ids"],
            },
        )
    if not pair_result["eligible"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Payment allocation pair is not eligible for feature generation.",
                "allocation_ids": pair_result["allocation_ids"],
                "errors": pair_result["errors"],
            },
        )

    first = pair_result["first_allocation"]
    second = pair_result["second_allocation"]
    first_extraction = get_extracted_invoice_data_by_invoice_id(
        db,
        first.invoiceId,
    )
    second_extraction = get_extracted_invoice_data_by_invoice_id(
        db,
        second.invoiceId,
    )
    first_allocations = _validated_invoice_allocations(db, first)
    second_allocations = (
        first_allocations if second.invoiceId == first.invoiceId
        else _validated_invoice_allocations(db, second)
    )
    formula_pair, formula_pilot = _build_approved_formula_inputs(
        first,
        second,
        first_extraction,
        second_extraction,
        first_allocations,
        second_allocations,
    )
    generated = {
        **generate_invoice_pair_features(formula_pair),
        **generate_payment_pair_features(formula_pair, formula_pilot),
    }
    features = {
        feature_name: generated[feature_name]
        for feature_name in APPROVED_FEATURE_NAMES
    }
    return {
        "first_allocation_id": first_allocation_id,
        "second_allocation_id": second_allocation_id,
        "feature_names": list(APPROVED_FEATURE_NAMES),
        "features": features,
        "missing_feature_inputs": _missing_feature_inputs(formula_pair),
    }


build_production_pair_features = generate_production_pair_features
