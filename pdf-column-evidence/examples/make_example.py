#!/usr/bin/env python3
"""Generate an original synthetic PDF and an independent expected marker order.

The PDF is written by hand so the fixture needs no PDF library: the same script
works in an environment that has only the standard library.
"""
import argparse
import json
from pathlib import Path

WIDTH, HEIGHT = 600, 800


def _escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path, items):
    """items: (x, distance from top to baseline, text, size, bold)."""
    content = []
    for x, top, text, size, bold in items:
        font = "/F2" if bold else "/F1"
        content.append(f"BT {font} {size} Tf 1 0 0 1 {x:.2f} {HEIGHT - top:.2f} Tm "
                       f"({_escape(text)}) Tj ET")
    stream = "\n".join(content).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {WIDTH} {HEIGHT}] "
         f"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> /Contents 4 0 R >>").encode("latin-1"),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    Path(path).write_bytes(bytes(out))


def make(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    items, expected = [], []

    def text(x, y, body, size=10, bold=False):
        items.append((x, y, body, size, bold))

    text(50, 65, "TITLE Synthetic evidence-preserving column fixture", 15, True)
    expected.append("TITLE")
    for region, start in (("A", 130), ("B", 430)):
        if region == "B":
            text(50, 365, "SPAN Full-width transition heading splits upper and lower column runs", 12, True)
            expected.append("SPAN")
        # Interleaved paint order deliberately differs from prose reading order.
        for i in range(8):
            text(50, start + 22 * i, f"{region}L{i} Left column sentence with stable evidence.")
            text(325, start + 22 * i, f"{region}R{i} Right column sentence with exact location.")
        expected.extend(f"{region}L{i}" for i in range(8))
        expected.extend(f"{region}R{i}" for i in range(8))
    text(295, 775, "1", 9)
    write_pdf(out / "example.pdf", items)
    (out / "expected.json").write_text(
        json.dumps({"kind": "synthetic_marker_reading_order", "order": expected}, indent=2),
        encoding="utf-8")
    return out / "example.pdf"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True)
    print(make(ap.parse_args().out))
