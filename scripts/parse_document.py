#!/usr/bin/env python3
"""Parse a PDF into source-located candidate artifacts with an auditable engine choice."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from build_source_map import from_layout
from extract_pdf import parse_page_ranges, source_hash, write_outputs
import extract_mupdf


PRODUCER = 'literature-document-parser/run-v2'
LEGACY_FILES = ('layout.json', 'raw_pages.txt', 'source_map.json', 'document.md',
                'tables.json', 'figures.json', 'engines')


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.parse-', suffix='.tmp', delete=False) as stream:
            name = stream.name
            stream.write(text)
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def save_json(path, value):
    atomic(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def quality(page):
    text = ' '.join(line.get('text', '') for line in page.get('lines', []))
    words = re.findall(r'[A-Za-z]+', text)
    single = sum(len(word) == 1 and word.casefold() not in {'a', 'i'} for word in words)
    return {'ascii_word_count': len(words),
            'fragment_ratio': round(single / len(words), 4) if words else None,
            'alphanumeric_count': sum(char.isalnum() for char in text)}


def fallback_reason(primary):
    metric = quality(primary)
    if primary.get('error'):
        return 'primary_page_error'
    if primary.get('sparse_text'):
        return 'primary_sparse_text'
    if metric['ascii_word_count'] >= 120 and metric['fragment_ratio'] >= .45:
        return 'severely_fragmented_english_text'
    return None


def can_replace(primary, alternative, reason):
    before, after = quality(primary), quality(alternative)
    if alternative.get('error') or after['alphanumeric_count'] < 80:
        return False
    if reason in ('primary_page_error', 'primary_sparse_text'):
        return after['alphanumeric_count'] > before['alphanumeric_count'] * 1.3
    return (after['ascii_word_count'] >= 80 and after['fragment_ratio'] <= .25
            and after['alphanumeric_count'] >= before['alphanumeric_count'] * .60)


def copy_table_locations(primary, alternative):
    tables = primary.get('candidate_tables', [])
    alternative['candidate_tables'] = tables
    for line in alternative['lines']:
        x0, top, x1, bottom = line['bbox']
        x, y = (x0+x1)/2, (top+bottom)/2
        line['candidate_tables'] = [table['id'] for table in tables
                                     if table['bbox'][0] <= x <= table['bbox'][2]
                                     and table['bbox'][1] <= y <= table['bbox'][3]]


def try_pdfplumber(pdf, output, pages):
    command = [sys.executable, str(Path(__file__).with_name('extract_pdf.py')), str(pdf), str(output)]
    if pages:
        command.extend(('--pages', pages))
    process = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if process.returncode:
        raise RuntimeError(process.stderr.strip() or 'pdfplumber extraction failed')
    return json.loads((output/'layout.json').read_text(encoding='utf-8'))


def candidates(source_map, layout):
    tables, images, captions = [], [], []
    for page in layout['pages']:
        tables.extend({'page': page['page'], **item} for item in page.get('candidate_tables', []))
        images.extend({'page': page['page'], **item} for item in page.get('candidate_images', []))
    for block in source_map['blocks']:
        if block['type'] in ('figure_caption_candidate', 'table_caption_candidate'):
            captions.append({'id': block['id'], 'type': block['type'], 'locator': block['locator'],
                             'text': block['text'], 'verification': 'unverified'})
    return tables, images, captions


def markdown(source_map):
    lines = ['# PDF 文本与来源位置', '', '以下文本、顺序和结构为候选结果，需要对照原页核查。', '']
    last_page = None
    for block in source_map['blocks']:
        loc = block['locator']
        if loc['page'] != last_page:
            lines.extend((f"## PDF 第 {loc['page']} 页", ''))
            last_page = loc['page']
        flags = ', '.join(block['flags']) if block['flags'] else 'unverified'
        lines.extend((f"### {block['id']} · {block['type']} · {block['source_engine']}", '',
                      f"位置 {loc['bbox']}；标记 {flags}", ''))
        lines.extend('> ' + line for line in block['text'].splitlines())
        lines.append('')
    return '\n'.join(lines) + '\n'


def _process(pdf, output, case_id, pages_arg, engine):
    if not pdf.is_file():
        raise FileNotFoundError('Input PDF does not exist.')
    selected = parse_page_ranges(pages_arg) if pages_arg else None
    output.mkdir(parents=True, exist_ok=True)
    save_json(output/'result.json', {'case_id': case_id, 'status': 'in_progress',
                                     'source': pdf.name, 'artifacts': []})
    errors, primary, primary_engine = [], None, None
    with tempfile.TemporaryDirectory(prefix='.pdf-work-', dir=output) as temporary:
        work = Path(temporary)
        if engine in ('auto', 'pdfplumber'):
            try:
                primary = try_pdfplumber(pdf, work/'pdfplumber', pages_arg)
                primary_engine = 'pdfplumber'
                for name in ('layout.json', 'raw_pages.txt'):
                    target = output/'engines'/'pdfplumber'/name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(work/'pdfplumber'/name, target)
            except (OSError, RuntimeError, ValueError) as exc:
                errors.append({'engine': 'pdfplumber', 'reason': str(exc)})
                if engine == 'pdfplumber':
                    raise RuntimeError(str(exc)) from exc
        if engine == 'pymupdf' or (engine == 'auto' and primary is None):
            try:
                primary = extract_mupdf.extract(pdf, selected)
                primary_engine = 'pymupdf'
                (work/'pymupdf').mkdir(exist_ok=True)
                write_outputs(work/'pymupdf', primary)
            except (OSError, RuntimeError, ValueError) as exc:
                raise RuntimeError(f'No usable primary PDF extractor: {exc}') from exc
        for page in primary['pages']:
            page.setdefault('source_engine', primary_engine)
        fallback_pages = [p for p in primary['pages'] if p['source_engine'] == 'pdfplumber' and fallback_reason(p)]
        if engine == 'auto' and fallback_pages:
            try:
                alternate = extract_mupdf.extract(pdf, [p['page'] for p in fallback_pages])
                (work/'pymupdf').mkdir(exist_ok=True)
                write_outputs(work/'pymupdf', alternate)
                alternatives = {p['page']: p for p in alternate['pages']}
                selected_rows = []
                for page in primary['pages']:
                    if page['page'] not in alternatives:
                        selected_rows.append(page)
                        continue
                    alt = alternatives[page['page']]
                    why = fallback_reason(page)
                    chosen = can_replace(page, alt, why)
                    decision = {'reason': why, 'pdfplumber': quality(page), 'pymupdf': quality(alt),
                                'chosen': 'pymupdf' if chosen else 'pdfplumber',
                                'review_required': True}
                    if chosen:
                        copy_table_locations(page, alt)
                        alt['selection'] = decision
                        selected_rows.append(alt)
                    else:
                        page['selection'] = decision
                        selected_rows.append(page)
                primary['pages'] = selected_rows
                primary['warnings'].append('Some pages used a comparison of extraction engines; selection is a review candidate.')
            except (OSError, RuntimeError, ValueError, ImportError) as exc:
                errors.append({'engine': 'pymupdf', 'reason': str(exc)})
                primary['warnings'].append('Alternate extractor unavailable or failed; review flagged pages.')
                for page in fallback_pages:
                    page['selection'] = {'reason': fallback_reason(page), 'pdfplumber': quality(page),
                                         'chosen': 'pdfplumber', 'alternate': 'unavailable',
                                         'review_required': True}
        if (work/'pymupdf'/'layout.json').is_file():
            target = output/'engines'/'pymupdf'
            target.mkdir(parents=True, exist_ok=True)
            for name in ('layout.json', 'raw_pages.txt'):
                shutil.copyfile(work/'pymupdf'/name, target/name)
    source_map = from_layout(primary)
    tables, images, captions = candidates(source_map, primary)
    write_outputs(output, primary)
    save_json(output/'source_map.json', source_map)
    atomic(output/'document.md', markdown(source_map))
    save_json(output/'tables.json', {'source_sha256': primary['source_sha256'], 'tables': tables,
                                    'notice': 'Candidate cells and merges require visual verification.'})
    save_json(output/'figures.json', {'source_sha256': primary['source_sha256'], 'images': images,
                                     'captions': captions,
                                     'notice': 'Image boxes omit vector-only figures; captions are candidates.'})
    artifacts = ['layout.json', 'raw_pages.txt', 'source_map.json', 'document.md', 'tables.json', 'figures.json']
    result = {'case_id': case_id, 'status': 'partial', 'source': pdf.name,
              'source_sha256': primary['source_sha256'], 'page_count': primary['page_count'],
              'selected_pages': selected, 'artifacts': artifacts, 'coverage': source_map['coverage'],
              'engine_selection': [{'page': p['page'], 'engine': p.get('source_engine'), 'decision': p.get('selection')}
                                   for p in primary['pages']],
              'uncertainties': ['All extracted text, ordering, captions, tables and math require comparison with the source PDF.',
                                'Pages without usable text require OCR if available.'],
              'engine_errors': errors}
    save_json(output/'result.json', result)
    return result


def publish_latest(path, value, protected):
    """Publish a pointer only when the target is absent or is our own generated result."""
    if path.resolve() in protected or path.is_symlink():
        return False
    if path.exists():
        try:
            previous = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError, UnicodeError):
            return False
        if not isinstance(previous, dict) or previous.get('producer') != PRODUCER:
            return False
    save_json(path, value)
    return True


def run(pdf, output, case_id, pages_arg, engine, protected_paths=(), initial_error=None):
    """Create an isolated run and publish only its own result.json as the latest record."""
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    runs = output/'runs'
    if runs.is_symlink():
        raise ValueError('The runs directory is a symbolic link.')
    runs.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix='run-', dir=runs))
    rel = run_dir.relative_to(output).as_posix()
    protected = {pdf.resolve(), *(path.resolve() for path in protected_paths)}
    legacy = [name for name in LEGACY_FILES if (output/name).exists()]
    base = {'producer': PRODUCER, 'case_id': case_id, 'status': 'in_progress', 'source': pdf.name,
            'run_directory': rel, 'result_path': rel+'/result.json', 'artifacts': [],
            'untouched_existing_paths': legacy}
    save_json(run_dir/'result.json', base)
    published = publish_latest(output/'result.json', base, protected)
    try:
        if initial_error:
            raise ValueError(initial_error)
        result = _process(pdf, run_dir, case_id, pages_arg, engine)
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        result = {'case_id': case_id, 'status': 'failed', 'source': pdf.name,
                  'artifacts': [], 'uncertainties': [str(exc)], 'engine_selection': []}
    result.update(producer=PRODUCER, run_directory=rel, result_path=rel+'/result.json',
                  untouched_existing_paths=legacy)
    result['artifacts'] = [rel+'/'+path for path in result['artifacts']]
    result['engine_outputs'] = {name: rel+'/engines/'+name+'/layout.json' for name in ('pdfplumber','pymupdf')
                                if (run_dir/'engines'/name/'layout.json').is_file()}
    if legacy:
        result['uncertainties'].append('Existing files at the output root were untouched; use only this run directory.')
    if not published:
        result['uncertainties'].append('Top-level result.json is not owned by this parser or is an input; use result_path.')
    result['top_level_result_written'] = published
    save_json(run_dir/'result.json', result)
    if published and not publish_latest(output/'result.json', result, protected):
        result['top_level_result_written'] = False
        result['uncertainties'].append('Top-level result.json changed during processing; use result_path.')
        save_json(run_dir/'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--case-id')
    parser.add_argument('--case-json', type=Path, help='Read case_id with its original JSON type.')
    parser.add_argument('--pages', help='Optional PDF page indices such as 1-3,5.')
    parser.add_argument('--engine', choices=('auto', 'pdfplumber', 'pymupdf'), default='auto')
    args = parser.parse_args()
    case_id = args.case_id or (None if args.case_json else args.pdf.stem)
    initial_error = None
    try:
        if args.case_json:
            if args.case_id is not None:
                raise ValueError('Use either --case-id or --case-json.')
            case = json.loads(args.case_json.read_text(encoding='utf-8-sig'))
            if not isinstance(case, dict) or 'case_id' not in case:
                raise ValueError('Case JSON must contain case_id.')
            case_id = case['case_id']
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        initial_error = str(exc)
    try:
        result = run(args.pdf, args.output_dir, case_id, args.pages, args.engine,
                     [args.case_json] if args.case_json else (), initial_error)
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        print('PDF parse failed before an isolated run could be created: ' + str(exc), file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps({'case_id': case_id, 'status': result['status'], 'pages': len(result['engine_selection']),
                      'output': str(args.output_dir), 'result_path': result['result_path'],
                      'top_level_result_written': result['top_level_result_written']}, ensure_ascii=False))
    if result['status'] == 'failed':
        print('PDF parse failed: ' + '; '.join(result['uncertainties']), file=sys.stderr)
        raise SystemExit(2)
    if not result['top_level_result_written']:
        print('Top-level result.json was preserved; read the current result_path.', file=sys.stderr)
        raise SystemExit(3)


if __name__ == '__main__':
    main()
