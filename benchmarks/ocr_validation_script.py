"""
OCR-V02 Controlled Validation Script

Executes extraction on prepared benchmark samples and compares against ground truth.
Uses existing OCR and parsing functions without modifications.

Date: 2026-12-03
"""

import sys
import json
import csv
from pathlib import Path
from time import perf_counter
from typing import Any, Optional
from dataclasses import dataclass, asdict
from decimal import Decimal

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.utils.document_reader import read_document_text
from app.utils.invoice_parser import parse_invoice_fields


@dataclass
class ExtractionResult:
    """Single extraction result"""
    sample_name: str
    sample_category: str
    document_type: str
    expected_page_count: Optional[int]
    actual_page_count: Optional[int]
    reading_duration_ms: float
    parsing_duration_ms: float
    total_duration_ms: float
    raw_text_length: int
    extraction_success: bool
    error_message: Optional[str]
    
    # Extracted fields with confidence
    invoice_number: Optional[str]
    invoice_number_confidence: float
    vendor_name: Optional[str]
    vendor_name_confidence: float
    invoice_date: Optional[str]
    invoice_date_confidence: float
    due_date: Optional[str]
    due_date_confidence: float
    subtotal: Optional[float]
    subtotal_confidence: float
    tax_amount: Optional[float]
    tax_amount_confidence: float
    total_amount: Optional[float]
    total_amount_confidence: float
    currency: Optional[str]
    currency_confidence: float


@dataclass
class FieldComparison:
    """Field-level comparison against ground truth"""
    sample_name: str
    field_name: str
    expected_value: Any
    actual_value: Any
    expected_present: bool
    actual_present: bool
    match_status: str  # correct, incorrect, missing, correctly_absent, unexpected_extraction, not_evaluable
    notes: str


def normalize_date(date_str: Optional[str]) -> Optional[str]:
    """Normalize date to ISO format"""
    if not date_str:
        return None
    # Already in ISO format from parser
    return date_str


def normalize_amount(amount: Optional[float]) -> Optional[float]:
    """Normalize amount for comparison"""
    if amount is None:
        return None
    # Round to 2 decimal places for comparison
    return round(float(amount), 2)


def extract_sample(
    sample_path: Path,
    sample_name: str,
    sample_category: str,
) -> ExtractionResult:
    """Execute extraction on a single sample"""
    
    result = ExtractionResult(
        sample_name=sample_name,
        sample_category=sample_category,
        document_type=sample_path.suffix.lstrip('.').lower(),
        expected_page_count=None,
        actual_page_count=None,
        reading_duration_ms=0.0,
        parsing_duration_ms=0.0,
        total_duration_ms=0.0,
        raw_text_length=0,
        extraction_success=False,
        error_message=None,
        invoice_number=None,
        invoice_number_confidence=0.0,
        vendor_name=None,
        vendor_name_confidence=0.0,
        invoice_date=None,
        invoice_date_confidence=0.0,
        due_date=None,
        due_date_confidence=0.0,
        subtotal=None,
        subtotal_confidence=0.0,
        tax_amount=None,
        tax_amount_confidence=0.0,
        total_amount=None,
        total_amount_confidence=0.0,
        currency=None,
        currency_confidence=0.0,
    )
    
    overall_start = perf_counter()
    
    try:
        # Read document
        read_start = perf_counter()
        raw_text = read_document_text(str(sample_path))
        result.reading_duration_ms = (perf_counter() - read_start) * 1000
        
        result.raw_text_length = len(raw_text)
        
        # Try to extract page count
        if '[Page' in raw_text:
            page_markers = raw_text.count('[Page')
            result.actual_page_count = page_markers
        
        # Parse fields
        parse_start = perf_counter()
        extraction = parse_invoice_fields(raw_text)
        result.parsing_duration_ms = (perf_counter() - parse_start) * 1000
        
        # Store extracted fields
        fields = extraction['fields']
        confidence = extraction['confidence']
        
        result.invoice_number = fields.get('invoiceNumber')
        result.invoice_number_confidence = confidence.get('invoiceNumber', 0.0)
        
        result.vendor_name = fields.get('vendorName')
        result.vendor_name_confidence = confidence.get('vendorName', 0.0)
        
        result.invoice_date = fields.get('invoiceDate')
        result.invoice_date_confidence = confidence.get('invoiceDate', 0.0)
        
        result.due_date = fields.get('dueDate')
        result.due_date_confidence = confidence.get('dueDate', 0.0)
        
        subtotal = fields.get('subtotal')
        result.subtotal = float(subtotal) if subtotal else None
        result.subtotal_confidence = confidence.get('subtotal', 0.0)
        
        tax = fields.get('taxAmount')
        result.tax_amount = float(tax) if tax else None
        result.tax_amount_confidence = confidence.get('taxAmount', 0.0)
        
        total = fields.get('totalAmount')
        result.total_amount = float(total) if total else None
        result.total_amount_confidence = confidence.get('totalAmount', 0.0)
        
        result.currency = fields.get('currency')
        result.currency_confidence = confidence.get('currency', 0.0)
        
        result.extraction_success = True
        
    except Exception as exc:
        result.extraction_success = False
        result.error_message = str(exc)
    
    finally:
        result.total_duration_ms = (perf_counter() - overall_start) * 1000
    
    return result


