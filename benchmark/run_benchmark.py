#!/usr/bin/env python3
"""Compare a naive text dump with the Skill on the same PDFs.

Baseline "naive" is what a reader gets from pdfplumber's page-level text dump:
good characters, wrong reading order, no structure. The Skill run is the full
pipeline. Probes come from benchmark/cases.json and are written by hand against
the source PDF, not generated from the parser output.

Usage: python3 benchmark/run_benchmark.py [--json results/latest.json]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# The Skill sits next to benchmark/ in the contest workspace; inside the public
# repository benchmark/ lives inside the Skill, so the parent is the Skill root.
SKILL = Path(os.environ.get('LDP_SKILL') or (ROOT.parent / 'literature-document-parser'))
if not (SKILL / 'scripts' / 'build_paper.py').is_file():
    SKILL = ROOT.parent


def naive_text(pdf_path):
    import pdfplumber
    started = time.time()
    with pdfplumber.open(pdf_path) as pdf:
        text = '\n'.join((page.extract_text() or '') for page in pdf.pages)
    return text, time.time() - started


def skill_run(pdf_path, output):
    command = [sys.executable, str(SKILL / 'scripts' / 'build_paper.py'), str(pdf_path), str(output)]
    started = time.time()
    process = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace')
    seconds = time.time() - started
    paper = json.loads((output / 'paper.json').read_text(encoding='utf-8'))
    body = (output / 'paper.txt').read_text(encoding='utf-8')
    return body, paper, seconds, process.returncode


def score(case, body, paper=None, seconds=None):
    sentences = case.get('sentences') or []
    hits = sum(1 for sentence in sentences if sentence in body)
    order_hits = sum(1 for first, second in case.get('order') or []
                     if body.find(first) != -1 and body.find(second) != -1
                     and body.find(first) < body.find(second))
    leaked = [text for text in case.get('absent') or [] if text in body]
    result = {'sentences': f'{hits}/{len(sentences)}' if sentences else 'n/a',
              'sentence_rate': hits / len(sentences) if sentences else None,
              'order': f'{order_hits}/{len(case.get("order") or [])}',
              'order_rate': order_hits / len(case['order']) if case.get('order') else None,
              'margin_leaks': len(leaked), 'leaked': leaked,
              'seconds': round(seconds, 2) if seconds is not None else None}
    if paper is None:
        result.update({'table_cells': '0/%d' % len(case.get('table_cells') or []),
                       'sections': '0/%d' % len(case.get('sections') or []),
                       'equations': '0/%d' % len(case.get('equations') or []),
                       'structure': False})
        return result
    cells = []
    for table in paper.get('tables') or []:
        cells.extend(value for row in table.get('rows') or [] for value in row if value)
    cell_hits = sum(1 for probe in case.get('table_cells') or []
                    if any(probe == value or probe in value for value in cells))
    sections = paper.get('section_index') or paper.get('sections') or []
    titles = [section.get('title') or '' for section in sections]
    section_hits = sum(1 for probe in case.get('sections') or []
                       if any(probe.casefold() in title.casefold() for title in titles))
    numbers = [equation.get('number') for equation in paper.get('equations') or []]
    equation_hits = sum(1 for probe in case.get('equations') or [] if probe in numbers)
    result.update({'table_cells': f'{cell_hits}/{len(case.get("table_cells") or [])}',
                   'sections': f'{section_hits}/{len(case.get("sections") or [])}',
                   'equations': f'{equation_hits}/{len(case.get("equations") or [])}',
                   'structure': bool(paper.get('sections')) and bool(paper.get('tables') or True),
                   'verification': (paper.get('verification') or {}).get('status')})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cases', type=Path, default=ROOT / 'cases.json')
    parser.add_argument('--json', type=Path, default=ROOT / 'results' / 'latest.json')
    args = parser.parse_args()
    spec = json.loads(args.cases.read_text(encoding='utf-8'))
    rows = []
    for case in spec['cases']:
        pdf = (ROOT / case['pdf']).resolve()
        if not pdf.is_file():
            print('missing case pdf:', pdf, file=sys.stderr)
            continue
        body, seconds = naive_text(pdf)
        baseline = score(case, body, seconds=seconds)
        with tempfile.TemporaryDirectory(prefix='bench-') as temporary:
            output = Path(temporary) / case['id']
            body, paper, seconds, code = skill_run(pdf, output)
        skill = score(case, body, paper, seconds)
        skill['exit_code'] = code
        rows.append({'id': case['id'], 'pdf': case['pdf'], 'baseline': baseline, 'skill': skill})
        print(f"{case['id']:14} sentences {baseline['sentences']}->{skill['sentences']}  "
              f"order {baseline['order']}->{skill['order']}  leaks {baseline['margin_leaks']}->{skill['margin_leaks']}  "
              f"tables {skill['table_cells']}  sections {skill['sections']}  {skill['seconds']}s")
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps({'schema': spec['schema'], 'cases': rows}, ensure_ascii=False, indent=2) + '\n',
                         encoding='utf-8')
    print('written', args.json)


if __name__ == '__main__':
    main()
