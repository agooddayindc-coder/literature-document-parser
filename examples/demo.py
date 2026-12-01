#!/usr/bin/env python3
"""Synthetic example: build a two-column PDF with no third-party writer, parse it.

This is an illustration of the interface, not a formal case and not a measure of
accuracy on real papers.

    python3 examples/demo.py [OUTPUT_DIR]
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

LEFT = ['DEMO token ALPHA opens the left column.',
        'A reader follows the left column downwards.',
        'Each line keeps its own words and position.',
        'The left column continues with sentences.',
        'Nothing should be read across the gutter.',
        'The left column ends with the token ALPHA.']
RIGHT = ['DEMO token BETA opens the right column.',
         'A reader reaches this column second.',
         'Each line keeps its own words and position.',
         'The right column continues with sentences.',
         'Nothing should be read across the gutter.',
         'The right column ends with the token BETA.']


def _escape(text):
    return text.replace('\\', r'\\').replace('(', r'\(').replace(')', r'\)')


def write_pdf(path):
    """Minimal single-page PDF: one header, two text columns, one page number."""
    lines = ['BT', '/F1 8 Tf', f'50 812 Td ({_escape("DEMO HEADER - running head")}) Tj', 'ET']
    for x, column in ((50, LEFT), (310, RIGHT)):
        lines += ['BT', '/F1 11 Tf', f'{x} 740 Td 16 TL']
        for text in column:
            lines.append(f'({_escape(text)}) Tj T*')
        lines.append('ET')
    lines += ['BT', '/F1 9 Tf', f'290 30 Td ({_escape("1")}) Tj', 'ET']
    stream = '\n'.join(lines).encode('latin-1')
    objects = [
        b'<</Type/Catalog/Pages 2 0 R>>',
        b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
        b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]'
        b'/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>',
        b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>',
        b'<</Length ' + str(len(stream)).encode() + b'>>stream\n' + stream + b'\nendstream',
    ]
    out = bytearray(b'%PDF-1.4\n')
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f'{number} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(out)
    out += f'xref\n0 {len(objects) + 1}\n'.encode() + b'0000000000 65535 f \n'
    for offset in offsets:
        out += f'{offset:010d} 00000 n \n'.encode()
    out += (f'trailer\n<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n').encode()
    Path(path).write_bytes(out)


def main():
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='ldp-demo-'))
    output.mkdir(parents=True, exist_ok=True)
    pdf = output / 'demo.pdf'
    write_pdf(pdf)

    import papermodel
    import verify

    model = papermodel.analyze(pdf)
    report = verify.verify(model)
    model['verification'] = report
    papermodel.dump(model, output / 'paper.json')
    (output / 'paper.txt').write_text('\n'.join(
        paragraph['text'] for paragraph in model['blocks']), encoding='utf-8')

    text = (output / 'paper.txt').read_text(encoding='utf-8')
    columns = model['page_diagnostics'][0]['columns']
    summary = {'pdf': str(pdf), 'columns_detected': columns,
               'alpha_before_beta': text.find('ALPHA') < text.find('BETA'),
               'header_in_body': 'DEMO HEADER' in text,
               'verification': report['status'],
               'paragraphs': len(model['blocks'])}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    ok = columns == 2 and summary['alpha_before_beta'] and not summary['header_in_body']
    print('example checks:', 'passed' if ok else 'failed')
    raise SystemExit(0 if ok else 1)


if __name__ == '__main__':
    main()
