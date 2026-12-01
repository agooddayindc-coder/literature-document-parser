# Changelog

## 3.0.0

Rewritten around a paper-level model instead of candidate text.

- **Paper model.** `paper.json` carries title, authors, affiliations, abstract,
  keywords, DOI, a section tree with paragraphs, tables, figures, equations,
  references, footnotes, running heads and page numbers, each with page and bbox.
- **Reading order.** 2-D gutter detection for one to four columns; rows become
  full-width only when their words cross a gutter; bands around floats; paragraphs
  continued across pages are joined.
- **Margins.** Running heads, page numbers and footnotes are detected from bands,
  repetition and the footnote rule, then kept out of the body.
- **Tables.** Ruled tables keep cell boxes and derive spans; booktabs tables are
  rebuilt from rule-bounded text geometry, with header spans inferred only when
  the text is centred; tables continued on the next page are merged.
- **Equations.** Numbered equations keep their number, Greek letters, superscript
  and subscript evidence, and any glyph the font cannot map.
- **References.** Split from the heading onwards (or from a small-font run), with
  index, year and DOI.
- **Self-check.** `verify.py` runs 12 structural checks and writes
  `verification.json`; the CLI exits 3 when a check fails.
- **Contract assembly.** `assemble_result.py` fills a case `output_contract`,
  keeps `case_id` type, and records unmapped fields as uncertainties.
- **Benchmark.** Two reproducible LaTeX fixtures, hand-written probes, a baseline
  runner and raw results in `benchmark/results/`.
- **Removed.** The two-engine page comparison of 2.x; PyMuPDF is now only used to
  render a page or crop.

## 2.0.0

Page-located candidate lines, tables and figures, two-engine fallback, contract
checker, isolated run directories.
