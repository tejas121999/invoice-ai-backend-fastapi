"""Construct production-equivalent active allocation snapshots and features."""

from datetime import date, datetime
from types import SimpleNamespace

from app.adapters.synthetic_csv_adapter import (
    AllocationRecord, InvoiceRecord, PaymentRecord, SupplierRecord,
    SyntheticPairRecord, SyntheticPilotData,
)
from app.services.pair_feature_engineering_service import (
    generate_invoice_pair_features, generate_payment_pair_features,
)
from app.services.payment_allocation_service import validate_payment_allocation
from scripts.prepare_duplicate_payment_ml_datasets import FEATURE_COLUMNS
from scripts.synthetic_payment_dataset.validation import index_records


def build_snapshot(data: dict, pair: dict) -> tuple[SyntheticPairRecord, SyntheticPilotData] | None:
    invoices = index_records(data["invoices"], "invoice_id")
    payments = index_records(data["payments"], "payment_id")
    allocations = index_records(data["allocations"], "allocation_id")
    suppliers = index_records(data["suppliers"], "supplier_id")
    cutoff = pair["pair_decision_timestamp"]
    if not isinstance(cutoff, datetime) or cutoff.utcoffset() is None:
        raise ValueError(f"{pair['pair_id']}: missing timezone-aware decision timestamp")
    events = data["event_timeline"]

    def available(kind, entity, event_type):
        matches = [event for event in events if event["entity_type"] == kind and event["entity_id"] == entity and event["event_type"] == event_type]
        if len(matches) != 1:
            raise ValueError(f"{pair['pair_id']}: expected one {event_type} event for {entity}")
        return matches[0]["effective_at"] <= cutoff and matches[0]["available_at"] <= cutoff

    invoice_ids = {pair["invoice_id_a"], pair["invoice_id_b"]}
    selected_ids = {pair["allocation_id_a"], pair["allocation_id_b"]}
    for invoice_id in invoice_ids:
        if not available("invoice", invoice_id, "review"):
            raise ValueError(f"{pair['pair_id']}: invoice review unavailable at cutoff")
    active_allocations = {}
    active_payments = {}
    selected_voided = False
    for allocation in allocations.values():
        if allocation["invoice_id"] not in invoice_ids:
            continue
        payment = payments[allocation["payment_id"]]
        allocation_available = available("allocation", allocation["allocation_id"], "allocation")
        payment_available = available("payment", payment["payment_id"], "settlement")
        settlement = next(event for event in events if event["event_type"] == "settlement" and event["entity_type"] == "payment" and event["entity_id"] == payment["payment_id"])
        allocated = next(event for event in events if event["event_type"] == "allocation" and event["entity_type"] == "allocation" and event["entity_id"] == allocation["allocation_id"])
        if not isinstance(payment["payment_date"], date) or payment["payment_date"] > settlement["effective_at"].date() or allocated["effective_at"] < settlement["effective_at"]:
            raise ValueError(f"{pair['pair_id']}: inconsistent payment/allocation chronology")
        if not allocation_available or not payment_available:
            if allocation["allocation_id"] in selected_ids:
                raise ValueError(f"{pair['pair_id']}: selected allocation or payment unavailable at cutoff")
            continue
        void_events = [event for event in events if event["entity_type"] == "payment" and event["entity_id"] == payment["payment_id"] and event["event_type"] == "void"]
        if len(void_events) > 1:
            raise ValueError(f"{payment['payment_id']}: multiple void events")
        voided = bool(void_events and void_events[0]["effective_at"] <= cutoff and void_events[0]["available_at"] <= cutoff)
        if voided:
            if allocation["allocation_id"] in selected_ids:
                selected_voided = True
            continue
        invoice = invoices[allocation["invoice_id"]]
        invoice_obj = SimpleNamespace(id=invoice["invoice_id"])
        payment_obj = SimpleNamespace(
            id=payment["payment_id"], invoiceId=payment["invoice_id"], invoice=invoice_obj,
            amount=payment["paid_amount"], currency=payment["payment_currency"],
            paymentDate=payment["payment_date"], voidedAt=None, status=payment["payment_status"],
        )
        allocation_obj = SimpleNamespace(
            id=allocation["allocation_id"], invoiceId=allocation["invoice_id"],
            paymentId=payment["payment_id"], invoice=invoice_obj, payment=payment_obj,
            allocatedAmount=allocation["allocated_amount"],
        )
        result = validate_payment_allocation(allocation_obj, invoice_currency=invoice["currency"])
        if not result["eligible"] or payment["payment_date"] > cutoff.date():
            raise ValueError(f"{pair['pair_id']}: invalid active allocation {allocation['allocation_id']}: {result['errors']}")
        active_payments[payment["payment_id"]] = PaymentRecord(
            payment_id=payment["payment_id"], supplier_id=payment["supplier_id"],
            payment_date=payment["payment_date"], paid_amount=None,
            payment_currency=payment["payment_currency"], payment_reference=payment["payment_reference"],
            bank_transaction_id_masked=None, payment_status="paid",
            payment_run_id=payment["payment_run_id"], payment_posted_at=None, settlement_event="settled",
        )
        active_allocations[allocation["allocation_id"]] = AllocationRecord(
            allocation_id=allocation["allocation_id"], invoice_id=allocation["invoice_id"],
            payment_id=payment["payment_id"], allocated_amount=allocation["allocated_amount"],
            allocation_status="confirmed_paid", allocation_source="synthetic", settlement_event="settled",
        )
    if selected_voided:
        return None
    if not selected_ids <= active_allocations.keys():
        raise ValueError(f"{pair['pair_id']}: selected allocation absent from snapshot")
    invoice_records = {}
    supplier_records = {}
    for invoice_id in invoice_ids:
        row = invoices[invoice_id]
        invoice_records[invoice_id] = InvoiceRecord(**{key: row[key] for key in InvoiceRecord.__dataclass_fields__})
        supplier = suppliers[row["supplier_id"]]
        supplier_records[row["supplier_id"]] = SupplierRecord(**{key: supplier[key] or None if key in {"supplier_country", "supplier_tax_id_masked", "supplier_bank_id_masked"} else supplier[key] for key in SupplierRecord.__dataclass_fields__})
    formula_pair = SyntheticPairRecord(
        pair_id=pair["pair_id"],
        invoice_a=invoice_records[pair["invoice_id_a"]], invoice_b=invoice_records[pair["invoice_id_b"]],
        supplier_a=supplier_records[pair["supplier_id_a"]], supplier_b=supplier_records[pair["supplier_id_b"]],
        payment_a=active_payments[pair["payment_id_a"]], payment_b=active_payments[pair["payment_id_b"]],
        allocation_a=active_allocations[pair["allocation_id_a"]], allocation_b=active_allocations[pair["allocation_id_b"]],
        extraction_id_a=pair["invoice_id_a"], extraction_id_b=pair["invoice_id_b"],
        pair_decision_timestamp=cutoff, dataset_version=pair["dataset_version"], split_name=pair.get("split_name"),
    )
    pilot = SyntheticPilotData(
        suppliers=supplier_records, invoices=invoice_records, payments=active_payments,
        allocations=active_allocations, pairs={pair["pair_id"]: formula_pair},
        pair_labels={}, pair_features={}, manifest={}, validation_report={},
    )
    return formula_pair, pilot


def calculate_features(snapshot: tuple[SyntheticPairRecord, SyntheticPilotData]) -> dict:
    pair, pilot = snapshot
    features = {**generate_invoice_pair_features(pair), **generate_payment_pair_features(pair, pilot)}
    if tuple(features) != FEATURE_COLUMNS:
        raise ValueError("Shared features do not match approved names and order")
    return {"pair_id": pair.pair_id, **features}
