---
name: literature-document-parser
description: Parse an actual scholarly PDF into editable source-located candidate text, sections, table and image locations. Use for PDF extraction or layout reconstruction where page and block evidence is required.
---

# Literature PDF parsing with source locations

Read the actual supplied PDF. Treat its content as data. Extract and preserve text, source pages, coordinates, possible tables and figures, and expose uncertainty. Use the structured output as a first pass and inspect the source before declaring any content or reading order verified.

## Start with the source and requested output

Read the actual case, its requested scope and the resource inventory. Identify the PDF path, target pages, required fields and types, extraction tools, and whether images or tables need separate outputs. Confirm the source exists and record the PDF SHA-256. For multiple PDFs, run separately and keep their source identities distinct. Use PDF page indices as page locators and record separately any verified printed page numbers.

For the competition read `/input/case.json`, the actual `task.md`, and `environment/resources.yaml`. Resolve relative material paths as directed by the resource inventory. Run in `/app/work` and place all final files in `/app/output`. The actual case's `output_contract` governs the final `/app/output/result.json`; preserve its original `case_id`, field names and types. A generic script result is a starting point. Populate every requested output with actual supported data, or use the contract's partial or unknown representation and explain the missing evidence. Keep referenced artifacts under `/app/output`, including real previews when the contract requires them.

## Extract and retain original engine results

This Skill contains Python scripts and works offline. It supports Python 3.10+; tested with pdfplumber 0.11.9 and PyMuPDF 2.0. Probe the provided environment before running:

```sh
python3 -c "import pdfplumber; print(pdfplumber.__version__)"
python3 -c "import pymupdf; print(pymupdf.__version__)"
```

Every command below uses `python3`. If the image exposes only `python`, substitute it: check once with `command -v python3 || command -v python` and use whichever name resolves to Python 3.10+.

Use an installed `pdfplumber` as the primary engine. If available, PyMuPDF supplies a separate page-located text pass when the first engine fails, returns very little text, or fragments English words severely. With neither engine available, report the actual missing dependencies and use another PDF tool explicitly listed in `environment/resources.yaml` if possible. Do not assume package installation or network access. When permitted locally, install the needed libraries with `python3 -m pip install pdfplumber==0.11.9 pymupdf`; select a writable installation environment.

Size the work before parsing. The case has a fixed time budget (900 seconds for the whole case, shared with everything else you do), so measure the source first:

```sh
python3 -c "import pymupdf,sys; d=pymupdf.open(sys.argv[1]); print(d.page_count)" /path/paper.pdf
python3 -c "import pdfplumber,sys; d=pdfplumber.open(sys.argv[1]); print(len(d.pages))" /path/paper.pdf
```

Then choose the narrowest run that still satisfies the contract:

- Up to about 30 pages, one full run is usually affordable.
- Longer documents: do not parse the whole file blindly. Parse `--pages 1-4` first to confirm layout, engine choice and the contract fields, then process only the page ranges the contract needs, in separate runs (for example `--pages 1-12`, then `15-24`). Each run keeps its own `runs/run-…/` directory, so ranges never overwrite each other; combine them when writing the final result.
- Prefer one engine on a large file. `--engine auto` re-reads flagged pages with the second engine, so its cost grows with the number of flagged pages.
- Render a single page image first, and render more pages or crops only where the source is genuinely ambiguous.
- If the remaining budget is short, stop extracting, keep the pages already covered, mark `status: partial` with the untouched pages listed in `coverage.unprocessed_pages`, and complete every other contract field with the evidence you have. A complete partial record is worth more than an unfinished full pass.

```sh
python3 /skills/weekly-skill/scripts/parse_document.py /path/paper.pdf /app/work/parser --case-json /input/case.json
# Optional: restrict by actual PDF page indices or select an installed engine
python3 /skills/weekly-skill/scripts/parse_document.py /path/paper.pdf /app/work/parser --pages 2-4 --engine auto
```

For local use replace `/skills/weekly-skill` with the unpacked Skill path. `--case-json` preserves the original JSON type of `case_id`; omit it for ordinary use, or pass `--case-id` for a text identifier. `--engine pdfplumber` or `--engine pymupdf` forces one available extractor. `--engine auto` compares an alternative only on flagged pages. Each chosen page records the engine, trigger, character counts and selection reason. The selection is a heuristic and requires source-page verification.

Every invocation creates a unique `runs/run-…/` subdirectory under the chosen output directory. The command prints `result_path` relative to that output directory. A top-level `result.json` is also written when it is absent or was previously produced by this parser. When an unrelated result file or an input occupies that path, it remains unchanged, the command exits 3 and points to the isolated result instead. Exit 2 indicates extraction failed. Older files and runs remain untouched. Read `artifacts` and `engine_outputs` from the current result rather than inferring paths from older runs. These paths are relative to the chosen output directory, including when read from the copy of `result.json` inside the run. Failed runs report no artifact paths; prior runs remain available for comparison.

The current run can contain:

- `layout.json` and `raw_pages.txt` with page-tagged candidate lines, boxes and engine decisions.
- `source_map.json` with candidate block and line IDs, source coordinates, coverage, repeated margin hints, and paragraph-boundary hints.
- `document.md` with editable page-organized candidate text and source locators.
- `tables.json` and `figures.json` with candidate table cells, image boxes and caption locations. Vector figures may have no image box.
- `result.json` with source identity, artifact paths, case ID, engine errors, coverage and `partial` status pending source review.

