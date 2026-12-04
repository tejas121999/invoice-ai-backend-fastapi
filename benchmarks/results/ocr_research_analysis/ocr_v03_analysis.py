"""Reconcile saved OCR-V02A evidence and create offline OCR-V03 research outputs."""

import csv
import hashlib
import json
import statistics
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pymupdf
from dateutil import parser as date_parser

ROOT = Path(__file__).resolve().parents[3]
BENCHMARKS = ROOT / "benchmarks"
OUTPUT = Path(__file__).resolve().parent
V2 = BENCHMARKS / "results" / "ocr_validation_v2"
V3 = BENCHMARKS / "results" / "ocr_validation_v3"
SOURCE_GT = BENCHMARKS / "ground_truth" / "ocr_v02a_source_ground_truth.json"
DERIVED_GT = BENCHMARKS / "ground_truth" / "ocr_v02a_derived_ground_truth.json"
BENCHMARK_SCRIPT = BENCHMARKS / "ocr_v02a_validation_script.py"
FIELDS = (
    "invoiceNumber", "vendorName", "invoiceDate", "dueDate",
    "subtotal", "taxAmount", "totalAmount", "currency",
)
CORE = ("invoiceNumber", "vendorName", "invoiceDate", "totalAmount")
COLUMNS = {
    "invoiceNumber": "invoice_number",
    "vendorName": "vendor_name",
    "invoiceDate": "invoice_date",
    "dueDate": "due_date",
    "subtotal": "subtotal",
    "taxAmount": "tax_amount",
    "totalAmount": "total_amount",
    "currency": "currency",
}
CATEGORIES = [
    ("single_page_digital_pdf", "Single-page digital PDF"),
    ("multi_page_digital_pdf", "Multi-page digital PDF"),
    ("single_page_scanned_pdf", "Single-page simulated scan"),
    ("multi_page_scanned_pdf", "Multi-page simulated scan"),
    ("mixed_pdf", "Mixed PDF"),
    ("jpg_invoice", "JPG invoice"),
    ("png_invoice", "PNG invoice"),
    ("noisy_image", "Noisy image"),
]
OUTPUT_NAMES = (
    "table1_ocr_benchmark_summary.csv",
    "table2_field_accuracy.csv",
    "table3_document_category_accuracy.csv",
    "table4_extraction_error_analysis.csv",
    "table5_processing_performance.csv",
    "ocr_research_findings.md",
    "OCR-V03_COMPLETION_REPORT.md",
    "figure1_ocr_field_accuracy.png",
    "figure2_ocr_accuracy_by_document_category.png",
    "figure3_ocr_processing_duration.png",
)


def fail(message):
    raise RuntimeError(f"Evidence reconciliation failed: {message}")


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(name, rows):
    if not rows:
        fail(f"refusing to write an empty table: {name}")
    path = OUTPUT / name
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def percentage(numerator, denominator):
    return round(100 * numerator / denominator, 2) if denominator else None


def normalized(field, value):
    if value is None or value == "":
        return None
    if field in ("invoiceDate", "dueDate"):
        return date.fromisoformat(str(value)[:10]).isoformat()
    if field in ("subtotal", "taxAmount", "totalAmount"):
        return Decimal(str(value).replace(",", "").strip())
    if field == "vendorName":
        return " ".join(str(value).split()).casefold()
    if field == "currency":
        value = str(value).strip().upper()
        return {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}.get(value, value)
    return str(value).strip()


def ratio(correct, total):
    return f"{correct}/{total}" + (
        f" ({percentage(correct, total):.2f}%)" if total else " (N/A)"
    )


