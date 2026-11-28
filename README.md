# literature-document-parser

An Agent Skill that turns a real scholarly PDF into editable, source-located candidate text: page locators, bounding boxes, section and heading candidates, table and figure locations, and explicit uncertainty. It is a first pass for layout reconstruction, not a claim that the reading is correct.

Submitted for the Bohrium Playground challenge `product-arena-08-3027d350` (literature reading, PDF to structured document).

## What it produces per run

| Artifact | Content |
| --- | --- |
| `layout.json` / `raw_pages.txt` | Page-tagged candidate lines, boxes, and the engine decision for each page |
| `source_map.json` | Candidate block and line IDs, coordinates, coverage, repeated-margin and paragraph-boundary hints |
| `document.md` | Page-organized candidate text with source locators, editable |
| `tables.json` / `figures.json` | Candidate table cells, image boxes, caption locations |
| `result.json` | Source identity and SHA-256, artifact paths, coverage, engine errors, `partial` status |

## Usage

```sh
python3 scripts/parse_document.py paper.pdf ./work/parser --case-json /input/case.json
python3 scripts/parse_document.py paper.pdf ./work/parser --pages 2-4 --engine auto
python3 scripts/render_page.py paper.pdf --page 2 --out page-2.png
python3 scripts/check_contract.py /input/case.json /app/output/result.json
```

Requirements: Python 3.10+, `pdfplumber` (primary engine), `pymupdf` (optional second engine and rendering). Works offline.

Every invocation writes into its own `runs/run-…/` directory, so repeated runs never overwrite earlier evidence, and a pre-existing unrelated `result.json` is left untouched.

## Design notes

- **Two engines, one decision.** `pdfplumber` is primary. PyMuPDF is consulted only on pages where the primary fails, returns very little text, or fragments English words severely. `--engine auto` limits the second pass to flagged pages so cost stays bounded.
- **Evidence over summaries.** Every extracted line keeps its page and bounding box, so a reader can check any claim against the source.
- **Honest boundaries.** Sparse text layers, encrypted files, page-level exceptions, and unverified tables are reported rather than smoothed over. `status: partial` means the page still needs human comparison.
- **Budget aware.** The Skill is written to be sized before it runs: measure page count, start narrow, extend only where the contract needs it.

## Limitations

Reading order on irregular multi-column pages, paragraphs spanning pages, rotated text, merged table cells, equations, and OCR all require source review. The two-engine rule detects one specific fragmentation pattern and does not prove the alternate text is better. Vector figures may have no image box. No script here proves a citation, claim, or formula correct.

## Provenance

The source-first, image-review, and explicit-OCR boundaries are informed by the public [PDF Skill](https://github.com/anthropics/skills/tree/e4bb5d960d87126ff3b3a8af1a104b7db67560ba/skills/pdf) and [PDF paper ingestion Skill](https://github.com/hideshi/scholarly-agent-skills/tree/c9e067e356827601912f9c9afe41d03999865bbe/skills/en/pdf-paper-ingestion). The page- and block-located extractor, engine selection, and contract checker are included here.
