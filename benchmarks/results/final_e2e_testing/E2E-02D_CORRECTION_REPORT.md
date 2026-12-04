# E2E-02D Missing Extraction Error Correction

**Verdict: PASS — isolated correction verified; live behavior remains untested.**

## Root cause and correction

In [`get_invoice_result_services`](../../../app/services/invoice_service.py), the branch for an existing invoice without extracted data referenced undefined `status.HTTP_404_BAD_REQUEST`. Before correction, the new isolated HTTP regression returned 500 rather than 404. The branch now uses `status.HTTP_404_NOT_FOUND`, appropriate because the requested extraction result is unavailable. The existing message is preserved:

```json
{"detail": "Invoice extraction result not found. Please process the invoice first."}
```

The separate nonexistent-invoice branch remains 404 with `Invoice not found.`; successful responses and authentication code are unchanged. The new test verifies that neither processing nor extraction persistence is called. No automatic processing or data creation was added.

The existing [review component](../../../../invoice-ai-frontend/src/app/invoice-review/components/invoice-review-page/invoice-review-page.component.ts) already distinguishes the exact missing-invoice detail from other 404s; other 404s display its extraction-not-found guidance. The [shared error handler](../../../../invoice-ai-frontend/src/app/core/services/error-handling.service.ts) provides that guidance for 404. No frontend changes were necessary.

## Backend shutdown and isolation

Before editing, port 8000 had zero listeners; no matching Uvicorn reload process was found, and the previous backend supervisor, worker and launcher PIDs were absent. This was checked again after testing with the same result. The backend was not started or restarted and **remains stopped**. The previously approved shutdown and startup schema-creation risk are documented in [E2E-02C](E2E-02C_CORRECTION_REPORT.md). [E2E-02B](E2E-02B_LIVE_TEST_REPORT.md) was also reviewed; no credential-containing attachment or session log was reread.

Tests use the existing virtual environment, a temporary process-level `DATABASE_URL=sqlite://` override, mocked repositories and an isolated FastAPI router application. `app.main` is not imported. SQLAlchemy `Engine.connect` and `Engine.raw_connection` are patched to raise if called. The test signing key is synthetic; no production credential, PostgreSQL connection or `.env` modification is required.

## Regression results

| Check | Result | Failures / skips |
|---|---:|---:|
| Before correction: new missing-extraction HTTP test | 0 passed, 1 failed; actual 500, expected 404 | 1 / 0 |
| After correction: invoice-result suite | 10 passed | 0 / 0 |
| After correction: existing invoice-review suite | 9 passed | 0 / 0 |
| Combined backend suites | 19 passed | 0 / 0 |
| Python in-memory compilation, both modified files | Passed | 0 |
| Pylance file syntax checks, both modified files | No syntax errors | 0 |
| Scoped Git `diff --check` | Passed | 0 |

The result suite covers the new missing-extraction error and message, missing invoice 404, successful processed result, authentication requirements, valid authenticated access, and an unexpected failure remaining 500. No frontend code was modified, so frontend tests, TypeScript compilation and build were not rerun. E2E-02C's earlier results remain separate evidence, not a live verification.

### Commands

From the backend root, the initial reproduction used the same guarded runner below with the `suite` line replaced by:

```python
suite=unittest.defaultTestLoader.loadTestsFromName('test_invoice_result.InvoiceResultHttpTests.test_existing_invoice_without_extraction_returns_not_found')
```

The final regression command was:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:DATABASE_URL='sqlite://'
$env:JWT_SECRET_KEY='isolated-test-key-not-a-real-credential'
@'
import sys,unittest
from unittest.mock import patch
from sqlalchemy.engine import Engine
sys.path.insert(0,'tests')
with patch.object(Engine,'connect',side_effect=AssertionError('Database access forbidden')), patch.object(Engine,'raw_connection',side_effect=AssertionError('Database access forbidden')):
 suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromName(name) for name in ('test_invoice_result','test_invoice_review')])
 result=unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())
'@ | & '.\venv\Scripts\python.exe' -
```

Compilation and diff validation:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
@'
from pathlib import Path
for p in (Path('app/services/invoice_service.py'),Path('tests/test_invoice_result.py')):
 compile(p.read_bytes(),str(p),'exec')
 print(str(p)+': compilation PASS')
'@ | & '.\venv\Scripts\python.exe' -
git --no-pager diff --check -- app\services\invoice_service.py tests\test_invoice_result.py
```

## Modified files and remaining verification

- [invoice_service.py](../../../app/services/invoice_service.py): one status constant in the missing-extraction branch. The separate E2E-02C missing-invoice change was already present and was preserved.
- [test_invoice_result.py](../../../tests/test_invoice_result.py): one focused test added to the existing isolated tests. E2E-02C test changes were preserved.
- This report. No previous research evidence or frontend file was modified.

No live application test, database access, backend startup, invoice upload or processing, review, payment action, migration, schema change, OCR/parser/model change or package installation was performed. Invoice 83 and payment 12 were not accessed or changed; their current database states were not re-queried. After the owner's separate approval of a controlled backend restart, verify the corrected error paths and the remaining invoice workflow live; do not treat these isolated tests as passing E2E-02B scenarios.