def verify_inputs():
    v2_manifest = read_json(V2 / "benchmark_manifest.json")
    v3_manifest = read_json(V3 / "benchmark_manifest.json")
    source_gt = read_json(SOURCE_GT)
    derived_gt = read_json(DERIVED_GT)
    if file_hash(SOURCE_GT) != v3_manifest["source_ground_truth"]["sha256"]:
        fail("source ground-truth SHA-256 differs from v3 manifest")
    if file_hash(DERIVED_GT) != v3_manifest["derived_ground_truth"]["sha256"]:
        fail("derived ground-truth SHA-256 differs from v3 manifest")
    baseline_hashes = v3_manifest["baseline_evidence_sha256"]
    actual_baseline = {p.name: file_hash(p) for p in V2.iterdir() if p.is_file()}
    if actual_baseline != baseline_hashes:
        fail("v2 evidence inventory or SHA-256 differs from v3 recorded baseline")

    sources = source_gt["samples"]
    if len(sources) != 10 or len({s["sample_id"] for s in sources}) != 10:
        fail("source inventory does not contain 10 unique IDs")
    for source in sources:
        path = BENCHMARKS / "samples" / "digital_pdf" / source["filename"]
        if file_hash(path) != source["sha256"]:
            fail(f"source hash mismatch for {source['sample_id']}")
        with pymupdf.open(path) as document:
            if document.page_count != source["expected_page_count"]:
                fail(f"source page-count mismatch for {source['sample_id']}")
    source_by_id = {s["sample_id"]: s for s in sources}
    old_docs = {x["document_id"]: x for x in v2_manifest["documents"]}
    new_docs = {x["document_id"]: x for x in v3_manifest["documents"]}
    derived_docs = {x["document_id"]: x for x in derived_gt["documents"]}
    if len(old_docs) != 10 or set(old_docs) != set(new_docs) or set(old_docs) != set(derived_docs):
        fail("benchmark document IDs or counts differ across manifests")
    for document_id, doc in new_docs.items():
        old = old_docs[document_id]
        derived = derived_docs[document_id]
        if old != derived or {
            key: value for key, value in doc.items()
            if key not in ("path", "sha256_verified")
        } != derived:
            fail(f"{document_id}: source lineage or document metadata differs")
        source = source_by_id[doc["source_document_id"]]
        if (
            doc["source_filename"] != source["filename"]
            or doc["expected_page_count"] != source["expected_page_count"]
            or doc["expected_fields"] != source["expected_fields"]
            or doc["field_status"] != source["field_status"]
        ):
            fail(f"{document_id}: expectations do not match independent source")
        sample_path = ROOT / doc["path"]
        if not sample_path.resolve().is_relative_to((BENCHMARKS / "samples").resolve()):
            fail(f"{document_id}: sample path outside benchmark directory")
        if file_hash(sample_path) != doc["sha256"]:
            fail(f"{document_id}: sample SHA-256 differs from v3 manifest")
    source_ids = {d["source_document_id"] for d in new_docs.values()}
    if source_ids != {"SRC-01", "SRC-02", "SRC-03"}:
        fail(f"unexpected source lineage: {sorted(source_ids)}")
    if Counter(d["category"] for d in new_docs.values()) != Counter(v3_manifest["coverage"]):
        fail("document categories differ from manifest")

    protected = {}
    for folder in (V2, V3):
        for path in folder.iterdir():
            if path.is_file():
                protected[str(path)] = file_hash(path)
    for path in (SOURCE_GT, DERIVED_GT, BENCHMARK_SCRIPT):
        protected[str(path)] = file_hash(path)
    return v3_manifest, new_docs, protected


