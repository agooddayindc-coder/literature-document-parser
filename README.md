# literature-document-parser

Repository: <https://github.com/agooddayindc-coder/literature-document-parser>

Turn a real scholarly PDF into a **source-located paper model**: title, authors,
abstract, a section tree with paragraphs, tables with merged cells, figure and
caption links, numbered equations, references, running heads and footnotes — each
item carrying its page and bounding box.

It is an Agent Skill: a `SKILL.md`, eight small Python modules and one example. It
works offline with `pdfplumber`; PyMuPDF is optional and only used for rendering
a page or crop.

## Why it exists

A plain text dump of a two-column paper interleaves the columns, mixes the
running head into the first paragraph, and gives no way to check a claim against
the page. This Skill reconstructs the page instead of concatenating glyphs:

- columns and gutters come from a 2-D occupancy map, not from a fixed x = width/2;
- a row is treated as full-width only when its words actually cross a gutter;
- headers, page numbers and footnotes are moved out of the body;
- tables keep cell boxes, row/column spans and their caption;
- every result is re-checked by `verify.py` and the checks are written to disk.

## Install

```sh
python3 -m pip install -r requirements.txt      # pdfplumber>=0.11,<0.12
# optional: python3 -m pip install pymupdf       # page rendering only
```

Python 3.10+. No network access is needed at run time.

## Use

```sh
python3 scripts/build_paper.py paper.pdf out/ --case-json /input/case.json
python3 scripts/build_paper.py paper.pdf out/ --pages 1-12 --table-mode off
python3 scripts/assemble_result.py /input/case.json out/paper.json out/result.json
python3 scripts/check_contract.py /input/case.json out/result.json
python3 examples/demo.py out-demo/            # synthetic, self-contained
```

`build_paper.py` prints one JSON summary:

```json
{"status": "pass", "seconds": 1.05, "pages": 3, "sections": 9, "paragraphs": 17,
 "tables": 2, "figures": 1, "equations": 1, "references": 5,
 "checks": {"passed": 12, "warned": 0, "failed": 0}, "result_json": true}
```

Exit codes: `0` pass or warn, `3` self-check failed, `2` the PDF could not be read.

## Outputs

| File | Content |
| --- | --- |
| `paper.json` | The model (see `SKILL.md` for the schema) |
| `paper.md` | Readable rendering, HTML tables, reference list |
| `paper.txt` | Body text in reading order, margins and footnotes removed |
| `verification.json` | 12 structural checks with `pass`/`warn`/`fail` |
| `result.json` | The case `output_contract`, filled from the model |

## Measured results

Two LaTeX fixtures are built by the repository itself (`benchmark/cases/src/*.tex`,
compiled with `pdflatex`). Probes are hand-written against the source PDF, not
generated from the parser output. Baseline is pdfplumber's page-level text dump —
what a basic agent gets without layout logic.

| Case | Whole sentences found | Order pairs correct | Header/footer leaks | Table cells | Sections | Time |
| --- | --- | --- | --- | --- | --- | --- |
| two-column, baseline | 1/4 | 0/3 | 2 | 0/7 | 0/6 | 0.15 s |
| two-column, Skill | **4/4** | **3/3** | **0** | **7/7** | **6/6** | 1.05 s |
| three-column, baseline | 0/4 | 1/3 | 2 | — | 0/3 | 0.04 s |
| three-column, Skill | **4/4** | **3/3** | **0** | — | **3/3** | 0.79 s |

Reproduce with `python3 benchmark/run_benchmark.py`; the raw record is
`benchmark/results/latest.json`. These are targeted probes on two controlled
layouts, not a full-text accuracy rate and not the organiser's baseline.

Local runs on real papers (not redistributed, so not reproducible from this
repository):

| Paper | Pages | Time | Result |
| --- | --- | --- | --- |
| Cell-style immunology article | 31 | 7.9 s | 1 644/1 644 lines assigned, 2-column body, 7 tables, 8 figures, 68 references, 1 numbered equation |
| Journal pre-proof, single column | 1 | 0.6 s | title + abstract recognised, no section headings in the source |
| Life Medicine review page | 1 | 0.7 s | title, 1 figure and caption, section headings |

## Design notes

- **Geometry, not glyph order.** `layout.py` builds words from glyphs with a
  size-relative gap (0.13 em), then rows, then gutters from a per-x occupancy
  mask. A gutter must be empty through most of the body height and have text on
  both sides at the same heights.
- **Two table engines.** Ruled tables keep pdfplumber's cell boxes and derive
  spans by matching cell edges to a shared boundary grid. Booktabs tables (rules
  but no vertical lines) are rebuilt from text columns, and a merged header cell
  is only inferred when its text is centred over the merged span.
- **Honest failure.** A page that raises is recorded with its exception, later
  pages continue, and `page_errors` fails. A font without a Unicode map leaves
  `(cid:N)` in the equation text and a warning names it; nothing is guessed.
- **Idempotent runs.** Each invocation writes into the output directory it is
  given; an unrelated `result.json` at that path is never overwritten silently.

## Limits

Reading order around sidebars and text wrapped into figures needs a page check.
Merged cells without rules are inferred. Equations are not converted to LaTeX.
OCR is not bundled: an image-only page is reported as unreadable rather than
reconstructed. No check here proves a citation, claim or formula correct.

## Layout

```
SKILL.md                  Agent instructions, guarantees, budget ladder, exceptions
scripts/build_paper.py    CLI: parse → model → verify → contract assembly
scripts/papermodel.py     Document reconstruction
scripts/layout.py         Columns, rows, order, typography, figure boxes
scripts/tables.py         Ruled and booktabs tables, spans, HTML/Markdown
scripts/verify.py         Structural invariants and coverage
scripts/assemble_result.py Contract mapping
scripts/check_contract.py Independent type/structure checker
scripts/render_page.py    Optional page/crop rendering
examples/demo.py          Synthetic two-column example
benchmark/                Fixtures, probes, runner and raw results
```

## Version

3.0.0 — see `CHANGELOG.md`. MIT licence.
