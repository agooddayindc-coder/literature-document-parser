# Method and failure boundaries

1. Extract native line text and span metadata without dehyphenating, normalizing ligatures, translating, correcting numbers or flattening superscript positions. Physical page indexes are immutable; printed labels may differ.
2. Mark repeated short strings in the outer 8% of page height as peripheral candidates when they occur on at least half of processed pages and at least two pages. Numeric edge lines are also candidates. Retain every such line. A running section title or footnote can be misclassified; its original content remains available.
3. Search x positions between 28% and 72% of page width for a persistent gap. Require at least four substantial lines on each side, overlapping y-ranges, and no more than 35% crossing lines. Prefer balanced support. This is an interpretable heuristic, not a learned confidence probability.
4. Treat lines crossing the chosen gutter as full-width candidate anchors. Group vertically adjacent anchors. Within each vertical band, emit left column top-to-bottom then right column; emit the spanning group between bands. Without sufficient gap evidence, keep y/x order and mark the method unresolved/single-column. It can fail on short columns, three columns, sidebars, tables and nonhorizontal scripts.
5. Never stitch cross-page sentences automatically. Preserve original breaks and source coordinates; a separate derived artifact can be edited after visual review. Font span size/flags/origin carry evidence for superscripts, not an automatic semantic formula tree.
6. Audit against fresh actual-PDF extraction: same input hash, original page count, line text, span/box data and exact ID multiplicity. This detects inventory tampering, accidental omission and duplicates. It cannot detect source PDF's incorrect hidden text layer, a wrong but complete line permutation, mislabeled table semantics, or an unsupported conclusion attached to a real quote.

## Mandatory semantic countercheck

A two-column table with aligned row labels and measurements can be sorted as two prose columns. Every line and coordinate can remain intact and the structural audit can pass while row associations are wrong. On any table question, view the page, identify row/column relationships, and deliver a real table; do not equate `body_order` with table structure. A second counterexample is a citation to a sentence that reports a control-group value while the answer calls it a treatment value. Exact quote matching does not establish entailment.

## Local evidence anchor check (optional)

`check_delivery.py --evidence evidence.json` accepts a list of `{source_json, page, line_id, quote}`. `source_json` is relative to the result directory and must stay within it. It verifies exact quote substrings at existing line/page anchors only. For multi-line evidence, use one entry per line. This helper format is not an official case schema and need not be used when the case has its own evidence structure. It does not compare the source hash to the PDF; run `pdf_flow.py audit` separately.

## Practical repairs

- Wrong order: edit only order arrays, keep each line ID once, record reason and inspected page. Update derived output from corrected arrays; retain raw inventory.
- Misclassified headers/footnotes: move IDs between body/peripheral arrays rather than deleting.
- Unreadable text layer: inspect rendered glyphs, use OCR if available; keep native and OCR versions separately with provenance.
- Uncertain or mixed layouts: prefer a partial explicitly located result over silent aggressive reordering. Distinguish extraction success from task success.