def reconcile_run(directory, docs):
    extraction_rows = read_csv(directory / "extraction_results.csv")
    comparison_rows = read_csv(directory / "field_comparison.csv")
    timing_rows = read_csv(directory / "processing_timings.csv")
    summary = read_json(directory / "validation_summary.json")
    extraction = {r["document_id"]: r for r in extraction_rows}
    timings = {r["document_id"]: r for r in timing_rows}
    if len(extraction_rows) != 10 or len(extraction) != 10 or set(extraction) != set(docs):
        fail(f"{directory.name}: extraction document IDs not 10/10")
    if len(timing_rows) != 10 or len(timings) != 10 or set(timings) != set(docs):
        fail(f"{directory.name}: timing document IDs not 10/10")
    comparisons = {}
    for row in comparison_rows:
        key = (row["document_id"], row["field_name"])
        if key in comparisons:
            fail(f"{directory.name}: duplicate comparison {key}")
        comparisons[key] = row
    expected_keys = {(doc, field) for doc in docs for field in FIELDS}
    if set(comparisons) != expected_keys or len(comparison_rows) != 80:
        fail(f"{directory.name}: comparison records not 10 x 8")

    for document_id, doc in docs.items():
        result = extraction[document_id]
        timing = timings[document_id]
        for key in ("filename", "category", "source_document_id", "source_filename"):
            if result[key] != doc[key]:
                fail(f"{directory.name}: {document_id} extraction {key} mismatch")
        if int(result["expected_page_count"]) != doc["expected_page_count"]:
            fail(f"{directory.name}: {document_id} expected page mismatch")
        for key in ("filename", "document_type", "category", "expected_page_count",
                    "actual_page_count", "reading_duration_ms", "parsing_duration_ms",
                    "total_offline_processing_duration_ms"):
            if timing[key] != result[key]:
                fail(f"{directory.name}: {document_id} timing mismatch for {key}")
        modes = json.loads(result["page_extraction_modes"])
        if result["execution_success"] == "True":
            if (not result["raw_extracted_text"].strip()
                or int(result["actual_page_count"]) != doc["expected_page_count"]
                or len(modes) != doc["expected_page_count"]
                or result["extraction_error"]):
                fail(f"{directory.name}: {document_id} inconsistent execution status")
        for field in FIELDS:
            row = comparisons[(document_id, field)]
            expected = doc["expected_fields"][field]
            actual = result[COLUMNS[field]]
            status = doc["field_status"][field]
            if row["expected_status"] != status:
                fail(f"{directory.name}: {document_id} {field} expected status mismatch")
            if normalized(field, row["expected_value"]) != normalized(field, expected):
                fail(f"{directory.name}: {document_id} {field} expected value mismatch")
            if normalized(field, row["actual_value"]) != normalized(field, actual):
                fail(f"{directory.name}: {document_id} {field} actual value mismatch")
            if status == "unknown":
                calculated = "not_evaluable"
            elif status == "absent":
                calculated = "unexpected_extraction" if actual else "correctly_absent"
            elif not actual:
                calculated = "missing"
            else:
                calculated = (
                    "correct" if normalized(field, expected) == normalized(field, actual)
                    else "incorrect"
                )
            if calculated != row["match_status"]:
                fail(f"{directory.name}: {document_id} {field} classification mismatch")

    expected_rows = [r for r in comparison_rows if r["expected_status"] == "present"]
    core_rows = [r for r in expected_rows if r["field_name"] in CORE]
    absent = [r for r in comparison_rows if r["expected_status"] == "absent"]
    status_counts = Counter(r["match_status"] for r in comparison_rows)
    metrics = {
        "document_execution_success_rate": (
            sum(r["execution_success"] == "True" for r in extraction_rows), 10),
        "non_null_field_availability": (
            sum(bool(r[COLUMNS[f]]) for r in extraction_rows for f in FIELDS), 80),
        "expected_present_field_availability": (
            sum(bool(r["actual_value"]) for r in expected_rows), len(expected_rows)),
        "expected_present_field_accuracy": (status_counts["correct"], len(expected_rows)),
        "core_field_accuracy": (
            sum(r["match_status"] == "correct" for r in core_rows), len(core_rows)),
        "correctly_absent_optional_fields": (status_counts["correctly_absent"], len(absent)),
        "all_four_core_fields_correct_documents": (
            sum(all(comparisons[(doc, f)]["match_status"] == "correct" for f in CORE)
                for doc in docs), 10),
    }
    for name, (numerator, denominator) in metrics.items():
        saved = summary[name]
        if (saved["numerator"], saved["denominator"], saved["percentage"]) != (
            numerator, denominator, percentage(numerator, denominator)
        ):
            fail(f"{directory.name}: summary discrepancy for {name}")
    for field in FIELDS:
        matching = [r for r in expected_rows if r["field_name"] == field]
        actual = (sum(r["match_status"] == "correct" for r in matching), len(matching))
        saved = summary["per_field_expected_present_accuracy"][field]
        if (saved["numerator"], saved["denominator"], saved["percentage"]) != (
            *actual, percentage(*actual)
        ):
            fail(f"{directory.name}: per-field summary discrepancy for {field}")
    for status, count_key in (
        ("correct", "correct_expected_present_fields"),
        ("missing", "missing_expected_fields"),
        ("incorrect", "incorrect_extracted_fields"),
        ("unexpected_extraction", "unexpected_extracted_fields"),
        ("not_evaluable", "unknown_ground_truth_fields_excluded"),
    ):
        if status_counts[status] != summary["counts"][count_key]:
            fail(f"{directory.name}: status count mismatch for {status}")
    return {
        "extraction": extraction, "comparisons": comparisons, "timings": timings,
        "metrics": metrics, "counts": status_counts, "expected": expected_rows,
        "summary": summary,
    }


