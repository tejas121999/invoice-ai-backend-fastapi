"""Validate evidence and group connected source records before splitting."""

from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from scripts.synthetic_payment_dataset.source import WINDOWS


def index_records(rows: list[dict], key: str) -> dict[str, dict]:
    result = {}
    for row in rows:
        value = row.get(key)
        if not value or value in result:
            raise ValueError(f"Missing or duplicate {key}: {value!r}")
        result[value] = row
    return result


def validate_evidence(pair: dict, evidence: dict, invoices: dict, payments: dict, events: dict) -> None:
    if pair["pair_id"] != evidence["pair_id"] or pair["label"] != evidence["label"]:
        raise ValueError(f"{pair['pair_id']}: label/evidence mismatch")
    if evidence["evidence_source"] != "synthetic_ground_truth":
        raise ValueError(f"{pair['pair_id']}: missing synthetic evidence source")
    for side in ("a", "b"):
        invoice = invoices[pair[f"invoice_id_{side}"]]
        if invoice["obligation_id"] != evidence[f"obligation_id_{side}"]:
            raise ValueError(f"{pair['pair_id']}: obligation evidence mismatch")
        event = events.get(evidence[f"settlement_evidence_{side}"])
        if not event or event["event_type"] != "settlement" or event["entity_id"] != pair[f"payment_id_{side}"]:
            raise ValueError(f"{pair['pair_id']}: missing settlement evidence")
    if evidence["settlement_evidence_a"] == evidence["settlement_evidence_b"]:
        raise ValueError(f"{pair['pair_id']}: settlement events must be distinct")
    same = evidence["obligation_id_a"] == evidence["obligation_id_b"]
    outcome = evidence["outcome"]
    label = evidence["label"]
    if outcome == "unauthorized_repeat":
        valid = same and label == "duplicate"
    elif outcome in {"authorized_plan", "authorized_excess"}:
        valid = same and bool(evidence["authorization_id"]) and label == "not_duplicate"
        if outcome == "authorized_plan":
            valid = valid and evidence["plan_type"] in {"partial", "instalment"} and bool(evidence["plan_schedule"])
            schedule = "|".join(
                f"{payments[pair[f'payment_id_{side}']]['paid_amount']}@{payments[pair[f'payment_id_{side}']]['payment_date'].isoformat()}"
                for side in ("a", "b")
            )
            valid = valid and evidence["plan_schedule"] == schedule
    elif outcome == "distinct_obligations":
        valid = not same and label == "not_duplicate"
    elif outcome == "unknown":
        valid = label == "uncertain"
    else:
        valid = False
    if not valid:
        raise ValueError(f"{pair['pair_id']}: unsupported label evidence")


def validate_sources(data: dict) -> None:
    suppliers = index_records(data["suppliers"], "supplier_id")
    invoices = index_records(data["invoices"], "invoice_id")
    payments = index_records(data["payments"], "payment_id")
    allocations = index_records(data["allocations"], "allocation_id")
    pairs = index_records(data["pairs"], "pair_id")
    evidence = index_records(data["evidence_metadata"], "pair_id")
    events = index_records(data["event_timeline"], "event_id")
    if set(pairs) != set(evidence):
        raise ValueError("Pairs and evidence must have exactly matching IDs")
    seen = set()
    documents = set()
    for invoice in invoices.values():
        if invoice["supplier_id"] not in suppliers:
            raise ValueError("Invoice supplier missing")
        if not invoice["source_document_id"] or invoice["source_document_id"] in documents:
            raise ValueError("Missing or repeated source document ID")
        documents.add(invoice["source_document_id"])
        total = invoice["total_amount"]
        currency = invoice["currency"]
        if not invoice["is_reviewed"] or not isinstance(total, Decimal) or not total.is_finite() or total <= 0 or not isinstance(currency, str) or not currency.strip():
            raise ValueError(f"{invoice['invoice_id']}: invalid reviewed financials")
    for payment in payments.values():
        invoice = invoices.get(payment["invoice_id"])
        if not invoice or payment["supplier_id"] != invoice["supplier_id"]:
            raise ValueError(f"{payment['payment_id']}: invalid invoice/supplier")
        amount = payment["paid_amount"]
        if not isinstance(amount, Decimal) or not amount.is_finite() or amount <= 0:
            raise ValueError(f"{payment['payment_id']}: invalid payment amount")
        if not isinstance(payment["payment_date"], date) or payment["payment_date"] > date.today():
            raise ValueError(f"{payment['payment_id']}: invalid payment date")
        if not isinstance(payment["payment_currency"], str) or payment["payment_currency"].strip().upper() != invoice["currency"].strip().upper():
            raise ValueError(f"{payment['payment_id']}: invalid payment currency")
        voids = [event for event in events.values() if event["entity_type"] == "payment" and event["entity_id"] == payment["payment_id"] and event["event_type"] == "void"]
        if len(voids) > 1 or bool(voids) != bool(payment["voided_at"]) or (voids and voids[0]["effective_at"] != payment["voided_at"]):
            raise ValueError(f"{payment['payment_id']}: inconsistent void evidence")
    payment_allocations = set()
    for allocation in allocations.values():
        payment = payments.get(allocation["payment_id"])
        if not payment or payment["invoice_id"] != allocation["invoice_id"]:
            raise ValueError(f"{allocation['allocation_id']}: invalid payment/invoice")
        amount = allocation["allocated_amount"]
        if not isinstance(amount, Decimal) or not amount.is_finite() or amount <= 0 or amount > payment["paid_amount"]:
            raise ValueError(f"{allocation['allocation_id']}: invalid allocation amount")
        if allocation["payment_id"] in payment_allocations:
            raise ValueError("One allocation per payment is required")
        payment_allocations.add(allocation["payment_id"])
    for event in events.values():
        if event["entity_type"] not in {"invoice", "payment", "allocation"} or event["entity_id"] not in {
            "invoice": invoices, "payment": payments, "allocation": allocations,
        }[event["entity_type"]]:
            raise ValueError(f"{event['event_id']}: missing event entity")
        if any(not isinstance(event[key], datetime) or event[key].utcoffset() is None for key in ("effective_at", "available_at")):
            raise ValueError(f"{event['event_id']}: invalid timezone-aware event timestamps")
        if event["available_at"] < event["effective_at"]:
            raise ValueError(f"{event['event_id']}: availability precedes event")
    for pair in pairs.values():
        ids = tuple(sorted((pair["allocation_id_a"], pair["allocation_id_b"])))
        if ids[0] == ids[1] or ids in seen:
            raise ValueError(f"{pair['pair_id']}: identical or repeated allocation pair")
        seen.add(ids)
        for side in ("a", "b"):
            invoice = invoices.get(pair[f"invoice_id_{side}"])
            allocation = allocations.get(pair[f"allocation_id_{side}"])
            if not invoice or not allocation or invoice["supplier_id"] != pair[f"supplier_id_{side}"]:
                raise ValueError(f"{pair['pair_id']}: invalid invoice or supplier")
            if allocation["invoice_id"] != invoice["invoice_id"] or allocation["payment_id"] != pair[f"payment_id_{side}"]:
                raise ValueError(f"{pair['pair_id']}: invalid allocation relationship")
        validate_evidence(pair, evidence[pair["pair_id"]], invoices, payments, events)


