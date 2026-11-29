import csv
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from app.services.production_pair_feature_adapter import _build_approved_formula_inputs
from scripts.prepare_duplicate_payment_ml_datasets import FEATURE_COLUMNS
from scripts.synthetic_payment_dataset.export import build_dataset, export_dataset
from scripts.synthetic_payment_dataset.snapshot import build_snapshot, calculate_features
from scripts.synthetic_payment_dataset.source import PILOT_COUNTS, TARGET_COUNTS, generate_sources, timestamp
from scripts.synthetic_payment_dataset.validation import assign_splits, validate_sources
from scripts.train_duplicate_payment_baseline import load_split, prepare_features


def small_counts(**overrides):
    return {name: overrides.get(name, 0) for name in TARGET_COUNTS}


def test_each_scenario_builds_and_validates():
    for scenario in TARGET_COUNTS:
        data, features, report = build_dataset(small_counts(**{scenario: 3}), 42)
        assert len(data["pairs"]) == 3
        assert report["overall_pass"]
        assert len(features) == (0 if scenario == "voided_reversed" else 3)
        assert {pair["split_name"] for pair in data["pairs"]} <= {"train", "validation", "test"}


def test_partial_is_same_invoice_with_distinct_partial_settlements():
    data, features, _ = build_dataset(small_counts(partial=3), 5)
    pair = data["pairs"][0]
    assert pair["invoice_id_a"] == pair["invoice_id_b"]
    assert pair["payment_id_a"] != pair["payment_id_b"]
    assert pair["label"] == "not_duplicate"
    assert data["evidence_metadata"][0]["outcome"] == "authorized_plan"
    assert features[0]["paidAmountMatch"] is True
    assert features[0]["paidAmountSimilarity"] == 1
    _, snapshot = build_snapshot(data, pair)
    total = sum(a.allocated_amount for a in snapshot.allocations.values())
    invoice = next(i for i in data["invoices"] if i["invoice_id"] == pair["invoice_id_a"])
    assert features[0]["partialPaymentRatio"] == float(min(Decimal("1"), total / invoice["total_amount"]))


def test_duplicate_is_distinct_settlements_of_same_obligation():
    data, _, _ = build_dataset(small_counts(duplicate=2), 5)
    for pair, evidence in zip(data["pairs"], data["evidence_metadata"]):
        assert pair["label"] == "duplicate"
        assert pair["allocation_id_a"] != pair["allocation_id_b"]
        assert evidence["settlement_evidence_a"] != evidence["settlement_evidence_b"]
        assert evidence["obligation_id_a"] == evidence["obligation_id_b"]
        assert evidence["outcome"] == "unauthorized_repeat"


def test_edge_evidence_and_void_cohort():
    data, features, report = build_dataset(small_counts(edge=9, voided_reversed=3), 5)
    assert {item["outcome"] for item in data["evidence_metadata"]} == {
        "unauthorized_repeat", "authorized_excess", "unknown",
    }
    assert report["excluded_voided"] == 3
    assert len(features) == 9
    for pair in data["pairs"]:
        if pair["eligibility"] != "eligible":
            assert pair["label"] == "uncertain"
            assert build_snapshot(data, pair) is None
            assert any(event["event_type"] == "reversal" and event["entity_id"] == pair["payment_id_b"] for event in data["event_timeline"])
        else:
            invoice = next(row for row in data["invoices"] if row["invoice_id"] == pair["invoice_id_a"])
            amounts = [row["allocated_amount"] for row in data["allocations"] if row["invoice_id"] == invoice["invoice_id"]]
            assert sum(amounts) > invoice["total_amount"]


def test_invalid_evidence_fails_and_uncertain_is_preserved():
    data = generate_sources(small_counts(partial=1), 5)
    data["evidence_metadata"][0]["authorization_id"] = ""
    with unittest.TestCase().assertRaisesRegex(ValueError, "unsupported label evidence"):
        validate_sources(data)
    data = generate_sources(small_counts(edge=9), 5)
    assert any(item["label"] == "uncertain" for item in data["evidence_metadata"])
    validate_sources(data)


