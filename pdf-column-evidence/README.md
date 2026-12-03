# PDF Column Evidence 1.0.0

Public source for this submission: https://github.com/agooddayindc-coder/literature-document-parser/tree/main/pdf-column-evidence

Challenge: `product-arena-08-3027d350` (scientific PDF document parsing). This directory is the complete standalone submission; `GITHUB_URL.txt` points here and names `SKILL.md` as its entry point. Copy this directory's contents, including `GITHUB_URL.txt`, into the submission root when packaging. The repository root contains a separate earlier work.

Self-contained scientific PDF line extraction, two-column/spanning-region order and source audit. The Skill adapts its final answer to the actual task rather than imposing a benchmark schema. MIT-licensed original code; external libraries and input documents retain their own licenses.

## Dependencies and invocation

Python 3.9+ standard library plus one extraction backend:

- Preferred: PyMuPDF (`pymupdf`, legacy import `fitz`). Development environment: PyMuPDF 2.0 / Python 3.13.13. Uses documented `Page.get_text('dict')`, spans, bbox, `get_pixmap`; intended compatibility >=1.24, <3, only the versions listed in the validation report were actually tested. Optional install when permitted: `python -m pip install 'PyMuPDF>=1.24,<3'`. Source: https://pymupdf.readthedocs.io/en/latest/app1.html . PyMuPDF has its own AGPL/commercial licensing.
- Fallback: Poppler `pdftotext -bbox-layout` + `pdfinfo` on PATH, tested with Poppler 26.09.0. Poppler `pdftoppm` can render. Source: https://poppler.freedesktop.org/ . Fallback preserves word boxes grouped as lines but synthesizes interword spaces, lacks font spans/image detection and cannot guarantee exact original whitespace. Windows executable names are automatically resolved. On Debian, when installation is authorized, package `poppler-utils` provides these binaries. An executable found on PATH may still be unusable; the reader probes its version and fails explicitly if that probe fails. Prefer the declared runtime binaries over an unrelated TeX installation's wrappers.
- `jsonschema` is needed only for validating a case that supplies a JSON Schema. Optional install: `python -m pip install 'jsonschema>=4,<5'`. No external schema references are fetched. Descriptive contracts require Agent review.
- OCR is not bundled. Use only available runtime OCR as described in SKILL.md; inability to OCR remains explicit.

No setup script, credential, network endpoint or personal directory is required. `SKILL.md` is the Agent entry point. Scripts run with absolute paths or from any working directory. `--help` lists arguments. Exit 0 means a command produced its stated output; extraction may still be partial or need review. Exit 2 means a mechanical check or command failed. The final case status is a separate Agent judgment.

## Minimum runnable example (synthetic, not an official answer)

The generator uses PyMuPDF solely to produce a small input PDF and independent expected marker sequence. It does not contain a formal test answer.

```sh
python examples/make_example.py --out /app/work/column-example
python scripts/pdf_flow.py extract --pdf /app/work/column-example/example.pdf --out /app/output/column-example
python scripts/pdf_flow.py audit --pdf /app/work/column-example/example.pdf --out /app/output/column-example
python scripts/pdf_flow.py render --pdf /app/work/column-example/example.pdf --out /app/output/column-example/previews --pages 1 --layout /app/output/column-example/parsed.json
```

Illustrative summary (actual timings depend on environment): `{"status":"extracted_needs_review","pages":1,"total_pages":1}`. Inspect `source.json`, `parsed.json`, `reading.md`, `audit.json`, clean `page-0001.png` and order overlay. This example is an interface demonstration, not the case's `/app/output/result.json`.

## Output interpretation

- `source.json`: SHA-256 and backend/version; original physical page inventory; line ID, text, bbox and available font spans; extraction errors. Do not edit it to hide defects.
- `parsed.json`: full line permutation split into body and peripheral candidates, gutter choice, candidate structural roles, review flags. All layout roles are provisional. The algorithm does not reconstruct table cells or infer science.
- `reading.md`: plain readable derived view with line IDs and boxes. Markdown metacharacters remain original; use source JSON for literal text.
- `audit.json`: evidence coverage against a fresh extraction of the original PDF. A different extraction engine can have different glyph mapping; identical engine output is not visual truth.
- `failure.json`: last failed command, if any. A successful later retry does not erase the historical failure; check current JSON status and timestamps rather than assuming presence of this history means current failure.
- `delivery-check.json`: only the explicitly listed mechanical checks; no scientific validity certification.

Default extraction cap is 300 pages/180 seconds. Outputs are checkpointed page by page using atomic replacements. `--resume` preserves completed extraction; layout is recomputed. It does not resume an unfinished page. Retrying after source changes requires a new output directory. Avoid concurrent commands writing to the same output directory. When resources are limited, parse within budget and report exact missing pages instead of claiming completeness.

## Maintenance and limits

Track version, backend version and input hash with every run. Regression tests and measured evidence are in the development workspace, separate from this minimal submission. Contributions should add a reproducible failing layout before extending heuristics. Three columns, vertical scripts, right-to-left reading, overlapping marginalia, pathological font mappings, image-only documents and complex tables need explicit visual/manual handling. Do not claim universal parsing or fair Agent-level improvement from tool-level tests.
