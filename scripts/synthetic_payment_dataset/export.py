"""Validate, calculate, and export a new synthetic dataset version."""

import csv
import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from scripts.generate_predictive_pair_features import _serialize_value
from scripts.prepare_duplicate_payment_ml_datasets import FEATURE_COLUMNS, OUTPUT_COLUMNS, join_binary_features
from scripts.synthetic_payment_dataset.snapshot import build_snapshot, calculate_features
from scripts.synthetic_payment_dataset.source import VERSION, generate_sources
from scripts.synthetic_payment_dataset.validation import assign_splits, validate_sources


ROOT = Path(__file__).resolve().parents[2]
ORIGINAL_PILOT = ROOT / "data" / "synthetic" / "duplicate_payment_pilot"
EXPANDED_PILOT = ROOT / "data" / "synthetic" / "duplicate_payment_expanded_v1_pilot"


def _serialize(value):
    if isinstance(value, date):
        return value.isoformat()
    return _serialize_value(value)


def build_dataset(counts: dict[str, int], seed: int) -> tuple[dict, list[dict], dict]:
    data = generate_sources(counts, seed)
    validate_sources(data)
    splits = assign_splits(data)
    features = []
    for pair in data["pairs"]:
        pair["split_name"] = splits[pair["pair_id"]]
        snapshot = build_snapshot(data, pair)
        pair["eligibility"] = "eligible" if snapshot is not None else "voided_selected_payment"
        if snapshot is not None:
            features.append(calculate_features(snapshot))
    evidence = {row["pair_id"]: row for row in data["evidence_metadata"]}
    feature_by_id = {row["pair_id"]: row for row in features}
    vectors = defaultdict(list)
    feature_distributions = {}
    for pair in data["pairs"]:
        row = feature_by_id.get(pair["pair_id"])
        if row is not None:
            vector = tuple(_serialize(row[name]) for name in FEATURE_COLUMNS)
            vectors[vector].append({"pair_id": pair["pair_id"], "label": pair["label"],
                                    "scenario": evidence[pair["pair_id"]]["scenario"], "split": pair["split_name"]})
            for name in FEATURE_COLUMNS:
                distribution = feature_distributions.setdefault(name, {})
                for category, value in (("label", pair["label"]), ("scenario", evidence[pair["pair_id"]]["scenario"]), ("split", pair["split_name"])):
                    key = f"{category}:{value}"
                    counts_by_value = distribution.setdefault(key, {})
                    feature_value = _serialize(row[name]) or "<null>"
                    counts_by_value[feature_value] = counts_by_value.get(feature_value, 0) + 1
    collisions = [
        {"features": dict(zip(FEATURE_COLUMNS, vector)), "pairs": entries}
        for vector, entries in vectors.items()
        if {entry["label"] for entry in entries} >= {"duplicate", "not_duplicate"}
    ]
    scenario_by_split = {
        split: dict(Counter(evidence[pair["pair_id"]]["scenario"] for pair in data["pairs"] if pair["split_name"] == split))
        for split in ("train", "validation", "test")
    }
    overlaps = {}
    for name in FEATURE_COLUMNS:
        values = {}
        for scenario in ("partial", "duplicate"):
            values[scenario] = {
                _serialize(feature_by_id[pair["pair_id"]][name])
                for pair in data["pairs"]
                if evidence[pair["pair_id"]]["scenario"] == scenario and pair["pair_id"] in feature_by_id
                and feature_by_id[pair["pair_id"]][name] is not None
            }
        overlaps[name] = sorted(values["partial"] & values["duplicate"])
    report = {
        "overall_pass": True,
        "checks": ["source_relationships", "evidence", "canonical_pairs", "cutoff_snapshots",
                   "production_allocation_eligibility", "connected_split_isolation", "chronological_splits",
                   "approved_feature_order"],
        "pairs": len(data["pairs"]),
        "eligible": len(features),
        "excluded_voided": sum(pair["eligibility"] != "eligible" for pair in data["pairs"]),
        "uncertain": sum(pair["label"] == "uncertain" for pair in data["pairs"]),
        "split_counts": {
            split: dict(Counter(pair["label"] for pair in data["pairs"] if pair["split_name"] == split))
            for split in ("train", "validation", "test")
        },
        "scenario_counts_by_split": scenario_by_split,
        "feature_distributions": feature_distributions,
        "partial_duplicate_feature_overlaps": overlaps,
        "opposite_label_feature_collisions": collisions,
        "coverage_warnings": [
            f"{scenario} has no eligible cases in {split}"
            for scenario in ("partial", "duplicate")
            for split in ("train", "validation", "test")
            if not any(
                evidence[pair["pair_id"]]["scenario"] == scenario
                and pair["split_name"] == split and pair["pair_id"] in feature_by_id
                for pair in data["pairs"]
            )
        ],
        "notes": ["Feature collisions reflect evidence-based labels and are not relabelled.",
                  "Timestamped synthetic snapshots do not establish historical production API parity."],
    }
    return data, features, report