def test_invalid_financial_sources_are_rejected():
    for collection, field, invalid in (
        ("payments", "payment_currency", "XYZ"),
        ("payments", "paid_amount", Decimal("-1")),
        ("allocations", "allocated_amount", Decimal("999999999")),
        ("invoices", "total_amount", Decimal("NaN")),
    ):
        data = generate_sources(small_counts(partial=1), 5)
        data[collection][0][field] = invalid
        with unittest.TestCase().assertRaises(ValueError):
            validate_sources(data)


def test_selected_payment_unavailable_at_cutoff_fails():
    data = generate_sources(small_counts(partial=1), 5)
    pair = data["pairs"][0]
    event = next(event for event in data["event_timeline"] if event["event_id"] == data["evidence_metadata"][0]["settlement_evidence_b"])
    event["available_at"] = pair["pair_decision_timestamp"] + timedelta(days=1)
    with unittest.TestCase().assertRaisesRegex(ValueError, "unavailable at cutoff"):
        build_snapshot(data, pair)


def test_future_sibling_not_in_aggregate_and_active_invalid_sibling_rejected():
    data = generate_sources(small_counts(partial=1), 5)
    pair = data["pairs"][0]
    baseline = calculate_features(build_snapshot(data, pair))
    payment = deepcopy(data["payments"][0])
    payment.update(payment_id="PAY-SIBLING", paid_amount=Decimal("10"))
    allocation = deepcopy(data["allocations"][0])
    allocation.update(allocation_id="ALLOC-SIBLING", payment_id="PAY-SIBLING", allocated_amount=Decimal("10"))
    data["payments"].append(payment)
    data["allocations"].append(allocation)
    for event_id, entity_type, entity_id, event_type in (
        ("SET-SIBLING", "payment", "PAY-SIBLING", "settlement"),
        ("ALLOCATED-SIBLING", "allocation", "ALLOC-SIBLING", "allocation"),
    ):
        data["event_timeline"].append({
            "event_id": event_id, "entity_type": entity_type, "entity_id": entity_id,
            "event_type": event_type, "effective_at": timestamp(payment["payment_date"]),
            "available_at": pair["pair_decision_timestamp"] + timedelta(days=1),
        })
    assert calculate_features(build_snapshot(data, pair)) == baseline
    for event in data["event_timeline"]:
        if event["event_id"] in {"SET-SIBLING", "ALLOCATED-SIBLING"}:
            event["available_at"] = event["effective_at"]
    allocation["allocated_amount"] = Decimal("11")
    with unittest.TestCase().assertRaisesRegex(ValueError, "invalid active allocation"):
        build_snapshot(data, pair)


def test_voided_sibling_is_excluded_from_snapshot():
    data = generate_sources(small_counts(partial=1), 5)
    pair = data["pairs"][0]
    baseline = calculate_features(build_snapshot(data, pair))
    payment = deepcopy(data["payments"][0])
    payment.update(payment_id="PAY-VOID-SIBLING", voided_at=pair["pair_decision_timestamp"])
    allocation = deepcopy(data["allocations"][0])
    allocation.update(allocation_id="ALLOC-VOID-SIBLING", payment_id=payment["payment_id"])
    data["payments"].append(payment)
    data["allocations"].append(allocation)
    for event_id, entity_type, entity_id, event_type, day in (
        ("SET-VOID-SIBLING", "payment", payment["payment_id"], "settlement", timestamp(payment["payment_date"])),
        ("ALLOCATED-VOID-SIBLING", "allocation", allocation["allocation_id"], "allocation", timestamp(payment["payment_date"])),
        ("VOID-SIBLING", "payment", payment["payment_id"], "void", payment["voided_at"]),
    ):
        data["event_timeline"].append({
            "event_id": event_id, "entity_type": entity_type, "entity_id": entity_id,
            "event_type": event_type, "effective_at": day, "available_at": day,
        })
    validate_sources(data)
    assert calculate_features(build_snapshot(data, pair)) == baseline


