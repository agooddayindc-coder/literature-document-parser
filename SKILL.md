---
name: literature-document-parser
description: Reconstruct a scholarly PDF into a source-located paper model (title, authors, abstract, section tree, paragraphs, tables with merged cells, figures, numbered equations, references, running heads, footnotes). Use when a task needs faithful PDF text, multi-column reading order, table or equation structure, or page-level evidence for literature reading, extraction, translation or QA. 论文 PDF 解析、多栏阅读顺序、表格结构、公式编号、参考文献定位。
---

# Literature PDF → source-located paper model

Turn one real scholarly PDF into a structured, editable model in which every
paragraph, heading, table, figure, equation and reference points back to a page
and a bounding box. The pipeline reads the actual file; it never assumes content
from a file name or a topic label.

Two rules govern everything below:

1. **Geometry decides layout, the text layer decides characters.** Reading order,
   column count, header/footer bands and table grids come from coordinates and
   typography, not from the order glyphs happen to sit in the file.
2. **What cannot be determined is reported, not smoothed over.** Every run ends
   with a machine-checkable self-report that names unassigned lines, missing
   structure and unresolved glyphs.

## Quick start

```sh
# 1. Parse the actual PDF (case.json is optional; it preserves case_id and shapes result.json)
python3 /skills/weekly-skill/scripts/build_paper.py /input/paper.pdf /app/output \
        --case-json /input/case.json

# 2. Read the self-check, then repair what it flags
cat /app/output/verification.json

# 3. Re-assemble after manual edits, without re-parsing
python3 /skills/weekly-skill/scripts/assemble_result.py /input/case.json \
        /app/output/paper.json /app/output/result.json

# 4. Structural check of the contract (exit 0 pass, 1 manual review, 2 mismatch)
python3 /skills/weekly-skill/scripts/check_contract.py /input/case.json /app/output/result.json
```

Optional flags: `--pages 1-12,15` limits the run, `--table-mode off` skips table
detection, `--max-tables 6` raises the per-page cap. The command prints one JSON
summary (status, counts, seconds, warnings) and exits `0` on pass/warn, `3` when
the self-check fails, `2` when the PDF cannot be read at all.

## What one run produces

| File | Content | Evidence |
| --- | --- | --- |
| `paper.json` | Full model: document metadata, section tree, paragraphs, tables, figures, equations, references, footnotes, marginalia, coverage, warnings | Every item carries `page` and `bbox`; table cells carry their own box |
| `paper.md` | Human-readable rendering with headings, paragraphs, HTML tables and reference list | Heading comments carry page numbers |
| `paper.txt` | Body text only, in reading order, headers/footers/footnotes removed | For downstream reading, translation or QA |
| `verification.json` | 12 structural checks with `pass`/`warn`/`fail` and a detail string | Machine-checkable, see below |
| `result.json` | The case's `output_contract` filled from the model (only with `--case-json`) | Keeps `case_id` type, adds sources, status, uncertainties, change records |

`paper.json` schema (abridged):

```json
{
  "source": {"name": "...", "sha256": "...", "page_count": 12, "pages_processed": [1, 12]},
  "document": {"title": {"text": "...", "page": 1, "bbox": [...]},
               "authors": [...], "affiliations": [...],
               "abstract": {"text": "...", "page": 1, "bbox": [...]}, "keywords": [], "doi": null},
  "sections": [{"id": "s0001", "level": 1, "title": "2 Methods", "page": 3, "bbox": [...],
                "paragraphs": [{"text": "...", "page": 3, "bbox": [...], "line_ids": ["l0042"]}],
                "children": []}],
  "tables": [{"id": "p5-t1", "page": 5, "bbox": [...], "n_rows": 4, "n_cols": 4,
              "rows": [["Group", "", "Condition", "Value"]],
              "cells": [{"row": 0, "col": 1, "rowspan": 1, "colspan": 2, "text": "Condition", "bbox": [...]}],
              "caption": "Table 1: ...", "html": "<table>...", "markdown": "| ... |"}],
  "figures": [{"id": "p2-f1", "page": 2, "kind": "image|vector", "bbox": [...], "caption": "...", "label": "Figure 1"}],
  "equations": [{"id": "e001", "number": "1", "page": 4, "bbox": [...], "text": "...",
                 "symbols": ["α", "β"], "unresolved_glyphs": [], "symbol_status": "text_layer"}],
  "references": [{"id": "r001", "index": 1, "text": "...", "year": 2021, "doi": "...", "page": 11, "bbox": [...]}],
  "marginalia": {"running_heads": [], "running_footers": [], "page_numbers": []},
  "footnotes": [{"page": 1, "text": "...", "marker": "1", "bbox": [...]}],
  "coverage": {"extracted_lines": 812, "accounted_lines": 812, "unaccounted_lines": 0, "...": "..."},
  "verification": {"status": "pass", "passed": 12, "warned": 0, "failed": 0, "checks": []}
}
```

## How the four requirements are met

**提得全 — nothing dropped, nothing extra.** Words are rebuilt from glyphs with a
size-relative gap, so tightly tracked journals and LaTeX spacing both keep their
spaces. Lines are allowed to be split by a hyphen at the line end and are joined
again, while a hyphen inside a compound is kept. Running heads, page numbers and
footnotes are detected from their band, their repetition across pages and the
rule above them, then moved to `marginalia` / `footnotes` instead of the body.
Coverage is counted in lines and in characters, not asserted.