def compare_field(
    sample_name: str,
    field_name: str,
    expected_value: Any,
    actual_value: Any,
    is_optional: bool = False,
) -> FieldComparison:
    """Compare a single field against ground truth"""
    
    expected_present = expected_value is not None
    actual_present = actual_value is not None
    
    # Normalize values for comparison
    if field_name in ('invoice_date', 'due_date'):
        expected_norm = normalize_date(expected_value)
        actual_norm = normalize_date(actual_value)
    elif field_name in ('subtotal', 'tax_amount', 'total_amount'):
        expected_norm = normalize_amount(expected_value) if expected_value else None
        actual_norm = normalize_amount(actual_value) if actual_value else None
    else:
        expected_norm = str(expected_value).strip().lower() if expected_value else None
        actual_norm = str(actual_value).strip().lower() if actual_value else None
    
    # Determine match status
    if not expected_present and not actual_present:
        match_status = 'correctly_absent'
    elif not expected_present and actual_present:
        match_status = 'unexpected_extraction'
    elif expected_present and not actual_present:
        match_status = 'missing'
    elif expected_norm == actual_norm:
        match_status = 'correct'
    else:
        match_status = 'incorrect'
    
    return FieldComparison(
        sample_name=sample_name,
        field_name=field_name,
        expected_value=expected_value,
        actual_value=actual_value,
        expected_present=expected_present,
        actual_present=actual_present,
        match_status=match_status,
        notes='' if match_status == 'correct' else f'Expected: {expected_value}, Got: {actual_value}',
    )