def test_intraday_cutoff_and_future_reversal():
    data = generate_sources(small_counts(partial=1), 5)
    pair = data["pairs"][0]
    original = calculate_features(build_snapshot(data, pair))
    data["event_timeline"].append({
        "event_id": "FUTURE-REVERSAL", "entity_type": "payment",
        "entity_id": pair["payment_id_a"], "event_type": "reversal",
        "effective_at": pair["pair_decision_timestamp"] + timedelta(hours=1),
        "available_at": pair["pair_decision_timestamp"] + timedelta(hours=1),
    })
    validate_sources(data)
    assert calculate_features(build_snapshot(data, pair)) == original
    selected = next(event for event in data["event_timeline"] if event["event_id"] == data["evidence_metadata"][0]["settlement_evidence_b"])
    selected["available_at"] = pair["pair_decision_timestamp"] + timedelta(hours=1)
    with unittest.TestCase().assertRaisesRegex(ValueError, "unavailable at cutoff"):
        build_snapshot(data, pair)


def test_pilot_coverage_overlaps_and_collision_reporting():
    data, features, report = build_dataset(PILOT_COUNTS, 20261129)
    pairs = data["pairs"]
    assert sum(PILOT_COUNTS.values()) == 90
    assert len(pairs) == 90
    assert all(
        report["scenario_counts_by_split"][split].get(scenario, 0) > 0
        for split in ("train", "validation", "test")
        for scenario in TARGET_COUNTS
    )
    metadata = {row["pair_id"]: row for row in data["evidence_metadata"]}
    payments = {row["payment_id"]: row for row in data["payments"]}
    vectors = {row["pair_id"]: row for row in features}
    for split in ("train", "validation", "test"):
        partials = [pair for pair in pairs if pair["split_name"] == split and metadata[pair["pair_id"]]["scenario"] == "partial"]
        duplicates = [pair for pair in pairs if pair["split_name"] == split and metadata[pair["pair_id"]]["scenario"] == "duplicate"]
        assert partials and duplicates
        assert all(pair["invoice_id_a"] == pair["invoice_id_b"] for pair in partials)
        assert any(payments[p["payment_id_a"]]["paid_amount"] == payments[p["payment_id_b"]]["paid_amount"] for p in partials)
        assert any(payments[p["payment_id_a"]]["paid_amount"] != payments[p["payment_id_b"]]["paid_amount"] for p in partials)
        assert any(payments[p["payment_id_a"]]["payment_date"] != payments[p["payment_id_b"]]["payment_date"] for p in partials)
        assert any(vectors[p["pair_id"]]["paymentReferenceSimilarity"] == 1 for p in partials)
        assert len({vectors[p["pair_id"]]["partialPaymentRatio"] for p in partials}) > 1
    for feature in ("partialPaymentRatio", "paymentReferenceSimilarity", "amountSimilarity", "invoiceNumberSimilarity"):
        assert report["partial_duplicate_feature_overlaps"][feature]
    assert report["opposite_label_feature_collisions"]
    assert not report["coverage_warnings"]
    assert len({event["effective_at"] for event in data["event_timeline"] if event["event_type"] == "reversal"}) > 1


def test_duplicate_and_mirrored_pairs_rejected():
    data = generate_sources(small_counts(partial=1), 5)
    original = data["pairs"][0]
    mirrored = deepcopy(original)
    mirrored["pair_id"] = "MIRROR"
    for field in ("invoice_id", "supplier_id", "payment_id", "allocation_id"):
        mirrored[f"{field}_a"], mirrored[f"{field}_b"] = mirrored[f"{field}_b"], mirrored[f"{field}_a"]
    evidence = deepcopy(data["evidence_metadata"][0])
    evidence["pair_id"] = "MIRROR"
    data["pairs"].append(mirrored)
    data["evidence_metadata"].append(evidence)
    with unittest.TestCase().assertRaisesRegex(ValueError, "repeated allocation pair"):
        validate_sources(data)


def test_connected_components_cannot_cross_split_windows():
    data = generate_sources(small_counts(partial=12), 5)
    first = data["pairs"][0]
    other = next(pair for pair in data["pairs"] if pair["time_window"] != first["time_window"])
    other["supplier_id_a"] = first["supplier_id_a"]
    with unittest.TestCase().assertRaisesRegex(ValueError, "component spans"):
        assign_splits(data)


