#!/usr/bin/env python3
"""Generate an original synthetic PDF and independently specified reading order."""
import argparse
import json
from pathlib import Path


def make(out):
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    expected = []
    def text(x, y, marker, tail, size=10):
        page.insert_text((x, y), marker + " " + tail, fontsize=size)
    text(50, 65, "TITLE", "Synthetic evidence-preserving column fixture", 15)
    expected.append("TITLE")
    for region, start in (("A", 130), ("B", 430)):
        if region == "B":
            text(50, 365, "SPAN", "Full-width transition heading splits upper and lower column runs", 12)
            expected.append("SPAN")
        # Interleaved PDF paint order deliberately differs from prose reading order.
        for i in range(8):
            text(50, start + 22 * i, f"{region}L{i}", "Left column sentence with stable evidence.")
            text(325, start + 22 * i, f"{region}R{i}", "Right column sentence with exact location.")
        expected.extend(f"{region}L{i}" for i in range(8))
        expected.extend(f"{region}R{i}" for i in range(8))
    page.insert_text((295, 775), "1", fontsize=9)
    doc.save(out / "example.pdf")
    doc.close()
    (out / "expected.json").write_text(json.dumps({"kind": "synthetic_marker_reading_order", "order": expected}, indent=2), encoding="utf-8")
    return out / "example.pdf"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    print(make(ap.parse_args().out))
