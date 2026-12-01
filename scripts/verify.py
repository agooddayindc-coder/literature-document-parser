#!/usr/bin/env python3
"""Machine-checkable invariants for a reconstructed paper model.

The checks are deliberately structural: they can prove that no extracted line
was dropped, that locators exist, and that a table grid is consistent. They
cannot prove that the reading of a sentence is scientifically right.
"""
import json
import re

MAX_EXAMPLES = 8


def _check(checks, identifier, name, status, detail):
    checks.append({'id': identifier, 'name': name, 'status': status, 'detail': detail})


def _walk_sections(sections):
    for section in sections:
        yield section
        yield from _walk_sections(section.get('children') or [])


def _paragraphs(model):
    for block in model.get('blocks') or []:
        if block.get('type') == 'paragraph':
            yield block
    for section in _walk_sections(model.get('sections') or []):
        for block in section.get('paragraphs') or []:
            if block.get('type') == 'paragraph':
                yield block


def _locator_ok(item):
    return isinstance(item.get('page'), int) and isinstance(item.get('bbox'), list) and len(item['bbox']) == 4


def verify(model):
    checks = []
    coverage = model.get('coverage') or {}
    total = coverage.get('extracted_lines') or 0
    accounted = coverage.get('accounted_lines') or 0
    ratio = (accounted / total) if total else 1.0
    _check(checks, 'line_accounting', 'Every extracted line is assigned once',
           'pass' if total and accounted == total else ('warn' if total and ratio >= 0.99 else 'fail'),
           f'{accounted}/{total} lines assigned (ratio {ratio:.3f}).')

    source_chars = coverage.get('source_characters') or 0
    kept_chars = (coverage.get('body_characters') or 0) + (coverage.get('table_characters') or 0) \
        + (coverage.get('side_characters') or 0)
    char_ratio = kept_chars / source_chars if source_chars else 1.0
    _check(checks, 'character_coverage', 'Body, table and marginal text keep the source characters',
           'pass' if char_ratio >= 0.95 else ('warn' if char_ratio >= 0.85 else 'fail'),
           f'{kept_chars}/{source_chars} non-space characters retained (ratio {char_ratio:.3f}); '
           'dehyphenation and merged table cells can shift this slightly.')

    order = [(block.get('page'), block.get('order')) for block in model.get('blocks') or []]
    monotonic = all(a[0] < b[0] or (a[0] == b[0] and (a[1] or 0) < (b[1] or 0))
                    for a, b in zip(order, order[1:]))
    _check(checks, 'reading_order', 'Paragraphs follow one increasing reading order',
           'pass' if monotonic and order else 'fail',
           f'{len(order)} paragraph blocks; monotonic={monotonic}.')

    missing = [item.get('id') for group in ('tables', 'figures', 'equations', 'references')
               for item in model.get(group) or [] if not _locator_ok(item)]
    _check(checks, 'locators', 'Tables, figures, equations and references carry page and bbox',
           'pass' if not missing else 'fail',
           'all located' if not missing else 'missing locators: ' + ', '.join(missing[:MAX_EXAMPLES]))

    section_missing = [section.get('title') for section in _walk_sections(model.get('sections') or [])
                       if not _locator_ok(section)]
    _check(checks, 'section_locators', 'Every heading carries page and bbox',
           'pass' if not section_missing else 'fail',
           'all located' if not section_missing else 'missing: ' + ', '.join(section_missing[:MAX_EXAMPLES]))

    problems = []
    for table in model.get('tables') or []:
        rows, cols = table.get('n_rows') or 0, table.get('n_cols') or 0
        if rows < 2 or cols < 2:
            problems.append(f"{table.get('id')} has {rows}x{cols} cells")
        if len(table.get('rows') or []) != rows:
            problems.append(f"{table.get('id')} row count mismatch")
        box = table.get('bbox') or [0, 0, 0, 0]
        for cell in table.get('cells') or []:
            if not all(box[0] - 2 <= cell['bbox'][0] and cell['bbox'][2] <= box[2] + 2
                       and box[1] - 2 <= cell['bbox'][1] and cell['bbox'][3] <= box[3] + 2
                       for _ in (0,)):
                problems.append(f"{table.get('id')} cell outside table box")
                break
    _check(checks, 'table_integrity', 'Table grids and cell boxes are consistent',
           'pass' if not problems else 'warn',
           'consistent' if not problems else '; '.join(problems[:MAX_EXAMPLES]))

    heads = [item.get('text', '') for item in (model.get('marginalia') or {}).get('running_heads') or []]
    heads += [item.get('text', '') for item in (model.get('marginalia') or {}).get('page_numbers') or []]
    heads = [text for text in heads if len(text.strip()) >= 8]
    leaks = []
    for block in _paragraphs(model):
        for head in heads:
            if head.strip() and head.strip() in (block.get('text') or ''):
                leaks.append(head.strip()[:40])
                break
    _check(checks, 'margin_separation', 'Running heads and page numbers stay out of the body',
           'pass' if not leaks else 'fail',
           'clean' if not leaks else f'{len(leaks)} reused strings: ' + '; '.join(leaks[:4]))

    replacement = sum(page.get('replacement_characters') or 0
                      for page in model.get('page_diagnostics') or [])
    _check(checks, 'encoding', 'No replacement characters in extracted text',
           'pass' if replacement == 0 else 'warn', f'{replacement} U+FFFD characters.')

    source = model.get('source') or {}
    pages = source.get('pages_processed') or []
    page_count = source.get('page_count') or 0
    expected_pages = page_count if source.get('scope') != 'selected' else len(pages)
    _check(checks, 'page_coverage', 'The requested page range was processed',
           'pass' if len(pages) == expected_pages and page_count else 'warn',
           f'{len(pages)}/{page_count} pages processed (scope: {source.get("scope", "full")}).')

    document = model.get('document') or {}
    expected = {'title': document.get('title'), 'abstract': document.get('abstract'),
                'sections': model.get('sections'), 'references': model.get('references')}
    absent = [name for name, value in expected.items() if not value]
    _check(checks, 'structure', 'Title, abstract, sections and references were recognised',
           'pass' if not absent else 'warn',
           'complete' if not absent else 'not recognised: ' + ', '.join(absent))

    uncaptioned = [item.get('id') for item in (model.get('tables') or []) if not item.get('caption')]
    uncaptioned += [item.get('id') for item in (model.get('figures') or []) if not item.get('caption')]
    _check(checks, 'caption_links', 'Figures and tables are linked to a caption',
           'pass' if not uncaptioned else 'warn',
           'linked' if not uncaptioned else 'no caption: ' + ', '.join(uncaptioned[:MAX_EXAMPLES]))

    failed_pages = [page['page'] for page in model.get('page_diagnostics') or [] if page.get('error')]
    _check(checks, 'page_errors', 'No page failed layout analysis',
           'pass' if not failed_pages else 'fail',
           'none' if not failed_pages else f'failed pages: {failed_pages}')

    worst = 'pass'
    for check in checks:
        if check['status'] == 'fail':
            worst = 'fail'
            break
        if check['status'] == 'warn':
            worst = 'warn'
    warnings = [check['detail'] for check in checks if check['status'] != 'pass']
    return {'schema': 'verification/v1', 'status': worst,
            'passed': sum(1 for check in checks if check['status'] == 'pass'),
            'warned': sum(1 for check in checks if check['status'] == 'warn'),
            'failed': sum(1 for check in checks if check['status'] == 'fail'),
            'checks': checks, 'summary': warnings}


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paper')
    args = parser.parse_args()
    with open(args.paper, encoding='utf-8') as stream:
        model = json.load(stream)
    report = verify(model)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(2 if report['status'] == 'fail' else 0)


if __name__ == '__main__':
    main()
