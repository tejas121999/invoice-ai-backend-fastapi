OCR-V02A synthetic source package
Extract into the FastAPI backend root, preserving folders. Do not overwrite existing files.
10 original digital PDFs (7 single-page, 3 two-page). All fictional and not payable.
Ground truth: benchmarks/ground_truth/ocr_v02a_source_ground_truth.json. This standalone schema must be mapped to the existing benchmark_data.json schema without overwriting prior records. Amounts are decimal strings; dates ISO; null means genuinely absent.
For the agreed ten-document benchmark select source 01 and 03 (single page), 02 (two pages), then derive seven documents as specified in OCR-V02A. Other originals are optional reserves, not additional mandatory tests. Inherit source ground truth for full-document transformations. Do not crop away fields. Record source IDs and transformation parameters. No OCR has been executed.
