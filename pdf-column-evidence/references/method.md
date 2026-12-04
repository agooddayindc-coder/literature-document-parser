# Method and failure boundaries

1. Extract native line text and span metadata without dehyphenating, normalizing ligatures, translating, correcting numbers or flattening superscript positions. Physical page indexes are immutable; printed labels may differ.
2. Mark repeated short strings in the outer 8% of page height as peripheral candidates when they occur on at least half of processed pages and at least two pages. Numeric edge lines are also candidates. Retain every such line. A running section title or footnote can be misclassified; its original content remains available.
3. Search x positions between 10% and 90% of page width for vertical whitespace channels. A candidate must have a long uncovered vertical stretch (at least 40% of the text band), almost no covered stretch (at most 30%, which admits full-width titles and floats), and substantial lines on both sides. Keep up to three channels, merge those closer than 4.5% of the page width, and drop any that does not leave at least three whole lines between its neighbours. This is an interpretable heuristic, not a learned confidence probability.
4. Treat lines crossing a gutter as full-width candidate anchors. Group vertically adjacent anchors. Within each vertical band, emit columns left to right and each column top to bottom, then the spanning group. Two-column and three-column layouts use the same code path; three or more columns are additionally flagged for visual review. If a table caption or a continuation marker is followed by dense short rows, keep row order instead: grouping cells by column would destroy row associations. Without sufficient gap evidence, keep y/x order and mark the method unresolved/single-column. It can fail on short columns, sidebars, tables, text wrapped around figures and nonhorizontal scripts.
5. Never stitch cross-page sentences automatically. Preserve original breaks and source coordinates; a separate derived artifact can be edited after visual review. Font span size/flags/origin carry evidence for superscripts, not an automatic semantic formula tree.
6. Audit against fresh actual-PDF extraction: same input hash, original page count, line text, span/box data and exact ID multiplicity. An empty inventory is a failure (`no_pages_checked`), never a pass. This detects inventory tampering, accidental omission and duplicates. It cannot detect source PDF's incorrect hidden text layer, a wrong but complete line permutation, mislabeled table semantics, or an unsupported conclusion attached to a real quote.

## Mandatory semantic countercheck

A two-column table with aligned row labels and measurements can be sorted as two prose columns. Every line and coordinate can remain intact and the structural audit can pass while row associations are wrong. On any table question, view the page, identify row/column relationships, and deliver a real table; do not equate `body_order` with table structure. A second counterexample is a citation to a sentence that reports a control-group value while the answer calls it a treatment value. Exact quote matching does not establish entailment.

## Local evidence anchor check (optional)

`check_delivery.py --evidence evidence.json` accepts a list of `{source_json, page, line_id, quote}`. `source_json` is relative to the result directory and must stay within it. It verifies exact quote substrings at existing line/page anchors only. For multi-line evidence, use one entry per line. This helper format is not an official case schema and need not be used when the case has its own evidence structure. It does not compare the source hash to the PDF; run `pdf_flow.py audit` separately.

## Practical repairs

- Wrong order: edit only order arrays, keep each line ID once, record reason and inspected page. Update derived output from corrected arrays; retain raw inventory.
- Misclassified headers/footnotes: move IDs between body/peripheral arrays rather than deleting.
- Unreadable text layer: inspect rendered glyphs, use OCR if available; keep native and OCR versions separately with provenance.
- Uncertain or mixed layouts: prefer a partial explicitly located result over silent aggressive reordering. Distinguish extraction success from task success.