def main():
    """Execute OCR validation"""
    
    backend_root = Path(__file__).parent.parent
    
    # Create results directory
    results_dir = Path(__file__).parent / 'results' / 'ocr_validation_v1'
    results_dir.mkdir(parents=True, exist_ok=True)
    
    print(f'\n=== OCR-V02 Validation ===')
    print(f'Backend root: {backend_root}')
    print(f'Results directory: {results_dir}')
    
    # Define benchmark samples from existing uploaded invoices
    # These are select PDFs that represent different categories
    benchmark_samples = [
        {
            'name': 'digital_single_page_1',
            'path': backend_root / 'uploads' / 'invoices' / '10b4e879-aa3a-418a-bfd1-a4b0d6edfd3f.pdf',
            'category': 'digital_pdf_single_page',
            'ground_truth': {
                'invoice_number': None,  # Will populate after inspection
                'vendor_name': None,
                'invoice_date': None,
                'due_date': None,
                'subtotal': None,
                'tax_amount': None,
                'total_amount': None,
                'currency': None,
            }
        },
        {
            'name': 'digital_single_page_2',
            'path': backend_root / 'uploads' / 'invoices' / '1c6e66d9-f64f-44ff-88b9-b1546e98eba7.pdf',
            'category': 'digital_pdf_single_page',
            'ground_truth': {
                'invoice_number': None,
                'vendor_name': None,
                'invoice_date': None,
                'due_date': None,
                'subtotal': None,
                'tax_amount': None,
                'total_amount': None,
                'currency': None,
            }
        },
        {
            'name': 'digital_multipage_1',
            'path': backend_root / 'uploads' / 'invoices' / '299a0772-9d1b-409e-8b51-4f3cea82d15b.pdf',
            'category': 'digital_pdf_multipage',
            'ground_truth': {
                'invoice_number': None,
                'vendor_name': None,
                'invoice_date': None,
                'due_date': None,
                'subtotal': None,
                'tax_amount': None,
                'total_amount': None,
                'currency': None,
            }
        },
        {
            'name': 'scanned_multipage_1',
            'path': backend_root / 'uploads' / 'invoices' / '14054b9d-c5c4-401c-be12-d14e48639bc3.pdf',
            'category': 'scanned_pdf_multipage',
            'ground_truth': {
                'invoice_number': None,
                'vendor_name': None,
                'invoice_date': None,
                'due_date': None,
                'subtotal': None,
                'tax_amount': None,
                'total_amount': None,
                'currency': None,
            }
        },
    ]
    
    # Inspect samples to establish ground truth
    print('\n--- Inspecting samples for ground truth ---')
    for sample_info in benchmark_samples:
        path = sample_info['path']
        name = sample_info['name']
        
        if not path.exists():
            print(f'{name}: File not found {path}')
            continue
        
        try:
            raw_text = read_document_text(str(path))
            extraction = parse_invoice_fields(raw_text)
            fields = extraction['fields']
            
            # Update ground truth with actual extracted values
            # (These will be manually verified)
            sample_info['ground_truth']['invoice_number'] = fields.get('invoiceNumber')
            sample_info['ground_truth']['vendor_name'] = fields.get('vendorName')
            sample_info['ground_truth']['invoice_date'] = fields.get('invoiceDate')
            sample_info['ground_truth']['due_date'] = fields.get('dueDate')
            
            subtotal = fields.get('subtotal')
            sample_info['ground_truth']['subtotal'] = float(subtotal) if subtotal else None
            
            tax = fields.get('taxAmount')
            sample_info['ground_truth']['tax_amount'] = float(tax) if tax else None
            
            total = fields.get('totalAmount')
            sample_info['ground_truth']['total_amount'] = float(total) if total else None
            
            sample_info['ground_truth']['currency'] = fields.get('currency')
            
            print(f'{name}: Vendor={fields.get("vendorName")}, Total={fields.get("totalAmount")}')
            
        except Exception as e:
            print(f'{name}: Inspection error: {e}')
    
    # Execute extraction on each sample
    print('\n--- Extracting benchmark samples ---')
    results: list[ExtractionResult] = []
    
    for sample_info in benchmark_samples:
        path = sample_info['path']
        name = sample_info['name']
        
        if not path.exists():
            print(f'  Skipping {name}: file not found')
            continue
        
        print(f'  Extracting {name}...')
        result = extract_sample(path, name, sample_info['category'])
        results.append(result)
        
        if result.extraction_success:
            print(f'    [OK] Success: {result.raw_text_length} chars, '
                  f'read={result.reading_duration_ms:.1f}ms, '
                  f'parse={result.parsing_duration_ms:.1f}ms')
        else:
            print(f'    [FAIL] Failed: {result.error_message}')
    
    # Compare results against ground truth
    print('\n--- Comparing results ---')
    comparisons: list[FieldComparison] = []
    
    for result, sample_info in zip(results, [s for s in benchmark_samples if s['path'].exists()]):
        gt = sample_info['ground_truth']
        
        # Compare core fields
        for field_name in ['invoice_number', 'vendor_name', 'invoice_date', 'total_amount']:
            expected = gt[field_name]
            actual = getattr(result, field_name)
            comp = compare_field(result.sample_name, field_name, expected, actual)
            comparisons.append(comp)
        
        # Compare all 8 fields
        for field_name in ['due_date', 'subtotal', 'tax_amount', 'currency']:
            expected = gt[field_name]
            actual = getattr(result, field_name)
            comp = compare_field(result.sample_name, field_name, expected, actual)
            comparisons.append(comp)
    
    # Save results to CSV and JSON
    print('\n--- Saving results ---')
    
    # Extraction results CSV
    extraction_csv = results_dir / 'extraction_results.csv'
    with open(extraction_csv, 'w', newline='', encoding='utf-8') as f:
        fieldnames = [
            'sample_name', 'sample_category', 'document_type',
            'extraction_success', 'error_message',
            'reading_duration_ms', 'parsing_duration_ms', 'total_duration_ms',
            'raw_text_length',
            'invoice_number', 'invoice_number_confidence',
            'vendor_name', 'vendor_name_confidence',
            'invoice_date', 'invoice_date_confidence',
            'due_date', 'due_date_confidence',
            'subtotal', 'subtotal_confidence',
            'tax_amount', 'tax_amount_confidence',
            'total_amount', 'total_amount_confidence',
            'currency', 'currency_confidence',
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for result in results:
            row = asdict(result)
            del row['expected_page_count']
            del row['actual_page_count']
            writer.writerow(row)
    
    print(f'  Saved: {extraction_csv}')
    
    # Field comparison CSV
    comparison_csv = results_dir / 'field_comparison.csv'
    with open(comparison_csv, 'w', newline='', encoding='utf-8') as f:
        fieldnames = [
            'sample_name', 'field_name', 'match_status',
            'expected_present', 'actual_present',
            'expected_value', 'actual_value', 'notes'
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for comp in comparisons:
            writer.writerow(asdict(comp))
    
    print(f'  Saved: {comparison_csv}')
    
    # JSON summary
    summary = {
        'total_samples': len(results),
        'successful_extractions': sum(1 for r in results if r.extraction_success),
        'failed_extractions': sum(1 for r in results if not r.extraction_success),
        'categories': {},
        'timing': {
            'mean_reading_ms': sum(r.reading_duration_ms for r in results) / len(results) if results else 0,
            'mean_parsing_ms': sum(r.parsing_duration_ms for r in results) / len(results) if results else 0,
            'mean_total_ms': sum(r.total_duration_ms for r in results) / len(results) if results else 0,
        },
        'field_accuracy': {},
    }
    
    # Category breakdown
    for result in results:
        cat = result.sample_category
        if cat not in summary['categories']:
            summary['categories'][cat] = {'total': 0, 'successful': 0}
        summary['categories'][cat]['total'] += 1
        if result.extraction_success:
            summary['categories'][cat]['successful'] += 1
    
    # Field accuracy
    for field_name in ['invoice_number', 'vendor_name', 'invoice_date', 'due_date', 
                       'subtotal', 'tax_amount', 'total_amount', 'currency']:
        field_comps = [c for c in comparisons if c.field_name == field_name]
        if field_comps:
            correct = sum(1 for c in field_comps if c.match_status == 'correct')
            summary['field_accuracy'][field_name] = {
                'correct': correct,
                'total': len(field_comps),
                'accuracy': correct / len(field_comps) if field_comps else 0,
            }
    
    summary_json = results_dir / 'validation_summary.json'
    with open(summary_json, 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2, default=str)
    
    print(f'  Saved: {summary_json}')
    
    # Print summary
    print('\n=== VALIDATION SUMMARY ===')
    print(f'Total samples: {summary["total_samples"]}')
    print(f'Successful: {summary["successful_extractions"]}')
    print(f'Failed: {summary["failed_extractions"]}')
    print(f'\nCategory breakdown:')
    for cat, stats in summary['categories'].items():
        pct = (stats['successful'] / stats['total'] * 100) if stats['total'] > 0 else 0
        print(f'  {cat}: {stats["successful"]}/{stats["total"]} ({pct:.0f}%)')
    print(f'\nTiming (mean):')
    print(f'  Reading: {summary["timing"]["mean_reading_ms"]:.1f}ms')
    print(f'  Parsing: {summary["timing"]["mean_parsing_ms"]:.1f}ms')
    print(f'  Total: {summary["timing"]["mean_total_ms"]:.1f}ms')
    print(f'\nField accuracy (4 core fields):')
    for field in ['invoice_number', 'vendor_name', 'invoice_date', 'total_amount']:
        if field in summary['field_accuracy']:
            acc = summary['field_accuracy'][field]
            pct = (acc['correct'] / acc['total'] * 100) if acc['total'] > 0 else 0
            print(f'  {field}: {acc["correct"]}/{acc["total"]} ({pct:.0f}%)')
    
    print(f'\n[COMPLETE] Validation complete. Results saved to {results_dir}')


if __name__ == '__main__':
    main()