def build_summary_table(before, after):
    labels = [
        ("document_execution_success_rate", "Document execution"),
        ("non_null_field_availability", "Non-null field availability"),
        ("expected_present_field_availability", "Expected-present field availability"),
        ("expected_present_field_accuracy", "Expected-present field accuracy"),
        ("core_field_accuracy", "Core-field accuracy"),
        ("correctly_absent_optional_fields", "Correctly absent fields"),
        ("all_four_core_fields_correct_documents", "All four core fields correct"),
    ]
    rows = []
    for key, label in labels:
        b, a = before["metrics"][key], after["metrics"][key]
        rows.append({
            "metric": label, "v2_numerator": b[0], "v2_denominator": b[1],
            "v2_percent": percentage(*b), "v3_numerator": a[0],
            "v3_denominator": a[1], "v3_percent": percentage(*a),
        })
    for key, label, den in (
        ("missing", "Missing expected fields", "expected_present_field_accuracy"),
        ("incorrect", "Incorrect extracted fields", "expected_present_field_accuracy"),
        ("unexpected_extraction", "Unexpected extracted fields", "correctly_absent_optional_fields"),
        ("not_evaluable", "Unknown ground-truth fields", None),
    ):
        b, a = before["counts"][key], after["counts"][key]
        bd = before["metrics"][den][1] if den else 80
        ad = after["metrics"][den][1] if den else 80
        rows.append({
            "metric": label, "v2_numerator": b, "v2_denominator": bd,
            "v2_percent": percentage(b, bd), "v3_numerator": a,
            "v3_denominator": ad, "v3_percent": percentage(a, ad),
        })
    return rows


def build_field_table(before, after):
    result = []
    for field in FIELDS:
        row = {"field": field}
        for label, run in (("v2", before), ("v3", after)):
            records = [r for r in run["expected"] if r["field_name"] == field]
            correct = sum(r["match_status"] == "correct" for r in records)
            row.update({
                f"{label}_correct": correct, f"{label}_expected_present": len(records),
                f"{label}_accuracy_percent": percentage(correct, len(records)),
                f"{label}_missing": sum(r["match_status"] == "missing" for r in records),
                f"{label}_incorrect": sum(r["match_status"] == "incorrect" for r in records),
            })
        result.append(row)
    return result


def build_category_table(docs, run):
    result = []
    for category, label in CATEGORIES:
        ids = [doc for doc, value in docs.items() if value["category"] == category]
        records = [r for (doc, _), r in run["comparisons"].items() if doc in ids]
        present = [r for r in records if r["expected_status"] == "present"]
        core = [r for r in present if r["field_name"] in CORE]
        correct = sum(r["match_status"] == "correct" for r in present)
        core_correct = sum(r["match_status"] == "correct" for r in core)
        successful = sum(run["extraction"][doc]["execution_success"] == "True" for doc in ids)
        result.append({
            "category": category, "category_label": label, "documents": len(ids),
            "execution_successes": successful, "execution_denominator": len(ids),
            "execution_percent": percentage(successful, len(ids)),
            "field_correct": correct, "field_denominator": len(present),
            "field_accuracy_percent": percentage(correct, len(present)),
            "core_correct": core_correct, "core_denominator": len(core),
            "core_accuracy_percent": percentage(core_correct, len(core)),
        })
    return result


