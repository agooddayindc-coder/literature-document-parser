"""Illustrative synthetic PDF. Run: python examples/demo.py OUTPUT_DIRECTORY."""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
LINES = ("Synthetic calibration record", "The sample measured 24 Hz.", "The control remained stable.")


def make_pdf(path):
    stream = b"BT /F1 12 Tf 40 740 Td "
    stream += b" 0 -30 Td ".join(b"(" + line.encode("ascii") + b") Tj" for line in LINES)
    stream += b" ET\n"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream"]
    output = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, item in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{n} 0 obj\n".encode() + item + b"\nendobj\n")
    start = len(output)
    output.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for n in offsets:
        output.extend(f"{n:010} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    path.write_bytes(output)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output_dir', type=Path)
    args = p.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    demo_dir = Path(tempfile.mkdtemp(prefix='demo-',dir=args.output_dir))
    pdf = demo_dir/'example.pdf'
    make_pdf(pdf)
    output = demo_dir/'result'
    subprocess.run([sys.executable, str(SKILL/'scripts'/'parse_document.py'), str(pdf), str(output),
                    '--case-id', 'illustration-only'], check=True)
    result = json.loads((output/'result.json').read_text(encoding='utf-8'))
    source_map_path = next(path for path in result['artifacts'] if path.endswith('/source_map.json'))
    source_map = json.loads((output/source_map_path).read_text(encoding='utf-8'))
    text = '\n'.join(block['text'] for block in source_map['blocks'])
    assert all(line in text for line in LINES)
    assert all(block['locator']['page'] == 1 and len(block['locator']['bbox']) == 4
               for block in source_map['blocks'])
    assert result['case_id'] == 'illustration-only' and result['status'] == 'partial'
    print('Illustration: source text and coordinates available in', output/source_map_path)


if __name__ == '__main__':
    main()
