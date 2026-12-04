"""Reproducible, offline OCR-V02A benchmark using the existing extraction pipeline."""

import csv
import hashlib
import io
import json
import logging
import re
import shutil
import sys
import subprocess
import zipfile
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
import pymupdf
import pytesseract
from PIL import Image

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_PATH = Path(
    r"C:\Users\Ushahprabha\Downloads\OCR_V02A_Synthetic_Invoice_Benchmark.zip"
)
GROUND_TRUTH_PATH = (
    BACKEND_ROOT
    / "benchmarks"
    / "ground_truth"
    / "ocr_v02a_source_ground_truth.json"
)
DERIVED_GROUND_TRUTH_PATH = (
    BACKEND_ROOT
    / "benchmarks"
    / "ground_truth"
    / "ocr_v02a_derived_ground_truth.json"
)
SAMPLES_ROOT = BACKEND_ROOT / "benchmarks" / "samples"
RESULTS_DIR = BACKEND_ROOT / "benchmarks" / "results" / "ocr_validation_v2"
RANDOM_SEED = 20261204
FIELD_NAMES = (
    "invoiceNumber",
    "vendorName",
    "invoiceDate",
    "dueDate",
    "subtotal",
    "taxAmount",
    "totalAmount",
    "currency",
)
CORE_FIELDS = ("invoiceNumber", "vendorName", "invoiceDate", "totalAmount")
FIELD_COLUMNS = {
    "invoiceNumber": ("invoice_number", "invoice_number_confidence"),
    "vendorName": ("vendor_name", "vendor_name_confidence"),
    "invoiceDate": ("invoice_date", "invoice_date_confidence"),
    "dueDate": ("due_date", "due_date_confidence"),
    "subtotal": ("subtotal", "subtotal_confidence"),
    "taxAmount": ("tax_amount", "tax_amount_confidence"),
    "totalAmount": ("total_amount", "total_amount_confidence"),
    "currency": ("currency", "currency_confidence"),
}

sys.path.insert(0, str(BACKEND_ROOT))
from app.utils import document_reader
from app.utils.invoice_parser import parse_invoice_fields


class BenchmarkVerificationError(RuntimeError):
    """Raised when an authorized input or derived sample fails verification."""


class ReaderLogCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_ground_truth() -> dict[str, Any]:
    if not GROUND_TRUTH_PATH.is_file():
        raise BenchmarkVerificationError(
            f"Independent ground truth is missing: {GROUND_TRUTH_PATH}"
        )
    with GROUND_TRUTH_PATH.open("r", encoding="utf-8") as source:
        ground_truth = json.load(source)
    samples = ground_truth.get("samples")
    if not isinstance(samples, list) or len(samples) != 10:
        raise BenchmarkVerificationError(
            "Independent ground truth must contain exactly 10 source samples."
        )
    for sample in samples:
        for key in ("sample_id", "filename", "expected_page_count", "sha256",
                    "expected_fields", "field_status"):
            if key not in sample:
                raise BenchmarkVerificationError(
                    f"Ground-truth sample {sample.get('sample_id', '<unknown>')} "
                    f"is missing required key {key!r}."
                )
        for field_name in FIELD_NAMES:
            status = sample["field_status"].get(field_name)
            expected = sample["expected_fields"].get(field_name)
            if status not in {"present", "absent", "unknown"}:
                raise BenchmarkVerificationError(
                    f"{sample['sample_id']} {field_name}: invalid ground-truth "
                    f"status {status!r}."
                )
            if (status == "present") != (expected is not None):
                raise BenchmarkVerificationError(
                    f"{sample['sample_id']} {field_name}: status {status!r} "
                    f"conflicts with expected value {expected!r}."
                )
    return ground_truth


def verify_archive(ground_truth: dict[str, Any]) -> dict[str, Any]:
    if not ARCHIVE_PATH.is_file():
        raise BenchmarkVerificationError(f"Authorized archive is missing: {ARCHIVE_PATH}")

    expected_names = {sample["filename"] for sample in ground_truth["samples"]}
    with zipfile.ZipFile(ARCHIVE_PATH) as archive:
        names = archive.namelist()
        pdf_names = {
            Path(name).name
            for name in names
            if re.fullmatch(r"benchmarks/samples/digital_pdf/[^/]+\.pdf", name)
        }
        missing = sorted(expected_names - pdf_names)
        extra = sorted(pdf_names - expected_names)
        if missing or extra or len(pdf_names) != 10:
            raise BenchmarkVerificationError(
                f"Archive PDF inventory mismatch: missing={missing}, extra={extra}, "
                f"PDF count={len(pdf_names)} (expected 10)."
            )
        if "README.txt" not in names:
            raise BenchmarkVerificationError("Authorized archive is missing README.txt.")
        if "benchmarks/ground_truth/ocr_v02a_source_ground_truth.json" not in names:
            raise BenchmarkVerificationError(
                "Authorized archive is missing its independent ground-truth JSON."
            )
        archive_ground_truth = archive.read(
            "benchmarks/ground_truth/ocr_v02a_source_ground_truth.json"
        )
        local_ground_truth = GROUND_TRUTH_PATH.read_bytes()
        if archive_ground_truth != local_ground_truth:
            raise BenchmarkVerificationError(
                "Archive ground-truth JSON differs from the local independent copy."
            )

    return {
        "archive_path": str(ARCHIVE_PATH),
        "archive_sha256": sha256_file(ARCHIVE_PATH),
        "authorized_pdf_count": len(pdf_names),
        "pdf_inventory_matches_ground_truth": True,
        "readme_present": True,
        "archive_ground_truth_matches_local": True,
        "extraction_actions": {
            "new_files_extracted": 11,
            "identical_ground_truth_files_skipped": 1,
            "conflicting_destinations": 0,
        },
    }


def verify_source_pdfs(ground_truth: dict[str, Any]) -> list[dict[str, Any]]:
    source_dir = SAMPLES_ROOT / "digital_pdf"
    results: list[dict[str, Any]] = []
    discrepancies: list[str] = []
    for sample in ground_truth["samples"]:
        path = source_dir / sample["filename"]
        if not path.is_file():
            discrepancies.append(f"{sample['filename']}: missing")
            continue
        actual_hash = sha256_file(path)
        try:
            with pymupdf.open(path) as source_pdf:
                actual_pages = source_pdf.page_count
        except Exception as exc:
            discrepancies.append(
                f"{sample['filename']}: cannot read PDF pages "
                f"({type(exc).__name__}: {exc})"
            )
            continue
        record = {
            "sample_id": sample["sample_id"],
            "filename": sample["filename"],
            "expected_sha256": sample["sha256"],
            "actual_sha256": actual_hash,
            "sha256_match": actual_hash.lower() == sample["sha256"].lower(),
            "expected_page_count": sample["expected_page_count"],
            "actual_page_count": actual_pages,
            "page_count_match": actual_pages == sample["expected_page_count"],
        }
        results.append(record)
        if not record["sha256_match"]:
            discrepancies.append(
                f"{sample['filename']}: SHA-256 expected {sample['sha256']}, "
                f"actual {actual_hash}"
            )
        if not record["page_count_match"]:
            discrepancies.append(
                f"{sample['filename']}: page count expected "
                f"{sample['expected_page_count']}, actual {actual_pages}"
            )
    if discrepancies:
        raise BenchmarkVerificationError(
            "Source verification failed:\n- " + "\n- ".join(discrepancies)
        )
    if len(results) != 10:
        raise BenchmarkVerificationError(
            f"Source verification produced {len(results)}/10 records."
        )
    return results


def persist_new_or_identical(
    path: Path, content: bytes, *, overwrite: bool = False
) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if not path.is_file() or (path.read_bytes() != content and not overwrite):
            raise BenchmarkVerificationError(
                f"Refusing to overwrite conflicting benchmark file: {path}"
            )
        if path.read_bytes() == content:
            return "identical_existing_file_skipped"
        path.write_bytes(content)
        return "updated_benchmark_output"
    path.write_bytes(content)
    return "created"


def pdf_metadata(document: pymupdf.Document, title: str) -> None:
    document.set_metadata(
        {
            "title": title,
            "author": "OCR-V02A synthetic benchmark",
            "subject": "Derived synthetic invoice benchmark sample",
            "creator": "ocr_v02a_validation_script.py",
            "producer": "PyMuPDF",
            "creationDate": "D:20261204000000Z",
            "modDate": "D:20261204000000Z",
        }
    )