def build_errors(docs, run):
    results = []
    for (document_id, field), comparison in run["comparisons"].items():
        if comparison["match_status"] != "incorrect":
            continue
        extraction = run["extraction"][document_id]
        raw_lines = extraction["raw_extracted_text"].splitlines()
        if field == "vendorName":
            index = next(i for i, line in enumerate(raw_lines) if "vendor name:" in line.lower())
            nearby = [line.strip() for line in raw_lines[index:] if line.strip()][:3]
            excerpt = " | ".join(nearby)
            classification = "Field parsing: vendor continuation includes unrelated lines"
            evidence = (
                "Correct vendor appears in raw text; parser continuation appends subsequent "
                "nonempty document/customer lines. Layout/order is observed, not proven causal."
            )
            impact = (
                "May change vendorSimilarity when an incorrect extracted value is used; "
                "reviewed vendor takes precedence in the production adapter."
            )
        elif field in ("invoiceDate", "dueDate"):
            label = "invoice date" if field == "invoiceDate" else "due date"
            matching = [line.strip() for line in raw_lines if label in line.lower()]
            if len(matching) != 1 or comparison["expected_value"] not in matching[0]:
                fail(f"{document_id}: expected date not found on a unique raw label line")
            excerpt = matching[0]
            result = date_parser.parse(
                comparison["expected_value"], fuzzy=True, dayfirst=True
            ).date().isoformat()
            if result != comparison["actual_value"]:
                fail(f"{document_id}: saved date does not match observed parser behavior")
            classification = "Date normalization: year-first day/month reversal"
            evidence = (
                "Raw labelled ISO date matches ground truth; dateutil dayfirst=True "
                "on that value reproduces the saved reversed day/month result."
            )
            impact = (
                "May change dateDifferenceDays when an uncorrected invoice date is used."
                if field == "invoiceDate" else
                "Due date is not a direct input to the approved 13-feature production "
                "model; incorrect dates could affect downstream scheduling or review."
            )
        else:
            fail(f"unclassified incorrect field {document_id}/{field}")
        if comparison["expected_value"] not in excerpt:
            fail(f"{document_id}/{field}: raw excerpt lacks expected value")
        results.append({
            "document_id": document_id,
            "source_document_id": docs[document_id]["source_document_id"],
            "document_category": docs[document_id]["category"],
            "field_name": field,
            "expected_value": comparison["expected_value"],
            "actual_value": comparison["actual_value"],
            "heuristic_confidence": extraction[COLUMNS[field] + "_confidence"],
            "relevant_raw_text": excerpt,
            "error_classification": classification,
            "evidence_and_uncertainty": evidence,
            "potential_duplicate_payment_impact": impact,
        })
    if len(results) != 12:
        fail(f"expected 12 incorrect field records, found {len(results)}")
    return results


def build_performance(docs, run):
    records = []
    for document_id, doc in docs.items():
        row = run["timings"][document_id]
        result = run["extraction"][document_id]
        modes = json.loads(result["page_extraction_modes"])
        records.append({
            "record_type": "document", "label": document_id,
            "category": doc["category"], "document_count": 1,
            "page_modes": ";".join(x["mode"] for x in modes),
            "reading_ms": float(row["reading_duration_ms"]),
            "parsing_ms": float(row["parsing_duration_ms"]),
            "total_ms": float(row["total_offline_processing_duration_ms"]),
            "mean_total_ms": "", "median_total_ms": "",
            "min_total_ms": "", "max_total_ms": "",
        })
    groups = [("category", label, [r for r in records if r["category"] == key])
              for key, label in CATEGORIES]
    groups.extend([
        ("processing_path", "Embedded-text only", [
            r for r in records if all(m == "embedded_text" for m in r["page_modes"].split(";"))
        ]),
        ("processing_path", "OCR-dependent (includes mixed)", [
            r for r in records if "ocr" in r["page_modes"].split(";")
        ]),
        ("overall", "All documents", list(records)),
    ])
    for record_type, label, group in groups:
        totals = [r["total_ms"] for r in group]
        records.append({
            "record_type": record_type, "label": label, "category": "",
            "document_count": len(group), "page_modes": "",
            "reading_ms": "", "parsing_ms": "", "total_ms": "",
            "mean_total_ms": statistics.mean(totals),
            "median_total_ms": statistics.median(totals),
            "min_total_ms": min(totals), "max_total_ms": max(totals),
        })
    return records


def markdown_table(headers, rows):
    def cell(value):
        return str(value).replace("|", r"\|").replace("\n", " ")
    return "\n".join(
        ["| " + " | ".join(headers) + " |",
         "| " + " | ".join("---" for _ in headers) + " |"]
        + ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    )