def _write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    for row in rows:
        if set(row) != set(fields):
            raise ValueError(f"{path}: inconsistent CSV row columns")
    serialized = [{field: _serialize(row[field]) for field in fields} for row in rows]
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="raise")
        writer.writeheader()
        writer.writerows(serialized)
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != fields or list(reader) != serialized:
            raise ValueError(f"CSV round-trip failed: {path}")


def export_dataset(output: Path, counts: dict[str, int], seed: int) -> dict:
    output = output.resolve()
    for pilot in (ORIGINAL_PILOT.resolve(), EXPANDED_PILOT.resolve()):
        if output == pilot or pilot in output.parents or output in pilot.parents:
            raise ValueError("Output must not overlap an existing pilot directory")
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    data, features, report = build_dataset(counts, seed)
    feature_rows = {
        row["pair_id"]: {key: _serialize(value) for key, value in row.items()}
        for row in features
    }
    targets = {
        pair["pair_id"]: (pair["label"], pair["split_name"])
        for pair in data["pairs"] if pair["eligibility"] == "eligible"
    }
    split_rows, uncertain_excluded = join_binary_features(feature_rows, targets)
    output.mkdir(parents=True, exist_ok=False)
    for name, rows in data.items():
        if rows:
            _write_csv(output / f"{name}.csv", list(rows[0]), rows)
        else:
            raise ValueError(f"Missing generated rows for {name}")
    _write_csv(output / "predictive_pair_features.csv", ["pair_id", *FEATURE_COLUMNS], features)
    _write_csv(output / "uncertain_pairs.csv", list(data["pairs"][0]), [pair for pair in data["pairs"] if pair["label"] == "uncertain"])
    _write_csv(output / "ineligible_pairs.csv", list(data["pairs"][0]), [pair for pair in data["pairs"] if pair["eligibility"] != "eligible"])
    prepared = output / "prepared"
    prepared.mkdir()
    for split, rows in split_rows.items():
        _write_csv(prepared / f"binary_{split}.csv", list(OUTPUT_COLUMNS), rows)
    report["checks"].append("csv_roundtrip")
    manifest = {
        "dataset_version": VERSION, "generator_seed": seed, "scenario_counts": counts,
        "source_counts": {name: len(rows) for name, rows in data.items()},
        "label_counts": dict(Counter(pair["label"] for pair in data["pairs"])),
        "eligible_features": len(features),
        "eligible_uncertain_excluded_from_binary": uncertain_excluded,
        "binary_split_counts": {name: len(rows) for name, rows in split_rows.items()},
        "feature_columns": list(FEATURE_COLUMNS),
        "evidence": "synthetic; not independently verified real-world data",
    }
    for name, contents in (("manifest.json", manifest), ("validation_report.json", report)):
        with (output / name).open("x", encoding="utf-8") as stream:
            json.dump(contents, stream, indent=2)
            stream.write("\n")
    return manifest
