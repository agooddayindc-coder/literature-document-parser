# PDF Column Evidence 1.1.1

Public source for this submission: https://github.com/agooddayindc-coder/literature-document-parser/tree/main/pdf-column-evidence

Audit and reproducible local checks: [2026-12-04 audit](https://github.com/agooddayindc-coder/literature-document-parser/tree/main/audits/2026-12-04). Version 1.1.1 fixes crashes on pages with no body text and rejects unusable Poppler version probes. Local tests include synthetic two/three-column layouts and selected prose anchors from two real papers; they do not establish Agent-level improvement or an official score. Original PDF order already matches the selected real-paper anchors. Table cells, formulas, figure relationships and OCR still need the separate review described below.

Challenge: `product-arena-08-3027d350` (scientific PDF document parsing). This directory is the complete standalone submission; `GITHUB_URL.txt` points here and names `SKILL.md` as its entry point. Copy this directory's contents, including `GITHUB_URL.txt`, into the submission root when packaging. The repository root contains a separate earlier work.

Self-contained scientific PDF line extraction, one-to-three-column reading order with spanning-region bands, and a source audit. The Skill adapts its final answer to the actual task rather than imposing a benchmark schema. MIT-licensed original code; external libraries and input documents retain their own licenses.

## Dependencies and invocation

Python 3.9+ standard library plus **any one** extraction backend:

| Backend | Requirement | Notes |
| --- | --- | --- |
| `pymupdf` | `pymupdf` (legacy import `fitz`) | Preferred. Font spans, per-line direction, image boxes, rendering. Rechecked with 2.0 on Python 3.13.13. Intended range `>=1.24,<3`. |
| `pdfplumber` | `pdfplumber` (`>=0.11,<0.12`) | Word-based fallback; word boxes regrouped into lines. No font flags, no per-line direction. Tested with 0.11.9. |
| `poppler` | `pdftotext`, `pdfinfo` on PATH | Last resort; `pdftotext -bbox-layout` XML. Also needs `pdftoppm` for previews. Rechecked with 26.09.0. |

`--backend auto` (the default) tries them in that order and records every probe in `source.json`. `--backend pymupdf|pdfplumber|poppler` pins one and fails explicitly if it is unusable. `python scripts/pdf_flow.py probe` prints the environment report as JSON, including whether the platform tools `pdf-text-tool`, `pdf-render-tool` and `ocr-tool` are on PATH. If no backend is usable, the error lists each probe result instead of guessing.

`requirements.txt` declares a compatible range for `pdfplumber`; its transitive dependencies may include compiled wheels. PyMuPDF and Poppler are optional alternatives and are not installed implicitly. An executable found on PATH may still be unusable — the reader probes its version and fails explicitly.

- `jsonschema` is optional: with it, a case that supplies a JSON Schema is validated fully; without it, the checker verifies the schema's `required` keys and declared top-level types and reports `JSON_Schema_validation_unavailable` as a **warning**, not a failure. No external schema references are fetched.
- OCR is not bundled. Use only available runtime OCR as described in SKILL.md; inability to OCR remains explicit.

No setup script, credential, network endpoint or personal directory is required. `SKILL.md` is the Agent entry point. Scripts run with absolute paths or from any working directory. `--help` lists arguments. Exit 0 means a command produced its stated output; extraction may still be partial or need review. Exit 2 means a mechanical check or command failed. The final case status is a separate Agent judgment.

## Minimum runnable example (synthetic, not an official answer)

`examples/make_example.py` writes the input PDF by hand, so the example needs no PDF library at all. The expected marker order is specified in the generator, not read back from the parser.

```sh
python examples/make_example.py --out /app/work/column-example
python scripts/pdf_flow.py extract --pdf /app/work/column-example/example.pdf --out /app/output/column-example
python scripts/pdf_flow.py audit --pdf /app/work/column-example/example.pdf --out /app/output/column-example
python scripts/pdf_flow.py render --pdf /app/work/column-example/example.pdf --out /app/output/column-example/previews --pages 1 --layout /app/output/column-example/parsed.json
```

Illustrative summary (actual timings depend on environment): `{"status":"extracted_needs_review","pages":1,"total_pages":1}`. All 34 markers come back in the specified order: `TITLE`, the eight left markers, the eight right markers, `SPAN`, then the lower pair of columns. Inspect `source.json`, `parsed.json`, `reading.md`, `audit.json`, clean `page-0001.png` and order overlay. This example is an interface demonstration, not the case's `/app/output/result.json`.

## Output interpretation

- `source.json`: SHA-256 and backend/version; the environment probe; original physical page inventory; line ID, text, bbox and available font spans; extraction errors. Do not edit it to hide defects.
- `parsed.json`: full line permutation split into body and peripheral candidates, every detected gutter (`gutters`, with a single-gutter `gutter` kept for compatibility), the ordering method, candidate structural roles, review flags. All layout roles are provisional. The algorithm does not reconstruct table cells or infer science.
- `reading.md`: plain readable derived view with line IDs and boxes. Markdown metacharacters remain original; use source JSON for literal text.
- `audit.json`: evidence coverage against a fresh extraction of the original PDF. A different extraction engine can have different glyph mapping; identical engine output is not visual truth.
- `failure.json`: last failed command, if any. A successful later retry does not erase the historical failure; check current JSON status and timestamps rather than assuming presence of this history means current failure.
- `delivery-check.json`: only the explicitly listed mechanical checks; no scientific validity certification.

`method` is one of `single-column-or-unresolved`, `two-column-spanning-bands`, `three-column-spanning-bands`, `multi-column-spanning-bands`, or `table-row-order`. The last one means a table caption or continuation marker plus dense short rows were found: rows are kept in reading order because column-major order would group cells by column and break row associations.

Default extraction cap is 300 pages/180 seconds. Outputs are checkpointed page by page using atomic replacements. `--resume` preserves completed extraction; layout is recomputed. It does not resume an unfinished page. A resume that already holds every page stays `extracted_needs_review`; it does not fall back to `partial`. Retrying after source changes requires a new output directory. Avoid concurrent commands writing to the same output directory. When resources are limited, parse within budget and report exact missing pages instead of claiming completeness. `audit` refuses to certify an empty inventory (`no_pages_checked`).

## Maintenance and limits

Track version, backend version and input hash with every run. Regression tests and measured evidence are in the development workspace, separate from this minimal submission. Contributions should add a reproducible failing layout before extending heuristics.

Gutter detection is an interpretable geometric heuristic, not a learned probability. It can fail on short columns, sidebars, text wrapped around figures, overlapping marginalia, tables whose cells imitate prose columns, vertical scripts, right-to-left reading, and pathological font mappings; each of those needs visual/manual handling. Three or more columns are ordered and flagged, but the boundaries and any short column must be checked on the rendered page. Image-only documents need OCR. Do not claim universal parsing or fair Agent-level improvement from tool-level tests.