**排得对 — one reader path.** A two-dimensional occupancy map finds vertical
gutters; single-column, two-column, three-column and mixed pages are supported.
Rows are built first, and a row becomes full-width only when its words actually
run across a gutter, so a centred title does not get shredded into columns while
a body row never merges its two columns. Full-width elements (tables, figures,
spanning headings) cut the page into bands; inside a band the order is column by
column, top to bottom. Paragraphs that continue on the next page are joined when
the first ends without sentence punctuation and the second starts lowercase.

**拆得清 — structure that can be processed.** Headings become a level tree from
numbering depth, font size and typography; captions are attached to the nearest
figure or table in the same column; numbered equations keep their number, their
Greek letters, their superscripts/subscripts (recorded in `sup_sub`) and the
glyphs the font cannot map (`unresolved_glyphs`); references are split into
entries with year and DOI when present. Tables are recovered two ways: ruled
tables keep every cell box and derive `rowspan`/`colspan` from it, booktabs tables
(rules but no vertical lines) are rebuilt from rule-bounded text geometry, with
merged header cells inferred only when the text is centred over the span. Tables
that continue on the next page are merged when the header row matches.

**核得回 — evidence per item.** Every element has `page` and `bbox`; paragraphs
also keep `line_ids`. `verification.json` re-derives the guarantees:

| Check | Proves |
| --- | --- |
| `line_accounting` | every extracted line is assigned exactly once (body, table, margin, note) |
| `character_coverage` | non-space characters retained after dehyphenation and cell merging |
| `reading_order` | paragraph order is strictly increasing across the document |
| `locators` / `section_locators` | every table, figure, equation, reference and heading has page + bbox |
| `table_integrity` | grid dimensions agree with cells and every cell box sits inside the table box |
| `margin_separation` | no running head or page number string re-appears inside a body paragraph |
| `encoding` | no U+FFFD replacement characters |
| `page_coverage` | the requested page range was actually processed |
| `structure` | title, abstract, sections and references were recognised |
| `caption_links` | figures and tables are linked to a caption |
| `page_errors` | no page failed layout analysis |

A run that fails a check is not a successful run. Report the failure and the
pages involved; do not present the model as verified.

## Budget ladder (900 s per case, shared with everything else)

| Time left | Do this |
| --- | --- |
| > 6 min | Full run, then inspect every `warn`, then fill the contract |
| 3–6 min | Full run on the pages the case needs (`--pages`), assemble, inspect warnings |
| 1–3 min | `--pages` on the key pages, `--table-mode off`, assemble a partial result with `coverage.unprocessed_pages` |
| < 1 min | Write `result.json` with `status: partial`, the pages actually read, and the reason; never invent content |

Long documents: parse 1–4 pages first to confirm the engine and the contract
fields, then extend in ranges. Each invocation writes its own artifacts; a rerun
never overwrites an unrelated `result.json` at the output root.

## Exception handling

| Input | Behaviour |
| --- | --- |
| Encrypted / password PDF | `pdfplumber` raises; the CLI exits 2 and names the reason. Report it; do not guess content |
| Scanned page, no text layer | `sparse: true`, page kept in `warnings`; bodies stay empty rather than filled. Use an environment OCR tool and label the output as OCR, or mark the page unreadable |
| Rotated page | Text is read in displayed coordinates; `page_diagnostics[].rotation` records it |
| Garbled font (no Unicode map) | Characters appear as `(cid:N)`; the equation is marked `partially_unresolved` and a warning names it |
| Broken / zero-page PDF | Exit 2 with the exception type |
| Page layout exception | That page is recorded with `error`, later pages continue, `page_errors` fails |

## Review checklist before declaring a case done

1. `verification.status` is `pass` (or every `warn` is explained in `uncertainties`).
2. `document.title` and `document.abstract` are present; if not, say so.
3. Spot-check one paragraph per page against the PDF page image; check a
   section boundary, a table header and an equation number.
4. For every table, confirm the header row and one merged cell.
5. For every `warn` in `verification.json`, either fix the model or record the
   limitation in the case result.
6. If the case contract has fields this model does not cover, fill them from the
   PDF and note them in `change_records`; never leave a field silently empty.

## Limits

- Reading order on irregular layouts (sidebars, text wrapped around figures,
  overlapping floats) is a geometric best effort and needs a page check.
- Merged table cells without vertical rules are inferred from centred text; a
  complex spanning header still needs visual confirmation.
- Equations keep characters and numbers; they are not converted to LaTeX, and a
  font without a Unicode map leaves `(cid:N)` glyphs to inspect.
- OCR is not bundled. If the image has no text layer and no OCR tool, the page is
  reported as unreadable rather than reconstructed.
- The scripts prove structure, not scientific meaning: no citation, claim or
  formula is validated.

## Files

| Path | Role |
| --- | --- |
| `scripts/build_paper.py` | CLI: parse → model → self-check → optional contract assembly |
| `scripts/papermodel.py` | Document reconstruction (pages, roles, blocks, sections, references) |
| `scripts/layout.py` | Columns, rows, reading order, typography, figure boxes |
| `scripts/tables.py` | Ruled and booktabs tables, spans, HTML/Markdown |
| `scripts/verify.py` | Structural invariants and coverage report |
| `scripts/assemble_result.py` | Maps the model onto a case `output_contract` |
| `scripts/check_contract.py` | Independent contract/type checker |
| `scripts/render_page.py` | Optional page or crop rendering (needs PyMuPDF) |
| `examples/demo.py` | Self-contained synthetic two-column example |
| `requirements.txt` | Pinned dependency range |

Source and issue tracker: <https://github.com/agooddayindc-coder/literature-document-parser>