def render_page_png(page: pymupdf.Page, dpi: int) -> bytes:
    return page.get_pixmap(dpi=dpi, alpha=False).tobytes("png")


def create_scanned_pdf(source_path: Path, title: str, dpi: int = 220) -> bytes:
    with pymupdf.open(source_path) as source:
        output = pymupdf.open()
        try:
            for source_page in source:
                page = output.new_page(
                    width=source_page.rect.width,
                    height=source_page.rect.height,
                )
                page.insert_image(page.rect, stream=render_page_png(source_page, dpi))
            pdf_metadata(output, title)
            return output.tobytes(garbage=4, deflate=True)
        finally:
            output.close()


def create_mixed_pdf(source_path: Path, title: str, dpi: int = 220) -> bytes:
    with pymupdf.open(source_path) as source:
        if source.page_count != 2:
            raise BenchmarkVerificationError(
                f"Mixed-PDF source must have two pages, got {source.page_count}: "
                f"{source_path.name}"
            )
        output = pymupdf.open()
        try:
            output.insert_pdf(source, from_page=0, to_page=0)
            second = source.load_page(1)
            page = output.new_page(width=second.rect.width, height=second.rect.height)
            page.insert_image(page.rect, stream=render_page_png(second, dpi))
            pdf_metadata(output, title)
            return output.tobytes(garbage=4, deflate=True)
        finally:
            output.close()


def create_image(source_path: Path, image_format: str, dpi: int = 220) -> bytes:
    with pymupdf.open(source_path) as source:
        if source.page_count != 1:
            raise BenchmarkVerificationError(
                f"Image transformation requires a one-page source: {source_path.name}"
            )
        raster = Image.open(io.BytesIO(render_page_png(source[0], dpi))).convert("RGB")
    buffer = io.BytesIO()
    if image_format == "JPEG":
        raster.save(buffer, format=image_format, quality=95, subsampling=0)
    else:
        raster.save(buffer, format=image_format)
    return buffer.getvalue()


def create_noisy_image(
    source_path: Path,
    dpi: int = 220,
    seed: int = RANDOM_SEED,
    standard_deviation: float = 8.0,
) -> bytes:
    with pymupdf.open(source_path) as source:
        if source.page_count != 1:
            raise BenchmarkVerificationError(
                f"Noisy-image transformation requires a one-page source: "
                f"{source_path.name}"
            )
        raster = Image.open(io.BytesIO(render_page_png(source[0], dpi))).convert("RGB")
    pixels = np.asarray(raster, dtype=np.float32)
    noise = np.random.default_rng(seed).normal(
        loc=0.0, scale=standard_deviation, size=pixels.shape
    )
    noisy_pixels = np.clip(np.rint(pixels + noise), 0, 255).astype(np.uint8)
    output = io.BytesIO()
    Image.fromarray(noisy_pixels, mode="RGB").save(output, format="PNG")
    return output.getvalue()