def build_figures(field_rows, category_rows, performance):
    fig, ax = plt.subplots(figsize=(10.5, 5.2), layout="constrained")
    labels = [r["field"] for r in field_rows]
    bars = ax.barh(labels, [r["v3_accuracy_percent"] for r in field_rows], color="#326890")
    ax.invert_yaxis()
    ax.set_xlim(0, 115)
    ax.set_xlabel("Correct expected-present values (%)")
    ax.set_title("OCR field accuracy: corrected benchmark (10 documents)")
    for bar, row in zip(bars, field_rows):
        ax.text(bar.get_width() + 1, bar.get_y() + bar.get_height() / 2,
                f"{row['v3_correct']}/{row['v3_expected_present']}", va="center", fontsize=9)
    fig.text(0.01, 0.005, "Synthetic inputs; 3 shared source invoices. No confidence intervals.", fontsize=8)
    fig.savefig(OUTPUT / "figure1_ocr_field_accuracy.png", dpi=300)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(11.5, 6), layout="constrained")
    y = list(range(len(category_rows)))
    ax.barh([i - .18 for i in y], [r["field_accuracy_percent"] for r in category_rows],
            height=.34, label="All expected-present fields", color="#326890")
    ax.barh([i + .18 for i in y], [r["core_accuracy_percent"] for r in category_rows],
            height=.34, label="Core fields", color="#d47a31")
    for i, row in enumerate(category_rows):
        ax.text(row["field_accuracy_percent"] + 1, i - .18,
                f"{row['field_correct']}/{row['field_denominator']}", va="center", fontsize=8)
        ax.text(row["core_accuracy_percent"] + 1, i + .18,
                f"{row['core_correct']}/{row['core_denominator']}", va="center", fontsize=8)
    ax.set_yticks(y, [f"{r['category_label']} (n={r['documents']})" for r in category_rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 120)
    ax.set_xlabel("Accuracy (%)")
    ax.set_title("Corrected accuracy by document category")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=8)
    fig.text(0.01, 0.005, "Categories reuse 3 source invoices; n=1 or n=2; not independent samples.", fontsize=8)
    fig.savefig(OUTPUT / "figure2_ocr_accuracy_by_document_category.png", dpi=300)
    plt.close(fig)

    docs = [r for r in performance if r["record_type"] == "document"]
    fig, ax = plt.subplots(figsize=(11, 6), layout="constrained")
    bars = ax.barh([f"{r['label']} — {r['category']}" for r in docs],
                   [r["total_ms"] for r in docs], color="#326890")
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlim(5, 100000)
    ax.set_xlabel("Total offline processing duration (ms, log scale)")
    ax.set_title("Single-run processing duration per document (n=10)")
    for bar, row in zip(bars, docs):
        ax.text(bar.get_width() * 1.10, bar.get_y() + bar.get_height() / 2,
                f"{row['total_ms']:.0f} ms", va="center", fontsize=8)
    fig.text(0.01, 0.005, "Includes wrapper overhead; not API latency. Mixed/scan inputs reuse sources.", fontsize=8)
    fig.savefig(OUTPUT / "figure3_ocr_processing_duration.png", dpi=300)
    plt.close(fig)