def test_shared_features_equal_production_adapter_mapping():
    data = generate_sources(small_counts(partial=1), 5)
    pair = data["pairs"][0]
    formula_pair, pilot = build_snapshot(data, pair)
    source_invoice = data["invoices"][0]
    extraction = SimpleNamespace(
        isReviewed=True,
        reviewedFieldsJson={
            "vendorName": source_invoice["vendor_name_reviewed"],
            "invoiceNumber": source_invoice["invoice_number"],
            "invoiceDate": source_invoice["invoice_date"],
            "totalAmount": source_invoice["total_amount"],
            "currency": source_invoice["currency"],
            "paymentTerms": source_invoice["payment_terms"],
        },
        reviewedData={}, extractedFieldsJson={}, confidenceScore=None,
    )
    records = []
    active_ids = set(pilot.allocations)
    for payment, allocation in zip(data["payments"], data["allocations"]):
        if allocation["allocation_id"] not in active_ids:
            continue
        payment_obj = SimpleNamespace(
            paymentDate=payment["payment_date"], currency=payment["payment_currency"],
            paymentReference=payment["payment_reference"], paymentRunId=payment["payment_run_id"],
        )
        records.append(SimpleNamespace(
            id=allocation["allocation_id"], invoiceId=1,
            allocatedAmount=allocation["allocated_amount"], payment=payment_obj,
        ))
    production_pair, production_pilot = _build_approved_formula_inputs(
        records[0], records[1], extraction, extraction, records, records,
    )
    generated = calculate_features((formula_pair, pilot))
    production = calculate_features((production_pair, production_pilot))
    assert {k: v for k, v in generated.items() if k != "pair_id"} == {
        k: v for k, v in production.items() if k != "pair_id"
    }
    assert tuple(generated)[1:] == FEATURE_COLUMNS


def test_export_roundtrip_training_schema_and_reproducibility():
    temporary_directory = tempfile.TemporaryDirectory()
    tmp_path = Path(temporary_directory.name)
    outputs = [tmp_path / "first", tmp_path / "second"]
    manifests = [export_dataset(path, PILOT_COUNTS, 17) for path in outputs]
    assert manifests[0] == manifests[1]
    assert manifests[0]["source_counts"]["pairs"] == sum(PILOT_COUNTS.values())
    assert manifests[0]["eligible_features"] == sum(PILOT_COUNTS.values()) - PILOT_COUNTS["voided_reversed"]
    assert manifests[0]["eligible_uncertain_excluded_from_binary"] > 0
    for file in outputs[0].rglob("*"):
        if file.is_file():
            assert file.read_bytes() == (outputs[1] / file.relative_to(outputs[0])).read_bytes()
    with (outputs[0] / "predictive_pair_features.csv").open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == ["pair_id", *FEATURE_COLUMNS]
        assert len(list(reader)) == manifests[0]["eligible_features"]
    for split in ("train", "validation", "test"):
        frame = load_split(outputs[0] / "prepared" / f"binary_{split}.csv", split)
        x, y = prepare_features(frame)
        assert tuple(x.columns) == FEATURE_COLUMNS
        assert len(x) == len(y) == manifests[0]["binary_split_counts"][split]
    assert json.loads((outputs[0] / "validation_report.json").read_text())["overall_pass"]
    with unittest.TestCase().assertRaises(FileExistsError):
        export_dataset(outputs[0], PILOT_COUNTS, 17)
    temporary_directory.cleanup()


def test_invalid_scenario_configuration_is_rejected():
    with unittest.TestCase().assertRaisesRegex(ValueError, "Scenario names"):
        generate_sources({"partial": 1}, 5)
    with unittest.TestCase().assertRaisesRegex(ValueError, "non-negative"):
        generate_sources(small_counts(partial=-1), 5)
    with unittest.TestCase().assertRaisesRegex(ValueError, "At least one"):
        generate_sources(small_counts(), 5)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(
        unittest.FunctionTestCase(value)
        for name, value in globals().items()
        if name.startswith("test_") and callable(value)
    )