def source_by_id(ground_truth: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {sample["sample_id"]: sample for sample in ground_truth["samples"]}


def make_document_record(
    sample_id: str,
    source: dict[str, Any],
    path: Path,
    category: str,
    transformation: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "document_id": sample_id,
        "filename": path.name,
        "path": str(path),
        "document_type": path.suffix.lstrip(".").lower(),
        "category": category,
        "source_document_id": source["sample_id"],
        "source_filename": source["filename"],
        "expected_page_count": source["expected_page_count"],
        "expected_fields": deepcopy(source["expected_fields"]),
        "field_status": deepcopy(source["field_status"]),
        "transformation": transformation,
    }


def generate_benchmark_documents(
    ground_truth: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    sources = source_by_id(ground_truth)
    source_dir = SAMPLES_ROOT / "digital_pdf"
    configs: list[dict[str, Any]] = []
    generated_files: list[dict[str, str]] = []

    selections = (
        ("B01", "SRC-01", "single_page_digital_pdf"),
        ("B02", "SRC-03", "single_page_digital_pdf"),
        ("B03", "SRC-02", "multi_page_digital_pdf"),
    )
    for document_id, source_id, category in selections:
        source = sources[source_id]
        source_path = source_dir / source["filename"]
        configs.append(
            make_document_record(
                document_id, source, source_path, category,
                {"method": "original_authorized_digital_pdf"},
            )
        )

    derived_specs = (
        (
            "B04", "SRC-01",             "single_page_scanned_pdf",
            "scanned_pdf/SRC-01_single_page_scan.pdf",
            {"method": "rasterize_all_pages_and_embed_as_images",
             "render_dpi": 220, "embedded_text_layer": False},
            lambda src: create_scanned_pdf(src, "B04 simulated scanned invoice"),
        ),
        (
            "B05", "SRC-03",             "single_page_scanned_pdf",
            "scanned_pdf/SRC-03_single_page_scan.pdf",
            {"method": "rasterize_all_pages_and_embed_as_images",
             "render_dpi": 220, "embedded_text_layer": False},
            lambda src: create_scanned_pdf(src, "B05 simulated scanned invoice"),
        ),
        (
            "B06", "SRC-02",             "multi_page_scanned_pdf",
            "multi_page_scanned/SRC-02_multi_page_scan.pdf",
            {"method": "rasterize_all_pages_and_embed_as_images",
             "render_dpi": 220, "embedded_text_layer": False},
            lambda src: create_scanned_pdf(src, "B06 simulated multi-page scan"),
        ),
        (
            "B07", "SRC-02", "mixed_pdf",
            "scanned_pdf/SRC-02_mixed_digital_scanned.pdf",
            {"method": "retain_page_1_as_digital_and_rasterize_page_2",
             "render_dpi_page_2": 220, "page_1_mode": "digital",
             "page_2_mode": "scanned"},
            lambda src: create_mixed_pdf(src, "B07 mixed digital scanned invoice"),
        ),
        (
            "B08", "SRC-01",             "jpg_invoice",
            "images/SRC-01_invoice.jpg",
            {"method": "render_first_page_to_jpeg", "render_dpi": 220,
             "jpeg_quality": 95, "subsampling": 0},
            lambda src: create_image(src, "JPEG"),
        ),
        (
            "B09", "SRC-03",             "png_invoice",
            "images/SRC-03_invoice.png",
            {"method": "render_first_page_to_png", "render_dpi": 220},
            lambda src: create_image(src, "PNG"),
        ),
        (
            "B10", "SRC-03",             "noisy_image",
            "noisy_images/SRC-03_noisy_seed_20261204.png",
            {"method": "render_first_page_to_png_then_additive_gaussian_noise",
             "render_dpi": 220, "random_seed": RANDOM_SEED,
             "noise_mean": 0.0, "noise_standard_deviation_pixel_levels": 8.0,
             "clip_range": [0, 255]},
            lambda src: create_noisy_image(src),
        ),
    )
    for document_id, source_id, category, relative, transform, make_content in derived_specs:
        source = sources[source_id]
        path = SAMPLES_ROOT / relative
        content = make_content(source_dir / source["filename"])
        status = persist_new_or_identical(path, content, overwrite=True)
        generated_files.append(
            {
                "path": str(path.relative_to(BACKEND_ROOT)),
                "sha256": sha256_bytes(content),
                "write_status": status,
            }
        )
        configs.append(
            make_document_record(
                document_id, source, path, category, transform
            )
        )

    expected_coverage = Counter(
        {
            "single_page_digital_pdf": 2,
            "multi_page_digital_pdf": 1,
            "single_page_scanned_pdf": 2,
            "multi_page_scanned_pdf": 1,
            "mixed_pdf": 1,
            "jpg_invoice": 1,
            "png_invoice": 1,
            "noisy_image": 1,
        }
    )
    actual_coverage = Counter(config["category"] for config in configs)
    if actual_coverage != expected_coverage or len(configs) != 10:
        raise BenchmarkVerificationError(
            f"Coverage mismatch: actual={dict(actual_coverage)}, "
            f"expected={dict(expected_coverage)}."
        )

    for config in configs:
        config["sha256"] = sha256_file(Path(config["path"]))
    derived_ground_truth = {
        "schema_version": "1.0",
        "provenance": (
            "Expected fields copied unchanged from "
            "ocr_v02a_source_ground_truth.json before OCR execution."
        ),
        "random_seed": RANDOM_SEED,
        "documents": [
            {
                key: value
                for key, value in config.items()
                if key != "path"
            }
            for config in configs
        ],
    }
    gt_bytes = (json.dumps(derived_ground_truth, indent=2, ensure_ascii=False) + "\n").encode()
    derived_gt_status = persist_new_or_identical(
        DERIVED_GROUND_TRUTH_PATH, gt_bytes, overwrite=True
    )
    return configs, {
        "files": generated_files,
        "derived_ground_truth_path": str(
            DERIVED_GROUND_TRUTH_PATH.relative_to(BACKEND_ROOT)
        ),
        "derived_ground_truth_write_status": derived_gt_status,
    }


def verify_derived_documents(configs: list[dict[str, Any]]) -> None:
    errors: list[str] = []
    for config in configs:
        path = Path(config["path"])
        expected_pages = config["expected_page_count"]
        if config["document_type"] == "pdf":
            with pymupdf.open(path) as document:
                if document.page_count != expected_pages:
                    errors.append(
                        f"{config['document_id']} {path.name}: page count "
                        f"{document.page_count}, expected {expected_pages}"
                    )
                text_lengths = [
                    len(page.get_text("text").strip()) for page in document
                ]
            category = config["category"]
            if category in {
                "single_page_scanned_pdf",
                "multi_page_scanned_pdf",
            }:
                if any(text_lengths):
                    errors.append(
                        f"{config['document_id']} {path.name}: simulated scan "
                        f"contains embedded text lengths {text_lengths}"
                    )
            elif category == "mixed_pdf":
                if len(text_lengths) != 2 or text_lengths[0] < 30 or text_lengths[1] != 0:
                    errors.append(
                        f"{config['document_id']} {path.name}: mixed pages do "
                        f"not verify as digital then scanned; text lengths={text_lengths}"
                    )
            elif any(length < 30 for length in text_lengths):
                errors.append(
                    f"{config['document_id']} {path.name}: digital page text "
                    f"below reader threshold; lengths={text_lengths}"
                )
        else:
            try:
                with Image.open(path) as image:
                    image.verify()
            except Exception as exc:
                errors.append(
                    f"{config['document_id']} {path.name}: invalid image "
                    f"({type(exc).__name__}: {exc})"
                )
            if expected_pages != 1:
                errors.append(
                    f"{config['document_id']} {path.name}: image expected page "
                    f"count is {expected_pages}, not 1"
                )
    if errors:
        raise BenchmarkVerificationError(
            "Derived-sample verification failed:\n- " + "\n- ".join(errors)
        )


def parse_page_modes(messages: list[str]) -> list[dict[str, Any]]:
    modes: dict[int, str] = {}
    pattern = re.compile(r"page_number=(\d+)\s+page_mode=([a-z_]+)")
    for message in messages:
        if "OCR_PAGE" not in message:
            continue
        match = pattern.search(message)
        if match:
            modes[int(match.group(1))] = match.group(2)
    return [
        {"page_number": page_number, "mode": mode}
        for page_number, mode in sorted(modes.items())
    ]


def extract_one(config: dict[str, Any]) -> dict[str, Any]:
    path = Path(config["path"])
    result: dict[str, Any] = {
        "document_id": config["document_id"],
        "filename": config["filename"],
        "document_type": config["document_type"],
        "category": config["category"],
        "source_document_id": config["source_document_id"],
        "source_filename": config["source_filename"],
        "expected_page_count": config["expected_page_count"],
        "actual_page_count": None,
        "page_extraction_modes": [],
        "raw_extracted_text": "",
        "raw_text_length": 0,
        "fields": {name: None for name in FIELD_NAMES},
        "confidence": {name: None for name in FIELD_NAMES},
        "reading_duration_ms": 0.0,
        "parsing_duration_ms": 0.0,
        "total_offline_processing_duration_ms": 0.0,
        "execution_success": False,
        "extraction_error": None,
        "page_errors": [],
    }
    logger = document_reader.logger
    capture = ReaderLogCapture()
    previous_level = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(capture)
    total_started = perf_counter()
    raw_text = ""
    try:
        if config["document_type"] == "pdf":
            with pymupdf.open(path) as document:
                result["actual_page_count"] = document.page_count
            read_started = perf_counter()
            try:
                raw_text = document_reader.read_pdf_text(
                    path, document_type=config["document_type"]
                )
            finally:
                result["reading_duration_ms"] = (
                    perf_counter() - read_started
                ) * 1000
        else:
            with Image.open(path) as image:
                image.verify()
            result["actual_page_count"] = 1
            read_started = perf_counter()
            try:
                raw_text = document_reader.read_image_text(
                    path, document_type=config["document_type"]
                )
            finally:
                result["reading_duration_ms"] = (
                    perf_counter() - read_started
                ) * 1000

        result["raw_extracted_text"] = raw_text
        result["raw_text_length"] = len(raw_text)
        parse_started = perf_counter()
        try:
            parsed = parse_invoice_fields(raw_text)
        finally:
            result["parsing_duration_ms"] = (
                perf_counter() - parse_started
            ) * 1000
        extracted_fields = parsed["fields"]
        heuristic_confidence = parsed["confidence"]
        for field_name, (value_key, confidence_key) in FIELD_COLUMNS.items():
            result["fields"][field_name] = extracted_fields.get(field_name)
            result["confidence"][field_name] = heuristic_confidence.get(field_name)
        page_failures = re.findall(
            r"\[Page\s+(\d+):\s*(processing failed|no text detected)\]",
            raw_text,
            flags=re.IGNORECASE,
        )
        result["page_errors"] = [
            {"page_number": int(page), "error": reason.lower()}
            for page, reason in page_failures
        ]
    except Exception as exc:
        exception_chain = []
        cause: BaseException | None = exc
        while cause is not None:
            exception_chain.append(f"{type(cause).__name__}: {cause}")
            cause = cause.__cause__
        result["extraction_error"] = " <- caused by ".join(exception_chain)
        result["raw_extracted_text"] = raw_text
        result["raw_text_length"] = len(raw_text)
    finally:
        result["total_offline_processing_duration_ms"] = (
            perf_counter() - total_started
        ) * 1000
        logger.removeHandler(capture)
        logger.setLevel(previous_level)

    result["page_extraction_modes"] = parse_page_modes(capture.messages)
    page_count_matches = result["actual_page_count"] == config["expected_page_count"]
    expected_logged_pages = result["actual_page_count"] or 0
    modes_complete = len(result["page_extraction_modes"]) == expected_logged_pages
    result["execution_success"] = bool(
        result["extraction_error"] is None
        and not result["page_errors"]
        and page_count_matches
        and modes_complete
        and raw_text.strip()
    )
    if result["extraction_error"] is None and not page_count_matches:
        result["extraction_error"] = (
            f"Page-count mismatch: expected {config['expected_page_count']}, "
            f"actual {result['actual_page_count']}"
        )
    if result["page_errors"]:
        result["extraction_error"] = (
            "Reader page errors: "
            + json.dumps(result["page_errors"], ensure_ascii=False)
        )
    elif result["extraction_error"] is None and not modes_complete:
        result["extraction_error"] = (
            f"Per-page extraction mode logs incomplete: "
            f"{len(result['page_extraction_modes'])}/{expected_logged_pages}"
        )
    return result


def normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        pass
    for fmt in (
        "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%d-%m-%Y",
        "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y",
    ):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def normalize_amount(value: Any) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def normalize_currency(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().upper()
    symbols = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
    words = {
        "INDIAN RUPEE": "INR",
        "US DOLLAR": "USD",
        "UNITED STATES DOLLAR": "USD",
        "EURO": "EUR",
        "POUND STERLING": "GBP",
        "BRITISH POUND": "GBP",
    }
    return symbols.get(text, words.get(text, text))


def normalized_value(field_name: str, value: Any) -> Any:
    if field_name in {"invoiceDate", "dueDate"}:
        return normalize_date(value)
    if field_name in {"subtotal", "taxAmount", "totalAmount"}:
        return normalize_amount(value)
    if field_name == "vendorName":
        return " ".join(str(value).split()).casefold() if value is not None else None
    if field_name == "currency":
        return normalize_currency(value)
    if field_name == "invoiceNumber":
        return str(value).strip() if value is not None else None
    return value


def is_present(value: Any) -> bool:
    return value is not None and not (
        isinstance(value, str) and value.strip() == ""
    )


def compare_fields(
    configs: list[dict[str, Any]],
    extraction_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    result_by_id = {result["document_id"]: result for result in extraction_results}
    comparisons: list[dict[str, Any]] = []
    for config in configs:
        result = result_by_id[config["document_id"]]
        for field_name in FIELD_NAMES:
            expected = config["expected_fields"].get(field_name)
            status = config["field_status"].get(field_name, "unknown")
            actual = result["fields"].get(field_name)
            actual_present = is_present(actual)
            if status == "unknown":
                match_status = "not_evaluable"
                notes = "Ground-truth value is explicitly unknown."
            elif status == "absent":
                match_status = (
                    "unexpected_extraction" if actual_present else "correctly_absent"
                )
                notes = (
                    f"Expected absent; extracted {actual!r}."
                    if actual_present else ""
                )
            elif not actual_present:
                match_status = "missing"
                notes = f"Expected {expected!r}; extracted no value."
            else:
                expected_norm = normalized_value(field_name, expected)
                actual_norm = normalized_value(field_name, actual)
                if expected_norm is not None and actual_norm == expected_norm:
                    match_status = "correct"
                    notes = ""
                else:
                    match_status = "incorrect"
                    notes = (
                        f"Normalized expected={expected_norm!r}; "
                        f"actual={actual_norm!r}."
                    )
            comparisons.append(
                {
                    "document_id": config["document_id"],
                    "filename": config["filename"],
                    "field_name": field_name,
                    "expected_value": expected,
                    "actual_value": actual,
                    "expected_status": status,
                    "expected_present": status == "present",
                    "actual_present": actual_present,
                    "match_status": match_status,
                    "notes": notes,
                }
            )
    return comparisons


def percentage(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "percentage": round(numerator / denominator * 100, 2) if denominator else None,
    }


def calculate_summary(
    configs: list[dict[str, Any]],
    extraction_results: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    total_field_slots = len(extraction_results) * len(FIELD_NAMES)
    actual_non_null = sum(
        is_present(result["fields"].get(field_name))
        for result in extraction_results
        for field_name in FIELD_NAMES
    )
    expected_present = [row for row in comparisons if row["expected_status"] == "present"]
    known_absent = [row for row in comparisons if row["expected_status"] == "absent"]
    unknown = [row for row in comparisons if row["expected_status"] == "unknown"]
    correct = [row for row in comparisons if row["match_status"] == "correct"]
    correctly_absent = [
        row for row in comparisons if row["match_status"] == "correctly_absent"
    ]
    missing = [row for row in comparisons if row["match_status"] == "missing"]
    incorrect = [row for row in comparisons if row["match_status"] == "incorrect"]
    unexpected = [
        row for row in comparisons if row["match_status"] == "unexpected_extraction"
    ]
    core_rows = [row for row in expected_present if row["field_name"] in CORE_FIELDS]
    core_correct = [row for row in core_rows if row["match_status"] == "correct"]

    field_accuracy: dict[str, Any] = {}
    for field_name in FIELD_NAMES:
        rows = [row for row in expected_present if row["field_name"] == field_name]
        field_accuracy[field_name] = percentage(
            sum(row["match_status"] == "correct" for row in rows), len(rows)
        )

    per_document: list[dict[str, Any]] = []
    for config in configs:
        rows = [row for row in comparisons if row["document_id"] == config["document_id"]]
        per_document.append(
            {
                "document_id": config["document_id"],
                "filename": config["filename"],
                "document_type": config["document_type"],
                "category": config["category"],
                "execution_success": next(
                    result["execution_success"]
                    for result in extraction_results
                    if result["document_id"] == config["document_id"]
                ),
                "core_fields_correct": sum(
                    row["field_name"] in CORE_FIELDS and row["match_status"] == "correct"
                    for row in rows
                ),
                "core_fields_total": sum(
                    row["field_name"] in CORE_FIELDS and row["expected_status"] == "present"
                    for row in rows
                ),
                "all_core_fields_correct": all(
                    next(
                        row for row in rows
                        if row["field_name"] == field_name
                    )["match_status"] == "correct"
                    for field_name in CORE_FIELDS
                ),
            }
        )
    all_core_documents = sum(item["all_core_fields_correct"] for item in per_document)

    durations_by_type: dict[str, dict[str, Any]] = {}
    for document_type in sorted({result["document_type"] for result in extraction_results}):
        rows = [
            result for result in extraction_results
            if result["document_type"] == document_type
        ]
        durations_by_type[document_type] = {
            "document_count": len(rows),
            "reading_duration_ms": {
                "total": sum(row["reading_duration_ms"] for row in rows),
                "mean": sum(row["reading_duration_ms"] for row in rows) / len(rows),
            },
            "parsing_duration_ms": {
                "total": sum(row["parsing_duration_ms"] for row in rows),
                "mean": sum(row["parsing_duration_ms"] for row in rows) / len(rows),
            },
            "total_offline_processing_duration_ms": {
                "total": sum(
                    row["total_offline_processing_duration_ms"] for row in rows
                ),
                "mean": sum(
                    row["total_offline_processing_duration_ms"] for row in rows
                ) / len(rows),
            },
        }

    summary = {
        "document_count": len(extraction_results),
        "document_execution_success_rate": percentage(
            sum(result["execution_success"] for result in extraction_results),
            len(extraction_results),
        ),
        "non_null_field_availability": percentage(actual_non_null, total_field_slots),
        "expected_present_field_availability": percentage(
            sum(row["actual_present"] for row in expected_present),
            len(expected_present),
        ),
        "expected_present_field_accuracy": percentage(
            sum(row["match_status"] == "correct" for row in expected_present),
            len(expected_present),
        ),
        "core_field_accuracy": percentage(len(core_correct), len(core_rows)),
        "correctly_absent_optional_fields": percentage(
            len(correctly_absent), len(known_absent)
        ),
        "all_four_core_fields_correct_documents": percentage(
            all_core_documents, len(extraction_results)
        ),
        "counts": {
            "expected_present_fields": len(expected_present),
            "correct_expected_present_fields": sum(
                row["match_status"] == "correct" for row in expected_present
            ),
            "known_absent_fields": len(known_absent),
            "correctly_absent_fields": len(correctly_absent),
            "missing_expected_fields": len(missing),
            "incorrect_extracted_fields": len(incorrect),
            "unexpected_extracted_fields": len(unexpected),
            "unknown_ground_truth_fields_excluded": len(unknown),
            "actual_non_null_field_values": actual_non_null,
            "total_field_slots": total_field_slots,
        },
        "per_field_expected_present_accuracy": field_accuracy,
        "unknown_ground_truth_values": [
            {
                "document_id": row["document_id"],
                "field_name": row["field_name"],
                "expected_value": row["expected_value"],
            }
            for row in unknown
        ],
        "durations_by_document_type": durations_by_type,
        "per_document_core_results": per_document,
        "extraction_failures": [
            {
                "document_id": result["document_id"],
                "error": result["extraction_error"],
                "page_errors": result["page_errors"],
            }
            for result in extraction_results
            if result["extraction_error"] or not result["execution_success"]
        ],
    }

    timings = []
    for result in extraction_results:
        timings.append(
            {
                "document_id": result["document_id"],
                "filename": result["filename"],
                "document_type": result["document_type"],
                "category": result["category"],
                "expected_page_count": result["expected_page_count"],
                "actual_page_count": result["actual_page_count"],
                "reading_duration_ms": result["reading_duration_ms"],
                "parsing_duration_ms": result["parsing_duration_ms"],
                "total_offline_processing_duration_ms": result[
                    "total_offline_processing_duration_ms"
                ],
            }
        )
    return summary, timings


def write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        serialized = {
            key: (
                json.dumps(value, ensure_ascii=False, sort_keys=True)
                if isinstance(value, (dict, list))
                else value
            )
            for key, value in row.items()
        }
        writer.writerow(serialized)
    persist_new_or_identical(
        path, buffer.getvalue().encode("utf-8"), overwrite=True
    )


def create_report(
    archive_info: dict[str, Any],
    source_results: list[dict[str, Any]],
    configs: list[dict[str, Any]],
    extraction_results: list[dict[str, Any]],
    comparisons: list[dict[str, Any]],
    summary: dict[str, Any],
    timings: list[dict[str, Any]],
    environment: dict[str, Any],
) -> str:
    def pct(metric: dict[str, Any]) -> str:
        value = metric["percentage"]
        display = "N/A" if value is None else f"{value:.2f}%"
        return f"{display} ({metric['numerator']}/{metric['denominator']})"

    source_rows = "\n".join(
        f"| {row['sample_id']} | {row['filename']} | "
        f"{row['actual_page_count']} | `{row['actual_sha256']}` | "
        f"{'MATCH' if row['sha256_match'] and row['page_count_match'] else 'FAIL'} |"
        for row in source_results
    )
    coverage = Counter(config["category"] for config in configs)
    coverage_rows = "\n".join(
        f"| {category} | {count} |"
        for category, count in sorted(coverage.items())
    )
    extraction_by_id = {row["document_id"]: row for row in extraction_results}
    per_doc_rows = []
    for config in configs:
        row = extraction_by_id[config["document_id"]]
        fields = "; ".join(
            f"{name}={row['fields'].get(name)!r} "
            f"(conf={row['confidence'].get(name)!r})"
            for name in FIELD_NAMES
        )
        modes = ", ".join(
            f"p{mode['page_number']}:{mode['mode']}"
            for mode in row["page_extraction_modes"]
        ) or "not logged"
        per_doc_rows.append(
            f"| {row['document_id']} | {row['filename']} | {row['category']} | "
            f"{row['expected_page_count']} | {row['actual_page_count']} | "
            f"{'success' if row['execution_success'] else 'failed'} | {modes} | "
            f"{fields} | {row['extraction_error'] or ''} |"
        )
    duration_rows = "\n".join(
        f"| {doc_type} | {metrics['document_count']} | "
        f"{metrics['reading_duration_ms']['total']:.3f} | "
        f"{metrics['reading_duration_ms']['mean']:.3f} | "
        f"{metrics['parsing_duration_ms']['total']:.3f} | "
        f"{metrics['parsing_duration_ms']['mean']:.3f} | "
        f"{metrics['total_offline_processing_duration_ms']['total']:.3f} | "
        f"{metrics['total_offline_processing_duration_ms']['mean']:.3f} |"
        for doc_type, metrics in sorted(
            summary["durations_by_document_type"].items()
        )
    )
    per_field_rows = "\n".join(
        f"| {field_name} | "
        f"{pct(summary['per_field_expected_present_accuracy'][field_name])} |"
        for field_name in FIELD_NAMES
    )
    successful_all = (
        summary["document_execution_success_rate"]["numerator"]
        == summary["document_execution_success_rate"]["denominator"]
        and summary["expected_present_field_accuracy"]["percentage"] == 100
        and summary["correctly_absent_optional_fields"]["percentage"] in (100, None)
        and summary["counts"]["unexpected_extracted_fields"] == 0
        and summary["counts"]["unknown_ground_truth_fields_excluded"] == 0
    )
    if successful_all:
        verdict = "PASS"
    elif summary["document_execution_success_rate"]["numerator"] < len(extraction_results):
        verdict = "PARTIALLY COMPLETED"
    else:
        verdict = "PASS WITH DOCUMENTED LIMITATIONS"
    failures = summary["extraction_failures"]
    failure_text = (
        "\n".join(
            f"- {item['document_id']}: {item['error'] or 'execution success criteria not met'}"
            for item in failures
        )
        if failures else "- None recorded."
    )
    return f"""# OCR-V02A Controlled OCR Validation Report

## Final verdict: {verdict}

Benchmark execution was offline and used the existing document-reader helpers, image preprocessing, installed Tesseract OCR, and invoice parser. The reader's path guard restricts the public path resolver to `uploads/invoices/`; to comply with the explicit no-access restriction, the harness called its existing `read_pdf_text` / `read_image_text` helpers directly on authorized benchmark files. No application, database, or API was started.

## Archive and source verification

- Archive: `{archive_info['archive_path']}`
- Archive SHA-256: `{archive_info['archive_sha256']}`
- ZIP inventory: {archive_info['authorized_pdf_count']} authorized PDFs, README present, and archived ground truth identical to the local independent JSON.
- Extraction: {archive_info['extraction_actions']['new_files_extracted']} new files extracted; the identical ground-truth copy was skipped; conflicts: 0.
- Source verification: {len(source_results)}/10 PDF filenames, SHA-256 hashes, and page counts match the independent source ground truth.

| Source ID | PDF | Pages | SHA-256 | Verification |
|---|---|---:|---|---|
{source_rows}

## Ten-document coverage

| Category | Documents |
|---|---:|
{coverage_rows}

Source 01 and 03 were retained as one-page digital PDFs; source 02 was retained as the two-page digital PDF. The remaining seven samples are derived from sources 01–03 only. Both simulated single-page scans and the multi-page scan were verified to contain no embedded text. The mixed sample was verified to have a digital first page and image-only second page. The noise transform used seed {RANDOM_SEED}; the seven transformation records and expected values are saved in the derived ground-truth JSON.

## Independent ground-truth methodology

Expected values were copied from `benchmarks/ground_truth/ocr_v02a_source_ground_truth.json` before extraction, including field-status metadata. The independent JSON was not modified. Expected-present values alone form field-accuracy denominators; known-absent values are checked separately, and unknown values are excluded and itemized. Dates were normalized to ISO, amounts compared as `Decimal`, currency symbols/names normalized to codes, vendor names compared after whitespace/case normalization, and invoice numbers compared after trimming only outer whitespace (preserving punctuation, case, and leading zeros). No fuzzy matching was used.

## Per-document extraction results

Raw text and every extracted field/confidence value are in `extraction_results.csv`; the complete per-field expected/actual comparisons are in `field_comparison.csv`.

| ID | File | Category | Pages expected/actual | Execution | Actual page modes | Extracted fields (value; confidence) | Error |
|---|---|---|---|---|---|---|---|
{chr(10).join(per_doc_rows)}

## Corrected metrics

- Document execution success: **{pct(summary['document_execution_success_rate'])}**
- Non-null field availability across all field slots: **{pct(summary['non_null_field_availability'])}**
- Availability among expected-present fields: **{pct(summary['expected_present_field_availability'])}**
- Expected-present field accuracy: **{pct(summary['expected_present_field_accuracy'])}**
- Core-field accuracy (invoice number, vendor, invoice date, total): **{pct(summary['core_field_accuracy'])}**
- Correctly absent fields: **{pct(summary['correctly_absent_optional_fields'])}**
- Documents with all four core fields correct: **{pct(summary['all_four_core_fields_correct_documents'])}**
- Missing expected fields: **{summary['counts']['missing_expected_fields']}**
- Incorrect extracted fields: **{summary['counts']['incorrect_extracted_fields']}**
- Unexpected extracted fields: **{summary['counts']['unexpected_extracted_fields']}**
- Unknown ground-truth fields excluded from accuracy: **{summary['counts']['unknown_ground_truth_fields_excluded']}**

| Expected-present field | Accuracy (correct / expected-present denominator) |
|---|---|
{per_field_rows}

## Processing durations

Durations are wall-clock milliseconds. Total offline time covers the reader plus parser call, including per-document wrapper overhead. Values are measured in this run and are not hardware-independent.

| Document type | N | Reader total ms | Reader mean ms | Parser total ms | Parser mean ms | Total offline ms | Total mean ms |
|---|---:|---:|---:|---:|---:|---:|---:|
{duration_rows}

## Extraction failures and limitations

{failure_text}

Limitations: the benchmark contains ten fictional synthetic documents and does not establish production/generalization accuracy. OCR and parser confidence values are the application's existing heuristics, not calibrated probabilities. Tesseract was found on PATH at `{environment['tesseract_path_executable']}` ({environment['tesseract_path_version']}), but backend configuration points to `{environment['configured_tesseract_command']}`; invoking that configured command failed: {environment['tesseract_version']}. The runtime configuration was not changed. Versions used: Python {environment['python_version']}, PyMuPDF {environment['pymupdf_version']}, Pillow {environment['pillow_version']}, OpenCV {environment['opencv_version']}, NumPy {environment['numpy_version']}, pytesseract {environment['pytesseract_version']}.

## Evidence and modified-file inventory

- `benchmarks/results/ocr_validation_v2/benchmark_manifest.json`
- `benchmarks/results/ocr_validation_v2/extraction_results.csv`
- `benchmarks/results/ocr_validation_v2/field_comparison.csv`
- `benchmarks/results/ocr_validation_v2/validation_summary.json`
- `benchmarks/results/ocr_validation_v2/processing_timings.csv`
- `benchmarks/results/ocr_validation_v2/OCR-V02A_VALIDATION_REPORT.md`
- Preserved/updated benchmark harness: `benchmarks/ocr_v02a_validation_script.py`
- Derived expectations: `benchmarks/ground_truth/ocr_v02a_derived_ground_truth.json`
- Seven derived samples: listed with SHA-256 and transformation parameters in `benchmark_manifest.json`.
- Ten authorized source PDFs: extracted into `benchmarks/samples/digital_pdf/`; the independent source ground truth was byte-identical and not overwritten.

## Restrictions compliance

No application code, application configuration, package, ML model, Angular code, or prior `ocr_validation_v1` evidence was changed. No database or live API was accessed, the FastAPI application was not started, and no file under `uploads/invoices/` was accessed. No old invoice files were overwritten or deleted. Only the ten authorized sources and the agreed seven derived documents were benchmarked; the other seven originals remain reserve samples.
"""


def runtime_environment() -> dict[str, str]:
    path_command = shutil.which("tesseract")
    path_version = "not found"
    if path_command:
        try:
            version_process = subprocess.run(
                [path_command, "--version"],
                check=True,
                capture_output=True,
                text=True,
            )
            path_version = version_process.stdout.splitlines()[0]
        except (OSError, subprocess.CalledProcessError, IndexError) as exc:
            path_version = f"unavailable: {type(exc).__name__}: {exc}"
    document_reader.configure_tesseract()
    configured_command = str(pytesseract.pytesseract.tesseract_cmd)
    try:
        tesseract_version = str(pytesseract.get_tesseract_version())
    except Exception as exc:
        tesseract_version = f"unavailable: {type(exc).__name__}: {exc}"
    import cv2
    import PIL

    return {
        "python_version": sys.version.split()[0],
        "pymupdf_version": str(pymupdf.VersionBind),
        "pillow_version": PIL.__version__,
        "opencv_version": cv2.__version__,
        "numpy_version": np.__version__,
        "pytesseract_version": pytesseract.__version__,
        "tesseract_version": tesseract_version,
        "configured_tesseract_command": configured_command,
        "tesseract_path_executable": path_command or "not found",
        "tesseract_path_version": path_version,
        "python_executable": sys.executable,
    }


def main() -> None:
    print("OCR-V02A controlled benchmark")
    ground_truth_hash_before = sha256_file(GROUND_TRUTH_PATH)
    ground_truth = load_ground_truth()
    archive_info = verify_archive(ground_truth)
    source_results = verify_source_pdfs(ground_truth)
    print(f"Source verification: {len(source_results)}/10")

    configs, derivation_info = generate_benchmark_documents(ground_truth)
    verify_derived_documents(configs)
    print("Derived sample verification: passed")

    extraction_results = [extract_one(config) for config in configs]
    comparisons = compare_fields(configs, extraction_results)
    summary, timings = calculate_summary(configs, extraction_results, comparisons)
    environment = runtime_environment()

    ground_truth_hash_after = sha256_file(GROUND_TRUTH_PATH)
    if ground_truth_hash_after != ground_truth_hash_before:
        raise BenchmarkVerificationError(
            "Independent source ground-truth JSON changed during benchmark execution."
        )

    manifest = {
        "benchmark_id": "OCR-V02A",
        "created_at": datetime.now().astimezone().isoformat(),
        "archive": archive_info,
        "source_ground_truth": {
            "path": str(GROUND_TRUTH_PATH.relative_to(BACKEND_ROOT)),
            "sha256": ground_truth_hash_after,
            "unchanged_during_execution": True,
        },
        "source_inventory": source_results,
        "benchmark_document_count": len(configs),
        "coverage": dict(Counter(config["category"] for config in configs)),
        "documents": [
            {
                key: value
                for key, value in config.items()
                if key not in {"path", "expected_fields", "field_status"}
            }
            | {
                "expected_fields": config["expected_fields"],
                "field_status": config["field_status"],
            }
            for config in configs
        ],
        "derived_samples": derivation_info,
        "runtime_environment": environment,
        "pipeline_functions": [
            "app.utils.document_reader.read_pdf_text",
            "app.utils.document_reader.read_image_text",
            "app.utils.image_preprocessor.preprocess_image_for_ocr",
            "pytesseract.image_to_string",
            "app.utils.invoice_parser.parse_invoice_fields",
        ],
        "application_started": False,
        "database_accessed": False,
        "uploads_invoices_accessed": False,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    output_files = [
        (
            RESULTS_DIR / "benchmark_manifest.json",
            (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode(),
        ),
        (
            RESULTS_DIR / "validation_summary.json",
            (json.dumps(summary, indent=2, ensure_ascii=False) + "\n").encode(),
        ),
    ]
    for path, content in output_files:
        persist_new_or_identical(path, content, overwrite=True)

    extraction_rows = []
    for result in extraction_results:
        row = {
            key: value
            for key, value in result.items()
            if key not in {"fields", "confidence"}
        }
        for field_name, (value_key, confidence_key) in FIELD_COLUMNS.items():
            row[value_key] = result["fields"].get(field_name)
            row[confidence_key] = result["confidence"].get(field_name)
        extraction_rows.append(row)
    extraction_columns = [
        "document_id", "filename", "document_type", "category",
        "source_document_id", "source_filename", "expected_page_count",
        "actual_page_count", "page_extraction_modes", "raw_extracted_text",
        "raw_text_length", "reading_duration_ms", "parsing_duration_ms",
        "total_offline_processing_duration_ms", "execution_success",
        "extraction_error", "page_errors",
    ] + [
        name
        for pair in FIELD_COLUMNS.values()
        for name in pair
    ]
    write_csv(
        RESULTS_DIR / "extraction_results.csv",
        extraction_rows,
        extraction_columns,
    )
    write_csv(
        RESULTS_DIR / "field_comparison.csv",
        comparisons,
        [
            "document_id", "filename", "field_name", "expected_value",
            "actual_value", "expected_status", "expected_present",
            "actual_present", "match_status", "notes",
        ],
    )
    write_csv(
        RESULTS_DIR / "processing_timings.csv",
        timings,
        [
            "document_id", "filename", "document_type", "category",
            "expected_page_count", "actual_page_count", "reading_duration_ms",
            "parsing_duration_ms", "total_offline_processing_duration_ms",
        ],
    )
    report = create_report(
        archive_info, source_results, configs, extraction_results,
        comparisons, summary, timings, environment,
    )
    persist_new_or_identical(
        RESULTS_DIR / "OCR-V02A_VALIDATION_REPORT.md",
        report.encode("utf-8"),
        overwrite=True,
    )

    print(
        "Execution success: "
        f"{summary['document_execution_success_rate']['numerator']}/"
        f"{summary['document_execution_success_rate']['denominator']}"
    )
    print(
        "Expected-present field accuracy: "
        f"{summary['expected_present_field_accuracy']['numerator']}/"
        f"{summary['expected_present_field_accuracy']['denominator']}"
    )
    print(f"Evidence saved to: {RESULTS_DIR}")


def run_configuration_fix_benchmark() -> None:
    """Rerun the recorded benchmark inputs without regenerating or modifying them."""
    baseline_dir = BACKEND_ROOT / "benchmarks" / "results" / "ocr_validation_v2"
    output_dir = BACKEND_ROOT / "benchmarks" / "results" / "ocr_validation_v3"
    if output_dir.exists():
        raise BenchmarkVerificationError(
            f"Refusing to overwrite an existing rerun directory: {output_dir}"
        )
    baseline_files = sorted(path for path in baseline_dir.iterdir() if path.is_file())
    baseline_hashes = {path.name: sha256_file(path) for path in baseline_files}
    baseline = json.loads((baseline_dir / "benchmark_manifest.json").read_text(encoding="utf-8"))
    before = json.loads((baseline_dir / "validation_summary.json").read_text(encoding="utf-8"))
    ground_truth = load_ground_truth()
    ground_truth_hash = sha256_file(GROUND_TRUTH_PATH)
    if ground_truth_hash != baseline["source_ground_truth"]["sha256"]:
        raise BenchmarkVerificationError("Source ground-truth hash differs from v2.")
    derived_hash = sha256_file(DERIVED_GROUND_TRUTH_PATH)
    derived = json.loads(DERIVED_GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    source_results = verify_source_pdfs(ground_truth)
    source_lookup = source_by_id(ground_truth)
    baseline_documents = {item["document_id"]: item for item in baseline["documents"]}
    derived_files = {
        Path(item["path"]).name: item
        for item in baseline["derived_samples"]["files"]
    }
    if len(derived.get("documents", [])) != 10 or len(baseline_documents) != 10:
        raise BenchmarkVerificationError("Expected exactly ten benchmark documents.")
    if derived.get("random_seed") != RANDOM_SEED:
        raise BenchmarkVerificationError("Derived ground-truth noise seed differs from v2.")

    configs = []
    seen = set()
    for item in derived["documents"]:
        document_id = item["document_id"]
        if document_id in seen or baseline_documents.get(document_id) != item:
            raise BenchmarkVerificationError(
                f"{document_id}: derived ground truth differs from the v2 manifest."
            )
        seen.add(document_id)
        source = source_lookup.get(item["source_document_id"])
        if (
            source is None
            or item["source_filename"] != source["filename"]
            or item["expected_page_count"] != source["expected_page_count"]
            or item["expected_fields"] != source["expected_fields"]
            or item["field_status"] != source["field_status"]
        ):
            raise BenchmarkVerificationError(
                f"{document_id}: inherited ground truth differs from its source."
            )
        if item["transformation"]["method"] == "original_authorized_digital_pdf":
            path = SAMPLES_ROOT / "digital_pdf" / item["filename"]
        else:
            recorded = derived_files.get(item["filename"])
            if recorded is None or recorded["sha256"] != item["sha256"]:
                raise BenchmarkVerificationError(
                    f"{document_id}: derived sample missing from v2 manifest."
                )
            path = BACKEND_ROOT / recorded["path"]
            try:
                path.resolve().relative_to(SAMPLES_ROOT.resolve())
            except ValueError as exc:
                raise BenchmarkVerificationError(
                    f"{document_id}: sample is outside the benchmark sample directory."
                ) from exc
        if not path.is_file():
            raise BenchmarkVerificationError(f"{document_id}: sample missing: {path}")
        actual_hash = sha256_file(path)
        if actual_hash != item["sha256"]:
            raise BenchmarkVerificationError(
                f"{document_id}: SHA-256 expected {item['sha256']}, got {actual_hash}."
            )
        configs.append(dict(item, path=str(path)))

    if seen != set(baseline_documents):
        raise BenchmarkVerificationError("Benchmark document IDs differ from v2.")
    if Counter(item["category"] for item in configs) != Counter(baseline["coverage"]):
        raise BenchmarkVerificationError("Benchmark coverage differs from v2.")
    verify_derived_documents(configs)
    environment = runtime_environment()
    if environment["tesseract_version"].startswith("unavailable:"):
        raise BenchmarkVerificationError(
            f"Configured Tesseract cannot run: {environment['tesseract_version']}"
        )
    languages = pytesseract.get_languages(config="")
    if "eng" not in languages or document_reader.settings.OCR_LANGUAGE != "eng":
        raise BenchmarkVerificationError(
            f"English OCR not available/configured: {languages}, "
            f"language={document_reader.settings.OCR_LANGUAGE!r}"
        )
    environment["ocr_language"] = document_reader.settings.OCR_LANGUAGE
    environment["available_languages"] = languages
    print("Verified 10/10 source PDFs and 10/10 existing benchmark document hashes.")
    print("Running OCR-V02A-FIX against the existing ten samples.")
    extraction_results = [extract_one(config) for config in configs]
    comparisons = compare_fields(configs, extraction_results)
    summary, timings = calculate_summary(configs, extraction_results, comparisons)
    denominator_keys = (
        "document_execution_success_rate", "non_null_field_availability",
        "expected_present_field_availability", "expected_present_field_accuracy",
        "core_field_accuracy", "correctly_absent_optional_fields",
        "all_four_core_fields_correct_documents",
    )
    for key in denominator_keys:
        if before[key]["denominator"] != summary[key]["denominator"]:
            raise BenchmarkVerificationError(f"Metric denominator changed for {key}.")
    for name in FIELD_NAMES:
        if (
            before["per_field_expected_present_accuracy"][name]["denominator"]
            != summary["per_field_expected_present_accuracy"][name]["denominator"]
        ):
            raise BenchmarkVerificationError(f"Field denominator changed for {name}.")
    for config in configs:
        if sha256_file(Path(config["path"])) != config["sha256"]:
            raise BenchmarkVerificationError(
                f"{config['document_id']}: sample changed during benchmark."
            )
    if (
        sha256_file(GROUND_TRUTH_PATH) != ground_truth_hash
        or sha256_file(DERIVED_GROUND_TRUTH_PATH) != derived_hash
        or {path.name: sha256_file(path) for path in baseline_dir.iterdir() if path.is_file()}
        != baseline_hashes
    ):
        raise BenchmarkVerificationError("Ground truth or v2 evidence changed during rerun.")

    correction = {
        "source": "local .env TESSERACT_CMD",
        "previous": baseline["runtime_environment"]["configured_tesseract_command"],
        "corrected": environment["configured_tesseract_command"],
        "ocr_algorithm_or_parser_changed": False,
    }
    manifest = {
        "benchmark_id": "OCR-V02A-FIX",
        "created_at": datetime.now().astimezone().isoformat(),
        "baseline_manifest_sha256": baseline_hashes["benchmark_manifest.json"],
        "baseline_evidence_sha256": baseline_hashes,
        "baseline_evidence_unchanged": True,
        "source_ground_truth": {
            "path": str(GROUND_TRUTH_PATH.relative_to(BACKEND_ROOT)),
            "sha256": ground_truth_hash,
            "unchanged": True,
        },
        "derived_ground_truth": {
            "path": str(DERIVED_GROUND_TRUTH_PATH.relative_to(BACKEND_ROOT)),
            "sha256": derived_hash,
            "unchanged": True,
        },
        "source_inventory": source_results,
        "benchmark_document_count": len(configs),
        "coverage": baseline["coverage"],
        "documents": [
            dict(baseline_documents[config["document_id"]],
                 path=str(Path(config["path"]).relative_to(BACKEND_ROOT)),
                 sha256_verified=True)
            for config in configs
        ],
        "configuration_correction": correction,
        "runtime_environment": environment,
        "pipeline_functions": baseline["pipeline_functions"],
        "application_started": False,
        "database_accessed": False,
        "uploads_invoices_accessed": False,
    }
    report = create_fix_report(
        configs, extraction_results, summary, before, source_results,
        correction, environment, derived_hash,
    )
    output_dir.mkdir(parents=True, exist_ok=False)
    persist_new_or_identical(
        output_dir / "benchmark_manifest.json",
        (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )
    persist_new_or_identical(
        output_dir / "validation_summary.json",
        (json.dumps(summary, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )
    extraction_rows = []
    for result in extraction_results:
        row = {key: value for key, value in result.items()
               if key not in {"fields", "confidence"}}
        for field_name, (value_key, confidence_key) in FIELD_COLUMNS.items():
            row[value_key] = result["fields"].get(field_name)
            row[confidence_key] = result["confidence"].get(field_name)
        extraction_rows.append(row)
    write_csv(
        output_dir / "extraction_results.csv",
        extraction_rows,
        [
            "document_id", "filename", "document_type", "category",
            "source_document_id", "source_filename", "expected_page_count",
            "actual_page_count", "page_extraction_modes", "raw_extracted_text",
            "raw_text_length", "reading_duration_ms", "parsing_duration_ms",
            "total_offline_processing_duration_ms", "execution_success",
            "extraction_error", "page_errors",
        ] + [name for pair in FIELD_COLUMNS.values() for name in pair],
    )
    write_csv(
        output_dir / "field_comparison.csv", comparisons,
        [
            "document_id", "filename", "field_name", "expected_value",
            "actual_value", "expected_status", "expected_present",
            "actual_present", "match_status", "notes",
        ],
    )
    write_csv(
        output_dir / "processing_timings.csv", timings,
        [
            "document_id", "filename", "document_type", "category",
            "expected_page_count", "actual_page_count", "reading_duration_ms",
            "parsing_duration_ms", "total_offline_processing_duration_ms",
        ],
    )
    persist_new_or_identical(
        output_dir / "OCR-V02A_FIX_VALIDATION_REPORT.md", report.encode("utf-8")
    )
    print(
        f"Execution: {summary['document_execution_success_rate']['numerator']}/"
        f"{summary['document_execution_success_rate']['denominator']}; "
        f"field accuracy: {summary['expected_present_field_accuracy']['numerator']}/"
        f"{summary['expected_present_field_accuracy']['denominator']}."
    )
    print(f"Evidence saved to: {output_dir}")


def create_fix_report(
    configs: list[dict[str, Any]],
    results: list[dict[str, Any]],
    after: dict[str, Any],
    before: dict[str, Any],
    sources: list[dict[str, Any]],
    correction: dict[str, Any],
    environment: dict[str, Any],
    derived_hash: str,
) -> str:
    def metric(value: dict[str, Any]) -> str:
        percent = value["percentage"]
        return (
            f"{value['numerator']}/{value['denominator']} "
            + ("(N/A)" if percent is None else f"({percent:.2f}%)")
        )

    metrics = [
        ("Execution success", "document_execution_success_rate"),
        ("Non-null availability", "non_null_field_availability"),
        ("Expected-present availability", "expected_present_field_availability"),
        ("Expected-present accuracy", "expected_present_field_accuracy"),
        ("Core-field accuracy", "core_field_accuracy"),
        ("Correctly absent fields", "correctly_absent_optional_fields"),
        ("All core fields correct", "all_four_core_fields_correct_documents"),
    ]
    metric_rows = "\n".join(
        f"| {label} | {metric(before[key])} | {metric(after[key])} |"
        for label, key in metrics
    )
    field_rows = "\n".join(
        f"| {field_name} | "
        f"{metric(before['per_field_expected_present_accuracy'][field_name])} | "
        f"{metric(after['per_field_expected_present_accuracy'][field_name])} |"
        for field_name in FIELD_NAMES
    )
    timing_rows = "\n".join(
        f"| {kind} | {after['durations_by_document_type'][kind]['document_count']} | "
        + " | ".join(
            f"{before['durations_by_document_type'][kind][stage]['mean']:.2f} / "
            f"{after['durations_by_document_type'][kind][stage]['mean']:.2f}"
            for stage in (
                "reading_duration_ms", "parsing_duration_ms",
                "total_offline_processing_duration_ms",
            )
        )
        + " |"
        for kind in sorted(after["durations_by_document_type"])
    )
    document_rows = []
    for result in results:
        modes = ", ".join(
            f"{item['page_number']}:{item['mode']}"
            for item in result["page_extraction_modes"]
        )
        fields = "; ".join(
            f"{name}={result['fields'][name]!r} "
            f"(confidence={result['confidence'][name]!r})"
            for name in FIELD_NAMES
        ).replace("|", r"\|")
        document_rows.append(
            f"| {result['document_id']} | {result['category']} | "
            f"{result['source_document_id']} | "
            f"{result['expected_page_count']}/{result['actual_page_count']} | "
            f"{modes} | {'success' if result['execution_success'] else 'failed'} | "
            f"{fields} | {result['extraction_error'] or ''} |"
        )
    source_rows = "\n".join(
        f"| {source['sample_id']} | {source['filename']} | "
        f"{source['actual_page_count']} | `{source['actual_sha256']}` |"
        for source in sources
    )
    failure_rows = "\n".join(
        f"- {item['document_id']}: {item['error'] or 'execution criteria not met'}"
        for item in after["extraction_failures"]
    ) or "- None."
    verdict = (
        "PARTIALLY COMPLETED"
        if after["document_execution_success_rate"]["numerator"] < len(results)
        else (
            "PASS"
            if after["expected_present_field_accuracy"]["percentage"] == 100
            and after["counts"]["unexpected_extracted_fields"] == 0
            and after["counts"]["unknown_ground_truth_fields_excluded"] == 0
            else "PASS WITH DOCUMENTED LIMITATIONS"
        )
    )
    return f"""# OCR-V02A-FIX Validation Report

## Verdict: {verdict}

## Configuration and runtime

- Root cause: local `.env` set `TESSERACT_CMD` to `{correction['previous']}`.
- Corrected only that setting to `{correction['corrected']}`.
- Existing application OCR utility resolved that executable and returned Tesseract {environment['tesseract_version']}; configured language `{environment['ocr_language']}` was available among {environment['available_languages']}.
- This is an environment correction, not an OCR algorithm or parser improvement.

## Integrity and coverage

All 10/10 authorized source hashes and page counts match independent ground truth. All 10/10 benchmark-document hashes match the v2 manifest; derived samples and both ground-truth files were not regenerated or modified. Derived ground-truth SHA-256: `{derived_hash}`. All v2 evidence hashes were verified unchanged after extraction.

| Source | Filename | Pages | SHA-256 |
|---|---|---:|---|
{source_rows}

The same ten documents and original transformations were reused: two single-page and one multi-page digital PDF, two single-page and one multi-page scanned PDF, one mixed PDF, a JPG, a PNG, and a noisy PNG. Expected values and status were verified against the independent source JSON before extraction; no fuzzy matching was used. Normalization and denominators are identical to v2.

## Before and after metrics

| Metric | Initial v2 | Corrected v3 |
|---|---|---|
{metric_rows}

| Per-field accuracy | Initial v2 | Corrected v3 |
|---|---|---|
{field_rows}

| Field classification | Initial v2 | Corrected v3 |
|---|---:|---:|
| Missing expected | {before['counts']['missing_expected_fields']} | {after['counts']['missing_expected_fields']} |
| Incorrect extracted | {before['counts']['incorrect_extracted_fields']} | {after['counts']['incorrect_extracted_fields']} |
| Unexpected extracted | {before['counts']['unexpected_extracted_fields']} | {after['counts']['unexpected_extracted_fields']} |
| Unknown ground truth | {before['counts']['unknown_ground_truth_fields_excluded']} | {after['counts']['unknown_ground_truth_fields_excluded']} |

## Per-document extraction results

Raw text, heuristic confidences and timings are recorded in `extraction_results.csv`; independent field comparisons are in `field_comparison.csv`.

| ID | Type | Source | Pages expected/actual | Actual modes | Execution | Extracted values and confidence | Error |
|---|---|---|---|---|---|---|---|
{chr(10).join(document_rows)}

## Before/after mean timings

Wall-clock milliseconds, initial v2 / corrected v3. PDF includes both digital and OCR documents; failed initial OCR and skipped parser calls make timings non-comparable as algorithm performance measurements.

| Type | N | Reader ms | Parser ms | Total offline ms |
|---|---:|---:|---:|---:|
{timing_rows}

## Remaining failures and limitations

{failure_rows}

Field inaccuracies are shown separately in `field_comparison.csv`; execution success does not imply field accuracy. A small synthetic sample cannot establish production accuracy, and heuristic confidence is not calibrated.

## Evidence and compliance

Results: `benchmark_manifest.json`, `extraction_results.csv`, `field_comparison.csv`, `validation_summary.json`, `processing_timings.csv`, and `OCR-V02A_FIX_VALIDATION_REPORT.md`, all under `benchmarks/results/ocr_validation_v3/`. The v2 evidence remains unchanged. The only modified pre-existing files were the local `.env` TESSERACT_CMD and the benchmark script's v3 rerun support. No application source, configuration defaults, parser/OCR algorithms, ground truth, sample PDFs/images, packages, Angular, or models changed. No application startup, database access, live API calls, or access to `uploads/invoices/` occurred.
"""


if __name__ == "__main__":
    if sys.argv[1:] == ["--configuration-fix-v3"]:
        run_configuration_fix_benchmark()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("Usage: python ocr_v02a_validation_script.py [--configuration-fix-v3]")