def generate_findings(manifest, docs, before, after, summary_rows,
                      field_rows, category_rows, errors, performance):
    summary_table = markdown_table(
        ["Metric", "v2 baseline", "v3 corrected"],
        [(r["metric"], ratio(r["v2_numerator"], r["v2_denominator"]),
          ratio(r["v3_numerator"], r["v3_denominator"])) for r in summary_rows],
    )
    field_table = markdown_table(
        ["Field", "v2 accuracy", "v3 accuracy"],
        [(r["field"], ratio(r["v2_correct"], r["v2_expected_present"]),
          ratio(r["v3_correct"], r["v3_expected_present"])) for r in field_rows],
    )
    category_table = markdown_table(
        ["Category", "Execution", "All fields", "Core fields"],
        [(r["category_label"], ratio(r["execution_successes"], r["execution_denominator"]),
          ratio(r["field_correct"], r["field_denominator"]),
          ratio(r["core_correct"], r["core_denominator"])) for r in category_rows],
    )
    error_table = markdown_table(
        ["ID / source / category", "Field", "Expected", "Actual", "Confidence",
         "Relevant raw text", "Classification and impact"],
        [(f"{r['document_id']} / {r['source_document_id']} / {r['document_category']}",
          r["field_name"], r["expected_value"], r["actual_value"],
          r["heuristic_confidence"], r["relevant_raw_text"],
          r["error_classification"] + "; " + r["potential_duplicate_payment_impact"])
         for r in errors],
    )
    timings = [r for r in performance if r["record_type"] == "document"]
    timing_table = markdown_table(
        ["ID", "Category", "Page modes", "Reader ms", "Parser ms", "Total ms"],
        [(r["label"], r["category"], r["page_modes"], f"{r['reading_ms']:.2f}",
          f"{r['parsing_ms']:.2f}", f"{r['total_ms']:.2f}") for r in timings],
    )
    groups = [r for r in performance if r["record_type"] != "document"]
    group_table = markdown_table(
        ["Group", "n", "Mean ms", "Median ms", "Min ms", "Max ms"],
        [(r["label"], r["document_count"], f"{r['mean_total_ms']:.2f}",
          f"{r['median_total_ms']:.2f}", f"{r['min_total_ms']:.2f}",
          f"{r['max_total_ms']:.2f}") for r in groups],
    )
    slowest = max(timings, key=lambda x: x["total_ms"])
    reading = sum(r["reading_ms"] for r in timings)
    parsing = sum(r["parsing_ms"] for r in timings)
    gt_sha = manifest["source_ground_truth"]["sha256"]
    findings = f"""# OCR-V03 Research Findings

## Evidence reconciliation and method

The saved v2 (environment-failure baseline) and v3 (corrected configuration) extraction, field-comparison and timing CSVs were independently reconciled against both manifests and independent ground truth. All 10 source PDF hashes and page counts match; all 10 benchmark sample hashes match both manifests. All 10 document IDs, source lineage and expected values agree; 80 unique field comparisons per run were independently reclassified using ISO dates, Decimal amounts, whitespace/case-normalized vendors, currency codes and invoice numbers preserving punctuation/zeros. Saved summary numerators, denominators and percentages agree with recalculated CSV values. The v2 evidence hashes match the v3 baseline record. Source ground-truth SHA-256: `{gt_sha}`.

The ten benchmark documents reuse **3 distinct source invoices**, not ten independent layouts. Transformation-derived samples are correlated. No OCR extraction was rerun for this research analysis.

## Recalculated benchmark summary

{summary_table}

The baseline had a misconfigured executable; the corrected run removed that environment failure. This is not an OCR algorithm improvement. A non-null extraction and successful execution are not evidence of correctness.

## Per-field accuracy

{field_table}

## Accuracy by document category

{category_table}

Category sample sizes are one or two documents; these correlated synthetic samples do not establish population accuracy.

## Complete error analysis

{error_table}

All 12 expected values are present in their corresponding raw text. Six vendor errors involve the parser's continuation logic joining non-vendor lines; this is supported by the raw sequence and `app/utils/invoice_parser.py` `extract_vendor_name`. The visible ordering can be associated with embedded-text or OCR layout, but evidence does not establish a separate layout root cause. Six date errors contain intact ISO strings. The parser `parse_date_value` uses `dateutil` with `dayfirst=True`; an isolated dateutil check reproduces the saved reversals for both `2026-12-11` and `2026-11-12`. The benchmark's own ISO normalization preserves the dates; the mismatch is upstream in parser date conversion. Because the intended values are present in raw text, none of these 12 errors is evidenced as a character-recognition error. Confidence 0.95 is a heuristic, not a calibrated probability.

## Processing performance

{timing_table}

{group_table}

Slowest: **{slowest['label']}**, {slowest['category']}, {slowest['total_ms']:.2f} ms. Across all ten documents the measured reader stage totals {reading:.2f} ms versus parser {parsing:.2f} ms. Reader time is the dominant measured stage, but it combines loading, embedded-text extraction, rendering, preprocessing and OCR as applicable: individual OCR/substage durations cannot be derived from these CSVs. Totals include wrapper overhead. The mixed sample contains both embedded and OCR pages, while the pure digital group uses embedded text only. These are single-run offline measurements, not production API response times. Failed v2 OCR and corrected v3 timings are not an algorithm-performance comparison.

## Duplicate-payment research implications

In the production feature adapter, reviewed vendor names take priority when available; otherwise extracted vendor names can contribute to `vendorSimilarity`. Invoice dates use reviewed values where available with an extracted-value fallback and directly contribute to `dateDifferenceDays`. Thus the observed vendor and invoice-date errors could change features and downstream risk assessments; no change in an actual prediction or ML accuracy was measured here. Due date is carried into invoice records but is not a direct input to the approved 13-feature production vector or its invoice pair formula; indirect scheduling/review effects are possible but not measured. See `app/services/production_pair_feature_adapter.py`, `app/services/pair_feature_engineering_service.py`, and `docs/payment_prediction_feature_mapping.md`. The documented pilot contract additionally includes vendor-frequency features, but they are not part of the production 13-feature vector. Human review before downstream analysis can identify and correct errors; it is not shown to eliminate them.

## Research limitations

- Ten synthetic documents represent only three distinct source invoices and share layouts and fields.
- Scans are rasterized simulations, not physical scans; noise is synthetic.
- The recorded configuration used English-only OCR.
- All 80 selected expected fields are present; known-absent optional fields are 0/0 and cannot be evaluated.
- Heuristic confidence is not calibrated; repeated single-run timing is not a performance distribution.
- There is no direct measurement of how these errors change downstream ML accuracy, and no real-world generalization is justified.

## Recommendation

For dissertation acceptance, explicitly retain the 12 error cases and limitations; no evidence correction is required for internal consistency. If the system is to be used beyond the controlled benchmark, date interpretation and vendor continuation warrant correction and separate validation before relying on unreviewed output. This recommendation is not an implementation or proof of production readiness.
"""
    completion = f"""# OCR-V03 Completion Report

## Verdict: PASS WITH DOCUMENTED LIMITATIONS

Evidence reconciliation and independent CSV recalculation completed. Source PDFs verified 10/10; benchmark document hashes verified 10/10; v2 baseline evidence hashes unchanged; comparison rows verified 80/80 per run. Ground-truth lineage and metric denominators agree. No benchmark was rerun.

Corrected execution: {ratio(*after['metrics']['document_execution_success_rate'])}; expected-present accuracy: {ratio(*after['metrics']['expected_present_field_accuracy'])}; core accuracy: {ratio(*after['metrics']['core_field_accuracy'])}; all four core fields: {ratio(*after['metrics']['all_four_core_fields_correct_documents'])}. All twelve errors are itemized in `table4_extraction_error_analysis.csv` and `ocr_research_findings.md`.

The observed parser date and vendor issues remain limitations. Correct the implementation only in a separately authorized task before relying on unreviewed output; no change to evidence is essential for acceptance of this analysis.

## Generated inventory

- `table1_ocr_benchmark_summary.csv`
- `table2_field_accuracy.csv`
- `table3_document_category_accuracy.csv`
- `table4_extraction_error_analysis.csv`
- `table5_processing_performance.csv`
- `figure1_ocr_field_accuracy.png`
- `figure2_ocr_accuracy_by_document_category.png`
- `figure3_ocr_processing_duration.png`
- `ocr_research_findings.md`
- `OCR-V03_COMPLETION_REPORT.md`
- `ocr_v03_analysis.py` (reproducible offline analysis)

Only the separate `ocr_research_analysis` directory was created. No v2/v3 evidence, ground truth, samples, application code, configuration, model, database, API, or Angular files were modified; no benchmark was executed.
"""
    return findings, completion


