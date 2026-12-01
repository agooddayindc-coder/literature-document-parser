#!/usr/bin/env python3
"""Build a source-located paper model, a readable rendering and a self-check.

Usage:
    python3 build_paper.py paper.pdf OUT_DIR [--case-json /input/case.json]
                            [--pages 1-12] [--table-mode auto|off|force]

Outputs in OUT_DIR: paper.json, paper.md, paper.txt, verification.json and,
when a case file is supplied, result.json shaped by its output_contract.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import papermodel
import verify as verifier

STATUS_ORDER = {'pass': 0, 'warn': 1, 'fail': 2}


def _section_lines(section, depth=0):
    title = section.get('title') or ''
    heading = '#' * min(6, depth + 2) + ' ' + title
    locator = f"  <!-- p{section.get('page')} -->" if section.get('page') else ''
    lines = [heading + locator, '']
    for block in section.get('paragraphs') or []:
        if block.get('type') != 'paragraph':
            continue
        lines.append(block.get('text', ''))
        lines.append('')
    for child in section.get('children') or []:
        lines.extend(_section_lines(child, depth + 1))
    return lines


def markdown(model):
    document = model.get('document') or {}
    lines = []
    title = document.get('title') or {}
    lines.append('# ' + (title.get('text') or model.get('source', {}).get('name', 'Document')))
    lines.append('')
    for author in document.get('authors') or []:
        lines.append(author.get('text', ''))
    for affiliation in document.get('affiliations') or []:
        lines.append('> ' + affiliation.get('text', ''))
    if document.get('doi'):
        lines.append('')
        lines.append('DOI: ' + document['doi'])
    lines.append('')
    abstract = document.get('abstract') or {}
    if abstract.get('text'):
        lines.extend(['## Abstract', '', abstract['text'], ''])
    if document.get('keywords'):
        lines.extend(['**Keywords:** ' + ', '.join(document['keywords']), ''])
    for section in model.get('sections') or []:
        if section.get('title', '').strip().casefold() in ('abstract', 'summary', '摘要'):
            continue
        lines.extend(_section_lines(section, 1))
    tables = model.get('tables') or []
    if tables:
        lines.extend(['## Tables', ''])
        for table in tables:
            lines.append(f"### {table.get('label') or table.get('id')}  <!-- p{table.get('page')} -->")
            lines.append('')
            if table.get('caption'):
                lines.extend([table['caption'], ''])
            lines.extend([table.get('html') or table.get('markdown') or '', ''])
    figures = model.get('figures') or []
    if figures:
        lines.extend(['## Figures', ''])
        for figure in figures:
            lines.append(f"- **{figure.get('label') or figure.get('id')}** (p{figure.get('page')}, "
                         f"{figure.get('kind')}): {figure.get('caption') or 'no caption linked'}")
        lines.append('')
    equations = model.get('equations') or []
    if equations:
        lines.extend(['## Equations', ''])
        for equation in equations:
            number = f"({equation['number']})" if equation.get('number') else 'unnumbered'
            lines.append(f"- {number} p{equation.get('page')}: `{equation.get('text', '')[:300]}`")
        lines.append('')
    references = model.get('references') or []
    if references:
        lines.extend(['## References', ''])
        for entry in references:
            lines.append(entry.get('text', ''))
            lines.append('')
    report = model.get('verification') or {}
    if report:
        lines.extend(['## Self-check', '',
                      f"Status: **{report.get('status')}** "
                      f"({report.get('passed')} passed, {report.get('warned')} warnings, "
                      f"{report.get('failed')} failed).", ''])
        for check in report.get('checks') or []:
            lines.append(f"- `{check['id']}` {check['status']}: {check['detail']}")
        lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def plain_text(model):
    document = model.get('document') or {}
    lines = []
    if (document.get('title') or {}).get('text'):
        lines.extend([document['title']['text'], ''])
    if (document.get('abstract') or {}).get('text'):
        lines.extend(['ABSTRACT', '', document['abstract']['text'], ''])

    def emit(section):
        if section.get('title'):
            lines.extend([section['title'], ''])
        for block in section.get('paragraphs') or []:
            if block.get('type') == 'paragraph':
                lines.extend([block.get('text', ''), ''])
        for child in section.get('children') or []:
            emit(child)

    for section in model.get('sections') or []:
        emit(section)
    if model.get('references'):
        lines.extend(['REFERENCES', ''])
        for entry in model['references']:
            lines.extend([entry.get('text', ''), ''])
    return '\n'.join(lines).rstrip() + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--case-json', type=Path)
    parser.add_argument('--pages', help='1-based PDF pages such as 1-12,15')
    parser.add_argument('--table-mode', choices=('auto', 'off', 'force'), default='auto')
    parser.add_argument('--max-tables', type=int, default=4)
    parser.add_argument('--quiet', action='store_true')
    args = parser.parse_args()
    started = time.time()
    args.output.mkdir(parents=True, exist_ok=True)
    if not args.pdf.is_file():
        print(json.dumps({'status': 'failed', 'error': 'input PDF not found: ' + str(args.pdf)},
                         ensure_ascii=False))
        raise SystemExit(2)
    try:
        model = papermodel.analyze(args.pdf, pages=args.pages, table_mode=args.table_mode,
                                   max_tables=args.max_tables)
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'},
                         ensure_ascii=False))
        raise SystemExit(2)
    report = verifier.verify(model)
    model['verification'] = {'status': report['status'], 'passed': report['passed'],
                             'warned': report['warned'], 'failed': report['failed'],
                             'checks': report['checks']}
    model['runtime'] = {'seconds': round(time.time() - started, 2),
                        'table_mode': args.table_mode}
    papermodel.dump(model, args.output / 'paper.json')
    papermodel.dump(report, args.output / 'verification.json')
    (args.output / 'paper.md').write_text(markdown(model), encoding='utf-8')
    (args.output / 'paper.txt').write_text(plain_text(model), encoding='utf-8')
    artifacts = ['paper.json', 'paper.md', 'paper.txt', 'verification.json']

    result_written = False
    if args.case_json and args.case_json.is_file():
        try:
            import assemble_result
            case = json.loads(args.case_json.read_text(encoding='utf-8-sig'))
            result = assemble_result.build(case, model, args.output, artifacts)
            papermodel.dump(result, args.output / 'result.json')
            artifacts.append('result.json')
            result_written = True
        except Exception as exc:
            model['warnings'].append(f'Contract assembly failed: {type(exc).__name__}: {exc}')
    summary = {'status': report['status'], 'seconds': model['runtime']['seconds'],
               'pages': len(model['source']['pages_processed']),
               'sections': len(model['sections']), 'paragraphs': model['coverage']['paragraphs'],
               'tables': len(model['tables']), 'figures': len(model['figures']),
               'equations': len(model['equations']), 'references': len(model['references']),
               'checks': {'passed': report['passed'], 'warned': report['warned'],
                          'failed': report['failed']},
               'result_json': result_written, 'artifacts': artifacts,
               'warnings': model['warnings'][:6]}
    if not args.quiet:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report['status'] != 'fail' else 3)


if __name__ == '__main__':
    main()
