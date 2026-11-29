"""Generate source records and explicitly evidenced payment scenarios."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from random import Random

VERSION = "synthetic-payments-v2"
TARGET_COUNTS = {
    "duplicate": 250, "partial": 200, "instalment": 150,
    "similar_invoices": 150, "different_vendors": 100,
    "voided_reversed": 75, "edge": 75,
}
PILOT_COUNTS = {name: 12 if name == "edge" else 13 for name in TARGET_COUNTS}
WINDOWS = (
    (date(2024, 1, 1), "train"),
    (date(2025, 1, 1), "validation"),
    (date(2026, 1, 1), "test"),
)


def timestamp(day: date, hour: int = 12) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=timezone.utc)


def build_scenario(scenario: str, rng: Random, total: Decimal) -> dict:
    if scenario not in TARGET_COUNTS:
        raise ValueError(f"Unknown scenario: {scenario}")
    fractions = (
        (Decimal(".20"), Decimal(".30")),
        (Decimal(".25"), Decimal(".25")),
        (Decimal(".35"), Decimal(".35")),
        (Decimal(".30"), Decimal(".40")),
        (Decimal(".45"), Decimal(".45")),
    )
    a, b = rng.choice(fractions)
    if scenario == "edge":
        a, b = Decimal("1"), Decimal(".25")
    return {
        "same_invoice": scenario in {"partial", "instalment", "edge", "voided_reversed"}
                        or (scenario == "duplicate" and rng.choice((True, False))),
        "distinct_supplier": scenario == "different_vendors",
        "distinct_obligation": scenario in {"similar_invoices", "different_vendors"},
        "voided_reversed": scenario == "voided_reversed",
        "amount_a": total * a, "amount_b": total * b,
    }


def build_evidence(scenario: str, case: str, obligation_a: str, obligation_b: str, edge_choice: int) -> dict:
    if scenario == "duplicate":
        outcome, label = "unauthorized_repeat", "duplicate"
    elif scenario in {"partial", "instalment"}:
        outcome, label = "authorized_plan", "not_duplicate"
    elif scenario in {"similar_invoices", "different_vendors"}:
        outcome, label = "distinct_obligations", "not_duplicate"
    elif scenario == "voided_reversed":
        outcome, label = "unknown", "uncertain"
    elif scenario == "edge":
        outcome, label = (
            ("unauthorized_repeat", "duplicate"),
            ("authorized_excess", "not_duplicate"),
            ("unknown", "uncertain"),
        )[edge_choice]
    else:
        raise ValueError(f"Unknown scenario: {scenario}")
    return {
        "obligation_id_a": obligation_a, "obligation_id_b": obligation_b,
        "outcome": outcome, "label": label, "evidence_source": "synthetic_ground_truth",
        "authorization_id": f"AUTH-{case}" if outcome in {"authorized_plan", "authorized_excess"} else "",
        "plan_type": scenario if scenario in {"partial", "instalment"} else "",
        "settlement_evidence_a": f"SET-{case}-A", "settlement_evidence_b": f"SET-{case}-B",
    }


def generate_sources(counts: dict[str, int], seed: int) -> dict:
    if set(counts) != set(TARGET_COUNTS):
        raise ValueError(f"Scenario names must be exactly {sorted(TARGET_COUNTS)}")
    if any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in counts.values()):
        raise ValueError("Scenario counts must be non-negative integers")
    if not sum(counts.values()):
        raise ValueError("At least one scenario is required")
    rng = Random(seed)
    data = {n: [] for n in ("suppliers", "invoices", "payments", "allocations", "pairs", "evidence_metadata", "event_timeline")}
    serial = 0

    def event(event_id, entity_type, entity_id, kind, effective, available=None):
        data["event_timeline"].append({
            "event_id": event_id, "entity_type": entity_type, "entity_id": entity_id,
            "event_type": kind, "effective_at": effective, "available_at": available or effective,
        })

    for scenario, count in counts.items():
        for _ in range(count):
            serial += 1
            case = f"{serial:05d}"
            total = Decimal(rng.randrange(50, 1000) * 10)
            spec = build_scenario(scenario, rng, total)
            same_day = rng.choice((True, False))
            second_delay = rng.choice((1, 3, 5, 9))
            reference_variant = rng.randrange(5)
            terms = rng.choice(("Net 15", "Net 30", "Net 45", "Due on receipt"))
            currency = rng.choice(("INR", "USD", "EUR"))
            number = rng.choice(("INV", "BILL", "AP", "TX")) + f"-{rng.randrange(10000, 99999)}"
            prefix = rng.choice(("Cedar", "Harbor", "Willow", "Orchid", "Mesa", "Pine", "River", "Stone"))
            suffix = rng.choice(("Services", "Supply", "Trading", "Industries"))
            sibling_kind = rng.choice(("none", "active", "two_active", "voided", "future"))
            run_kind = rng.randrange(4)
            edge_choice = rng.randrange(3)
            start, window = rng.choice(WINDOWS)
            invoice_day = start + timedelta(days=rng.randrange(1, 75))
            first_day = invoice_day + timedelta(days=rng.randrange(8, 14))
            second_day = first_day if same_day else first_day + timedelta(days=second_delay)
            decision_day = second_day + timedelta(days=3)
            cutoff = timestamp(decision_day, 16)
            invoice_a = f"INV-{case}-A"
            invoice_b = invoice_a if spec["same_invoice"] else f"INV-{case}-B"
            supplier_a = f"SUP-{case}-A"
            supplier_b = f"SUP-{case}-B" if spec["distinct_supplier"] else supplier_a
            obligation_a = f"OBL-{case}-A"
            obligation_b = f"OBL-{case}-B" if spec["distinct_obligation"] else obligation_a
            amount_a, amount_b = spec["amount_a"], spec["amount_b"]
            ref_a, ref_b = (
                (f"TRX-{case}-A", f"TRX-{case}-B"),
                (f"PAY-{case}", f"PAY-{case}"),
                (f"TRX-{case}", f"OTHER-{case}"),
                (None, f"PAY-{case}"),
                (f"REF-{case}", f"REF-{case}-COPY"),
            )[reference_variant]
            run_a, run_b = (
                (None, None), (f"RUN-{case}", f"RUN-{case}"),
                (f"RUN-{case}-A", f"RUN-{case}-B"), (None, f"RUN-{case}"),
            )[run_kind]
            for supplier in dict.fromkeys((supplier_a, supplier_b)):
                vendor = f"{prefix} {suffix} {supplier[-7:]}"
                data["suppliers"].append({
                    "supplier_id": supplier, "supplier_name": vendor,
                    "supplier_name_normalized": "".join(c.lower() for c in vendor if c.isalnum()),
                    "supplier_country": "IN", "supplier_tax_id_masked": "", "supplier_bank_id_masked": "",
                })
            vendors = {row["supplier_id"]: row["supplier_name"] for row in data["suppliers"][-2:]}
            if supplier_a not in vendors:
                vendors[supplier_a] = data["suppliers"][-1]["supplier_name"]
            invoice_b_total = total if rng.random() < .5 else total * Decimal(".80")
            for inv, supplier, obligation in dict.fromkeys(((invoice_a, supplier_a, obligation_a), (invoice_b, supplier_b, obligation_b))):
                second = inv != invoice_a
                day = invoice_day + timedelta(days=rng.choice((0, 0, 2, 5))) if second else invoice_day
                value = invoice_b_total if second else total
                invoice_number = number + (rng.choice(("", "", "-B", "X")) if second else "")
                invoice_terms = rng.choice((terms, terms, "Net 60")) if second else terms
                data["invoices"].append({
                    "invoice_id": inv, "supplier_id": supplier, "source_document_id": f"DOC-{inv}",
                    "obligation_id": obligation, "invoice_number": invoice_number,
                    "vendor_name": vendors[supplier], "vendor_name_reviewed": vendors[supplier],
                    "invoice_date": day, "due_date": day + timedelta(days=30),
                    "subtotal": value, "tax_amount": Decimal("0"), "total_amount": value,
                    "currency": currency, "payment_terms": invoice_terms, "po_number": "",
                    "is_reviewed": True, "ocr_confidence": None, "invoice_status": "reviewed",
                })
                event(f"REVIEW-{inv}", "invoice", inv, "review", timestamp(day, 8))

            def add_payment(side, inv, supplier, amount, paid_at, reference, run, void_at=None, available_at=None):
                payment_id, allocation_id = f"PAY-{case}-{side}", f"ALLOC-{case}-{side}"
                data["payments"].append({
                    "payment_id": payment_id, "invoice_id": inv, "supplier_id": supplier,
                    "payment_date": paid_at.date(), "paid_amount": amount, "payment_currency": currency,
                    "payment_reference": reference, "payment_run_id": run,
                    "payment_status": None, "voided_at": void_at,
                })
                data["allocations"].append({
                    "allocation_id": allocation_id, "invoice_id": inv, "payment_id": payment_id,
                    "allocated_amount": amount, "allocation_status": "confirmed_paid", "settlement_event": "settled",
                })
                event(f"SET-{case}-{side}", "payment", payment_id, "settlement", paid_at, available_at)
                event(f"ALLOCATED-{case}-{side}", "allocation", allocation_id, "allocation", paid_at, available_at)
                if void_at is not None:
                    event(f"VOID-{case}-{side}", "payment", payment_id, "void", void_at)

            void_at = timestamp(decision_day, 10) if spec["voided_reversed"] else None
            add_payment("A", invoice_a, supplier_a, amount_a, timestamp(first_day, 10), ref_a, run_a)
            add_payment("B", invoice_b, supplier_b, amount_b, timestamp(second_day, 11), ref_b, run_b, void_at)
            if void_at:
                event(f"REVERSAL-{case}-B", "payment", f"PAY-{case}-B", "reversal", void_at)
            if sibling_kind == "active":
                future_reversal = timestamp(decision_day + timedelta(days=4), 9)
                event(f"REVERSAL-{case}-A", "payment", f"PAY-{case}-A", "reversal", future_reversal)
            if sibling_kind != "none":
                for n in range(2 if sibling_kind == "two_active" else 1):
                    sibling_day = first_day - timedelta(days=1 + n)
                    sibling_void = timestamp(decision_day, 9) if sibling_kind == "voided" else None
                    availability = timestamp(decision_day + timedelta(days=2), 9) if sibling_kind == "future" else None
                    add_payment(f"S{n + 1}", invoice_a, supplier_a, total * Decimal(".02"),
                                timestamp(sibling_day, 10), f"PREV-{case}-{n}", None, sibling_void, availability)
                if sibling_kind == "future":
                    future = timestamp(decision_day + timedelta(days=3), 9)
                    event(f"REVERSAL-{case}-S1", "payment", f"PAY-{case}-S1", "reversal", future)
            evidence = build_evidence(scenario, case, obligation_a, obligation_b, edge_choice)
            evidence.update({
                "pair_id": f"PAIR-{case}", "scenario": scenario,
                "plan_schedule": f"{amount_a}@{first_day.isoformat()}|{amount_b}@{second_day.isoformat()}" if evidence["plan_type"] else "",
                "adjudicated_at": cutoff, "dataset_version": VERSION, "generator_seed": seed,
            })
            data["evidence_metadata"].append(evidence)
            data["pairs"].append({
                "pair_id": f"PAIR-{case}", "invoice_id_a": invoice_a, "invoice_id_b": invoice_b,
                "supplier_id_a": supplier_a, "supplier_id_b": supplier_b,
                "payment_id_a": f"PAY-{case}-A", "payment_id_b": f"PAY-{case}-B",
                "allocation_id_a": f"ALLOC-{case}-A", "allocation_id_b": f"ALLOC-{case}-B",
                "pair_decision_timestamp": cutoff, "label": evidence["label"],
                "time_window": window, "dataset_version": VERSION,
            })
    return data