def main():
    existing = [name for name in OUTPUT_NAMES if (OUTPUT / name).exists()]
    if existing:
        fail(f"refusing to overwrite existing research outputs: {existing}")
    manifest, docs, protected = verify_inputs()
    before = reconcile_run(V2, docs)
    after = reconcile_run(V3, docs)
    for key in before["comparisons"]:
        old, new = before["comparisons"][key], after["comparisons"][key]
        if (old["expected_value"], old["expected_status"]) != (
            new["expected_value"], new["expected_status"]
        ):
            fail(f"{key}: expected value/status differs between runs")
    summary_rows = build_summary_table(before, after)
    field_rows = build_field_table(before, after)
    category_rows = build_category_table(docs, after)
    errors = build_errors(docs, after)
    performance = build_performance(docs, after)
    findings, completion = generate_findings(
        manifest, docs, before, after, summary_rows, field_rows,
        category_rows, errors, performance,
    )
    for name, rows in (
        ("table1_ocr_benchmark_summary.csv", summary_rows),
        ("table2_field_accuracy.csv", field_rows),
        ("table3_document_category_accuracy.csv", category_rows),
        ("table4_extraction_error_analysis.csv", errors),
        ("table5_processing_performance.csv", performance),
    ):
        write_csv(name, rows)
    (OUTPUT / "ocr_research_findings.md").write_text(findings, encoding="utf-8")
    (OUTPUT / "OCR-V03_COMPLETION_REPORT.md").write_text(completion, encoding="utf-8")
    build_figures(field_rows, category_rows, performance)
    for path, digest in protected.items():
        if file_hash(Path(path)) != digest:
            fail(f"protected input changed during analysis: {path}")
    print("Reconciliation passed: 10 source PDFs, 10 benchmark hashes, 80 comparisons/run.")
    print(f"v3: {ratio(*after['metrics']['expected_present_field_accuracy'])} expected-present, "
          f"{ratio(*after['metrics']['core_field_accuracy'])} core; {len(errors)} errors.")
    print(f"Research outputs saved in {OUTPUT}")


if __name__ == "__main__":
    main()