def assign_splits(data: dict) -> dict[str, str]:
    invoices = index_records(data["invoices"], "invoice_id")
    suppliers = index_records(data["suppliers"], "supplier_id")
    evidence = index_records(data["evidence_metadata"], "pair_id")
    parent = {}

    def find(node):
        parent.setdefault(node, node)
        if parent[node] != node:
            parent[node] = find(parent[node])
        return parent[node]

    def union(a, b):
        parent[find(a)] = find(b)

    for allocation in data["allocations"]:
        invoice_node = ("invoice", allocation["invoice_id"])
        union(invoice_node, ("allocation", allocation["allocation_id"]))
        union(invoice_node, ("payment", allocation["payment_id"]))
    for event in data["event_timeline"]:
        if event["entity_type"] in {"invoice", "payment", "allocation"}:
            union((event["entity_type"], event["entity_id"]), ("event", event["event_id"]))

    for pair in data["pairs"]:
        root = ("pair", pair["pair_id"])
        meta = evidence[pair["pair_id"]]
        for side in ("a", "b"):
            invoice = invoices[pair[f"invoice_id_{side}"]]
            for kind, value in (
                ("supplier", pair[f"supplier_id_{side}"]),
                ("supplier_name", suppliers[pair[f"supplier_id_{side}"]]["supplier_name_normalized"]),
                ("invoice", invoice["invoice_id"]),
                ("document", invoice["source_document_id"]),
                ("payment", pair[f"payment_id_{side}"]),
                ("allocation", pair[f"allocation_id_{side}"]),
                ("obligation", meta[f"obligation_id_{side}"]),
                ("settlement", meta[f"settlement_evidence_{side}"]),
            ):
                if not value:
                    raise ValueError(f"{pair['pair_id']}: missing {kind} grouping key")
                union(root, (kind, value))
    components = defaultdict(list)
    for pair in data["pairs"]:
        components[find(("pair", pair["pair_id"]))].append(pair)
    result = {}
    for pairs in components.values():
        names = {pair["time_window"] for pair in pairs}
        if len(names) != 1:
            raise ValueError("Connected component spans chronological split windows")
        name = names.pop()
        if name not in {window for _, window in WINDOWS}:
            raise ValueError(f"Invalid split: {name}")
        for pair in pairs:
            result[pair["pair_id"]] = name
    dates = defaultdict(list)
    for pair in data["pairs"]:
        dates[result[pair["pair_id"]]].append(pair["pair_decision_timestamp"])
    nonempty = [dates[name] for _, name in WINDOWS if dates[name]]
    for previous, following in zip(nonempty, nonempty[1:]):
        if max(previous) >= min(following):
            raise ValueError("Split decision times are not strictly chronological")
    return result