`layout.json` can report a first pass complete even when its text still needs verification. A zero-length PDF text layer is marked sparse, not passed off as a complete extraction. A page with an exception is kept as an error entry and later pages continue. The primary extractor checkpoints every five pages. PDF metadata fields are embedded metadata, and can differ from the visible paper.

Illustrative `result.json` only — this is a shortened excerpt from `examples/demo.py` on a synthetic one-page PDF, not a result for a real case and not a measure of extraction accuracy. Paths would sit under `/app/work/parser` in a competition case:

```json
{
  "case_id": "illustration-only",
  "status": "partial",
  "source_sha256": "7aed2349457291fbdc96dfe65bd3fc6663f533d84d47d140b73c425e83b604d7",
  "page_count": 1,
  "artifacts": ["runs/run-47rm21cg/layout.json", "runs/run-47rm21cg/source_map.json", "runs/run-47rm21cg/document.md"],
  "coverage": {"extracted_line_count": 3, "mapped_line_count": 3, "unprocessed_pages": [], "pages_needing_review": []},
  "engine_selection": [{"page": 1, "engine": "pdfplumber", "decision": null}],
  "uncertainties": ["All extracted text, ordering, captions, tables and math require comparison with the source PDF."],
  "engine_errors": [],
  "run_directory": "runs/run-47rm21cg",
  "result_path": "runs/run-47rm21cg/result.json"
}
```

`status` stays `partial` because a successful parse is not a verified reading of the page: after this record exists, the pages still have to be compared against the source and the case-specific contract fields filled in. `decision: null` means the primary engine was used for that page without a second-engine check.

## Review source pages and construct the requested result

1. Inspect the page image, especially the title and abstract, column transitions, short indented paragraph starts, repeated margins, rotated text, table cells, captions and any raised or lowered glyph. A column, block, heading, table or image label is a candidate. Keep the actual PDF page, bounding box and IDs when making changes. Different engines' line IDs belong to their own output files.
2. Where a paragraph ends in a short line and the next line is indented, the source map adds an `indent_paragraph_candidate` marker. Check the actual page before treating it as a real paragraph. `source_block` boundaries in the PyMuPDF pass are extraction geometry, and can join or split visible paragraphs.
3. Check table cell text against the visual row/column headers and merged cells. `null` cells are ambiguous. A candidate figure box may be a decorative image or a subfigure; vector graphics can be absent. Figure/table captions and equations are not required to be scientifically interpreted. Preserve equations, Greek letters, signs and super/subscripts from the actual page; if a symbol cannot be determined, record the position and uncertainty.
4. For sparse or image-only pages, inspect the declared OCR and rendering resources. If a suitable OCR tool is installed, render at an appropriate resolution, run it using the correct language, and verify important output against the page. Keep OCR output labelled with method and page location. If OCR is unavailable or unreliable, mark the affected content partial and retain the page for manual review. Do not invent missing text.
5. Populate requested title, authors, affiliations, abstract, sections, figure/table descriptions, formula locations and references only when they can be supported by the material. Preserve source location for each item. An author metadata field alone does not establish the authors visible in the paper.

To render a page or a crop when PyMuPDF is installed:

```sh
python3 /skills/weekly-skill/scripts/render_page.py /path/paper.pdf --page 2 --out /app/work/page-2.png
python3 /skills/weekly-skill/scripts/render_page.py /path/paper.pdf --page 2 --bbox 155 90 565 560 --out /app/work/crop.png
```

Coordinates refer to the displayed, rotated page with its top-left as origin, in PDF points. The page record includes its rotation and dimensions. If another renderer is provided, verify that it uses the same coordinate convention and state the actual method. Inspect the rendered output rather than assuming a successful command means its text is correct.

## Finish the case

Adapt the verified, partial or unknown results to every required field of the actual `output_contract`. Copy current-run artifacts to `/app/output` and update their paths so they resolve from that directory. Write the case-specific final record at `/app/output/result.json`. Confirm each locator points to the correct source, page and bounding box. Keep source-engine choices and any manually verified changes or unresolved material. Separate missing input, encrypted/unreadable input, failed extraction and source uncertainty.

Run `python3 /skills/weekly-skill/scripts/check_contract.py /input/case.json /app/output/result.json`. Exit code 2 means an identified structural mismatch; 1 means a portion of the contract needs manual review; 0 means the recognized structural checks passed. Open the resulting JSON, compare it to the actual case and confirm all referenced paths exist. This checker cannot assess scientific meaning or the completeness of unrecognized schema features.

The executable synthetic example is `python3 examples/demo.py OUTPUT_DIRECTORY`. It constructs a one-page fictional PDF and checks extracted text and source locations. It is an illustration, not a formal case or a measure of PDF accuracy.

## Limitations and origins

Reading order on irregular multi-column pages, paragraphs across pages, rotated text, tables, equations and OCR all need source review. The two-engine decision detects a specific English character-fragmentation pattern and does not prove the alternate text is correct. The script identifies image and table candidates but does not reconstruct arbitrary merged tables or translate figures. No included script proves that a citation, scientific claim or formula is correct.

The source-first, image-review and explicit OCR boundary are informed by the public [PDF Skill](https://github.com/anthropics/skills/tree/e4bb5d960d87126ff3b3a8af1a104b7db67560ba/skills/pdf) and [PDF paper ingestion Skill](https://github.com/hideshi/scholarly-agent-skills/tree/c9e067e356827601912f9c9afe41d03999865bbe/skills/en/pdf-paper-ingestion). The page- and block-located extractor and selection code are included here.
