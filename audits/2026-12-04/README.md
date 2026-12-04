# Reproduce the 2026-12-04 local audit

[Chinese audit report](REPORT.md). This is a tool-level author audit, not an Agent A/B comparison or an official score. PDFs, images, native conversation traces, credentials and prepared official answers are not included here.

Tested environment: Windows, Python 3.13.13, PyMuPDF 2.0, pdfplumber 0.11.9, jsonschema 4.26.0 and Poppler 26.09.0. Put working `pdftotext`, `pdfinfo`, and `pdftoppm` on PATH. These audit tests require all three backends; the submitted Skill needs only one. Linux and the official fixed image have not been validated.

From a checkout of this repository at the audited version, use an isolated Python environment:

```sh
python -m pip install "pymupdf==2.0" "pdfplumber==0.11.9" "jsonschema==4.26.0"
python audits/2026-12-04/validation/prepare_inputs.py
python audits/2026-12-04/validation/audit_behavior.py --skill audits/2026-12-04/original --tag original
python audits/2026-12-04/validation/audit_behavior.py --tag fixed
python audits/2026-12-04/validation/run_validation.py
```

`prepare_inputs.py` downloads the two public ACL PDFs and original Skill files pinned to commit `3c582ae1f8073b495179e939bd1b460001373a9d`, verifies PDF hashes, copies the current Skill into an isolated audit folder, and extracts the real input. It makes no authenticated requests. Input PDFs retain their own copyright and licenses. Original source and generated files remain local.

The original check intentionally exits 1: four of its fifteen behavioral checks fail. Fixed checks are 15/15 and inherited regression checks 23/23. The original and fixed order algorithms produce the same anchor results. `real-anchors.json` documents the manually inspected prose subset; it is not a full text/table/formula ground truth.

Timings vary. The two synthetic pages are purpose-built stress fixtures. On the five selected real pages the native PDF ordering and Skill both have zero anchor inversions; do not claim a gain over a competent base Agent from the y/x baseline alone. No efficacy or speedup claim is based on these timings.

`package-check.json` describes the nine Skill resources and separately packaged ZIP. `preflight-summary.json` records a successful local CLI dry run using a genuine development trace; that trace and ARM bundle are private local artifacts and are not published. These checks do not create a competition attempt or establish a GitHub bonus award.
