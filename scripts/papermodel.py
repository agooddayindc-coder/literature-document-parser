#!/usr/bin/env python3
"""Reconstruct a scholarly PDF into a source-located paper model.

Every paragraph, heading, table, figure, equation and reference keeps a page and
a bounding box. Running heads, page numbers and footnotes are separated from the
body instead of being mixed into it, and anything not determined stays marked.
"""
import hashlib
import json
import re
import statistics
from collections import Counter, defaultdict

import layout
import tables as tablelib

PRODUCER = 'literature-document-parser/3.0'

REFERENCE_HEADING = re.compile(r'^\s*(references|bibliography|literature cited|参考文献)\s*[:：]?\s*$', re.IGNORECASE)
ABSTRACT_HEADING = re.compile(r'^\s*(abstract|summary|摘要)\s*[:：]?\s*$', re.IGNORECASE)
KEYWORDS_RE = re.compile(r'^\s*(key\s*words?|关键词)\s*[:：]\s*(.+)$', re.IGNORECASE)
DOI_RE = re.compile(r'\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b')
ENTRY_START = re.compile(
    r'^\s*(?:\[\d{1,3}\]|\(\d{1,3}\)|\d{1,3}[.)]\s|[A-Z][A-Za-z\-\u00c0-\u024f\']+,\s+'
    r'(?:[A-Z]\.|[A-Z][a-z]+)|[A-Z][A-Za-z\-\u00c0-\u024f\']+\s+[A-Z]\.)')
YEAR_RE = re.compile(r'\b((?:1[6-9]|20)\d{2})[a-z]?\b')
SUP_MARK_RE = re.compile(r'^\s*([\*\u2020\u2021\u00a7\u00b6#\d]{1,3})\s*(?=[A-Za-z\u4e00-\u9fff(])')
CONTINUED_RE = re.compile(r'(?i)^\s*cont(inued|\u2019d)?\.?\s*$')
INSTITUTION_TOKENS = ('university', 'institute', 'department', 'laboratory', 'hospital',
                      'college', 'academy', 'centre', 'center', 'school of', 'faculty',
                      'universität', 'université', '大学', '学院', '研究所')


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def parse_pages(spec, page_count=None):
    if not spec:
        return None
    selected = set()
    for piece in str(spec).split(','):
        piece = piece.strip()
        if re.fullmatch(r'\d+', piece):
            selected.add(int(piece))
        elif re.fullmatch(r'\d+-\d+', piece):
            start, end = map(int, piece.split('-'))
            if end < start or end - start > 5000:
                raise ValueError('Invalid page range: ' + piece)
            selected.update(range(start, end + 1))
        else:
            raise ValueError('Use page numbers such as 1-3,5: ' + piece)
    if not selected or min(selected) < 1:
        raise ValueError('Page numbers are 1-based and must be positive.')
    if page_count and max(selected) > page_count:
        raise ValueError(f'Requested page {max(selected)} exceeds {page_count} pages.')
    return sorted(selected)


def _nonspace(text):
    return sum(1 for char in text if not char.isspace())


def _sample_body_size(pdf, pages):
    counter = Counter()
    for page_no in pages:
        try:
            page = pdf.pages[page_no - 1]
        except IndexError:
            continue
        for char in page.chars:
            if char.get('upright', True) and (char.get('text') or '').strip():
                size = char.get('size') or 0
                if size:
                    counter[round(size * 2) / 2] += len(char['text'])
        if sum(counter.values()) > 60000:
            break
    return counter.most_common(1)[0][0] if counter else 10.0


def _page_rules(page):
    rules = []
    for item in getattr(page, 'lines', []) or []:
        try:
            box = [float(item['x0']), float(item['top']), float(item['x1']), float(item['bottom'])]
        except (KeyError, TypeError, ValueError):
            continue
        if box[2] - box[0] > page.width * 0.12 and abs(box[3] - box[1]) < 2.5 and box[1] > page.height * 0.45:
            rules.append([layout.r1(v) for v in box])
    return rules


def _merge_wide_rows(lines, page_height, body_size):
    """Titles, author lines and running heads read across the page, not per column."""
    if len(lines) < 2:
        return lines
    anchor = min([line['bbox'][1] for line in lines
                  if line['role'] == 'heading' and line['bbox'][1] > page_height * 0.08], default=None)
    if anchor is None:
        anchor = min([line['bbox'][1] for line in lines
                      if line['role'] == 'body' and len(line['text']) > 90], default=page_height)
    wide, narrow = [], []
    for line in lines:
        if line['role'] in ('table_line', 'figure_text'):
            narrow.append(line)
        elif line['bbox'][1] < page_height * 0.08 or line['bbox'][3] <= anchor:
            wide.append(line)
        else:
            narrow.append(line)
    groups = defaultdict(list)
    for line in wide:
        groups[round(line['bbox'][1] / max(4.0, body_size * 0.45))].append(line)
    merged = []
    for group in groups.values():
        if len(group) == 1:
            merged.append(group[0])
            continue
        group.sort(key=lambda line: line['bbox'][0])
        record = dict(group[0])
        record['text'] = ' '.join(part['text'].strip() for part in group if part['text'].strip())
        record['bbox'] = [min(part['bbox'][0] for part in group), min(part['bbox'][1] for part in group),
                          max(part['bbox'][2] for part in group), max(part['bbox'][3] for part in group)]
        record['bold'] = any(part['bold'] for part in group)
        record['size'] = max(part['size'] for part in group)
        record['column'] = -1
        record['merged'] = True
        record['sup_sub'] = [mark for part in group for mark in part.get('sup_sub') or []]
        merged.append(record)
    merged.extend(narrow)
    for number, line in enumerate(sorted(merged, key=lambda l: (l['bbox'][1], l['bbox'][0])), 1):
        line['id'] = f'l{number:04d}'
    return merged


def _attach_small_text(page, body_size):
    """Captions, legends and panel labels are set smaller than the body text."""
    small = [line for line in page['lines']
             if line['role'] == 'body' and (line['size'] or body_size) <= body_size * 0.93]
    if not small:
        return
    reference_like = sum(1 for line in page['lines']
                         if re.match(r'^\s*(\[\d{1,3}\]|\d{1,3}[.)]\s)', line['text']))
    markers = [line for line in small if re.match(r'^\([A-Za-z][).]', line['text'])]
    marker_top = min((line['bbox'][1] for line in markers), default=None)
    caption_top = min((line['bbox'][1] for line in page['lines']
                       if line['role'] == 'caption'), default=None)
    threshold = None
    if reference_like < 5:
        threshold = min([value for value in (marker_top, caption_top) if value is not None], default=None)
    for line in small:
        target = None
        for figure in page['figures']:
            box = figure['bbox']
            if (box[0] - 25 <= line['bbox'][0] and line['bbox'][2] <= box[2] + 25
                    and box[3] - 4 <= line['bbox'][1] <= box[3] + 330):
                target = figure
                break
        if threshold is not None and line['bbox'][1] >= threshold - 2:
            line['role'] = 'caption_line'
        elif target is not None:
            line['role'] = 'figure_text'
            target.setdefault('label_text_ids', []).append(line['id'])


def _absorb_below_caption(page, body_size):
    """A caption printed at body size continues below its label on the same page."""
    captions = [line for line in page['lines'] if line['role'] == 'caption']
    for caption in captions:
        box = caption['bbox']
        for line in page['lines']:
            if line['role'] != 'body' or line['bbox'][1] < box[1] - 2:
                continue
            text = line['text'].strip()
            small = (line['size'] or body_size) <= body_size * 0.98
            near = line['bbox'][1] - box[3] <= body_size * 1.4
            if not (small or near):
                continue
            overlap = min(box[2], line['bbox'][2]) - max(box[0], line['bbox'][0])
            narrower = min(box[2] - box[0], line['bbox'][2] - line['bbox'][0]) or 1
            if overlap / narrower > 0.35:
                line['role'] = 'caption_line'


def _page_model(page, page_no, body_size, table_mode, max_tables, first_page=False):
    words = layout.words_of(page)
    columns, gutters = layout.detect_columns(words, page.width, page.height, body_size)
    lines = layout.build_lines(words, columns, body_size)
    column_left = {col['index']: col['x0'] for col in columns}
    caption_hint = any(layout.CAPTION_RE.match(line['text']) for line in lines)
    table_hint = any(layout.CAPTION_RE.match(line['text'])
                     and re.match(r'^\s*(table|表)', line['text'], re.IGNORECASE) for line in lines)
    area = page.width * page.height

    raw_tables = []
    primitives = (len(getattr(page, 'lines', []) or []) + len(getattr(page, 'rects', []) or [])
                  + len(getattr(page, 'curves', []) or []))
    if table_mode != 'off' and (table_hint or primitives >= 4):
        raw_tables = tablelib.find_tables(page, table_hint=table_hint, max_tables=max_tables)
    fallback = []
    if not raw_tables and table_hint and table_mode != 'off':
        caption_line = next((line for line in lines
                             if re.match(r'^\s*(table|表)', line['text'], re.IGNORECASE)
                             and layout.CAPTION_RE.match(line['text'])), None)
        if caption_line:
            record = tablelib.from_words(page, caption_line['bbox'])
            if record:
                record.update(page=page_no, id=f'p{page_no}-t1',
                              caption=caption_line['text'], caption_bbox=caption_line['bbox'])
                fallback.append(record)
    table_boxes = [[layout.r1(v) for v in table.bbox] for table in raw_tables]
    table_boxes += [record['bbox'] for record in fallback]

    images = [box for box in layout.image_boxes(page, area)
              if not any(layout._overlaps(box, tbox, 0.55) for tbox in table_boxes)]
    vectors = [box for box in layout.vector_boxes(page, area, excluded=table_boxes + images)
               if (box[2] - box[0]) * (box[3] - box[1]) < area * 0.65]
    figures = [{'id': None, 'kind': 'image', 'bbox': box, 'page': page_no} for box in images]
    for box in vectors:
        if any(layout._overlaps(box, item['bbox'], 0.45) for item in figures):
            continue
        figures.append({'id': None, 'kind': 'vector', 'bbox': box, 'page': page_no})
    figures.sort(key=lambda item: (item['bbox'][1], item['bbox'][0]))

    title_size = None
    if first_page:
        candidates = [line for line in lines if line['bbox'][1] < page.height * 0.32
                      and len(line['text']) >= 15
                      and sum(char.isalpha() for char in line['text']) > 5]
        title_size = max((line['size'] or body_size for line in candidates), default=None)
    for line in lines:
        role = layout.classify_line(line, page_no, page.height, body_size,
                                    column_left.get(line['column'], columns[0]['x0']),
                                    first_page=first_page, title_size=title_size)
        centre = ((line['bbox'][0] + line['bbox'][2]) / 2, (line['bbox'][1] + line['bbox'][3]) / 2)
        if any(layout._inside(centre, box) for box in table_boxes):
            role = 'table_line'
        elif CONTINUED_RE.match(line['text']) and table_boxes:
            role = 'table_line'
        elif any(layout._inside(centre, item['bbox']) for item in figures):
            if (line['size'] or body_size) < body_size * 0.92 or len(line['text']) <= 24:
                role = 'figure_text'
        line['role'] = role

    lines = _merge_wide_rows(lines, page.height, body_size)
    for line in lines:
        if line.get('merged'):
            line['role'] = layout.classify_line(line, page_no, page.height, body_size,
                                                columns[0]['x0'], first_page=first_page,
                                                title_size=title_size)
    reference_like = [line for line in lines
                      if re.match(r'^\s*(\[\d{1,3}\]|\d{1,3}\.\s+[A-Z])', line['text'])]
    if len(reference_like) >= 5 and all((line['size'] or body_size) <= body_size * 0.95
                                       for line in reference_like):
        for line in reference_like:
            line['role'] = 'reference_line'
    shell = {'lines': lines, 'figures': figures}
    _attach_small_text(shell, body_size)
    _absorb_below_caption(shell, body_size)

    for index, figure in enumerate(figures, 1):
        figure['id'] = f'p{page_no}-f{index}'
    tables = list(fallback)
    for index, table in enumerate(raw_tables, 1):
        record = tablelib.build(table, page_no)
        record['id'] = f'p{page_no}-t{index}'
        tables.append(record)

    return {'page': page_no, 'width': layout.r1(page.width), 'height': layout.r1(page.height),
            'rotation': getattr(page, 'rotation', 0), 'columns': columns, 'gutters': gutters,
            'lines': lines, 'tables': tables, 'figures': figures, 'rules': _page_rules(page),
            'sparse': sum(len(line['text']) for line in lines) < 60,
            'replacement_characters': sum(line['text'].count('\ufffd') for line in lines),
            'rotated_characters': sum(1 for char in page.chars if not char.get('upright', True))}


def _mark_marginalia(pages, body_size):
    top_hits, bottom_hits = Counter(), Counter()
    for page in pages:
        for line in page['lines']:
            if line['role'] in ('table_line', 'figure_text', 'title', 'affiliation'):
                continue
            box = line['bbox']
            if box[3] < page['height'] * 0.075:
                top_hits[layout.fingerprint(line['text'])] += 1
            elif box[1] > page['height'] * 0.925:
                bottom_hits[layout.fingerprint(line['text'])] += 1
    for page in pages:
        height = page['height']
        rule_tops = [rule[1] for rule in page['rules']]
        for line in page['lines']:
            if line['role'] in ('table_line', 'figure_text', 'title'):
                continue
            text = line['text'].strip()
            box = line['bbox']
            if layout.PAGE_NUMBER_RE.match(text) and (box[1] > height * 0.85 or box[3] < height * 0.1):
                line['role'] = 'page_number'
                continue
            if box[3] < height * 0.05 and len(text) <= 120 and not line['role'] == 'title':
                line['role'] = 'running_head'
                continue
            if box[1] > height * 0.95 and len(text) <= 40:
                line['role'] = 'running_footer'
                continue
            if box[3] < height * 0.075 and top_hits[layout.fingerprint(text)] >= 2:
                line['role'] = 'running_head'
                continue
            if box[1] > height * 0.925 and bottom_hits[layout.fingerprint(text)] >= 2:
                line['role'] = 'running_footer'
                continue
            small = (line['size'] or body_size) <= body_size * 0.94
            below_rule = any(box[1] >= top - 1 for top in rule_tops) and box[1] > height * 0.6
            marked = bool(SUP_MARK_RE.match(text)) and box[1] > height * 0.55
            if small and (below_rule or marked):
                line['role'] = 'footnote'


def _order(page):
    keep = [line for line in page['lines']
            if line['role'] not in ('running_head', 'running_footer', 'page_number',
                                    'footnote', 'table_line', 'figure_text')]
    elements = ([{'kind': 'table', 'id': table['id'], 'bbox': table['bbox']} for table in page['tables']]
                + [{'kind': 'figure', 'id': figure['id'], 'bbox': figure['bbox']}
                   for figure in page['figures']])
    ordered = layout.order_items(keep, elements, page['columns'], page['height'])
    for position, item in enumerate(ordered, 1):
        if item['kind'] == 'line':
            for line in keep:
                if line['id'] == item['ref']:
                    line['order'] = position
                    break
        else:
            collection = page['tables'] if item['kind'] == 'table' else page['figures']
            for element in collection:
                if element['id'] == item['ref']:
                    element['order'] = position
    page['order'] = [item['ref'] for item in ordered]


def _column_left(lines):
    values = defaultdict(list)
    for line in lines:
        if line['role'] == 'body' and len(line['text']) >= 20:
            values[line['column']].append(line['bbox'][0])
    return {column: statistics.median(items) for column, items in values.items() if len(items) >= 3}


def _starts_paragraph(line, previous, left, body_size, column_right):
    if previous is None or previous['column'] != line['column']:
        return True
    gap = line['bbox'][1] - previous['bbox'][3]
    if gap < -1 or gap > body_size * 1.1:
        return True
    if line['bbox'][0] - left > max(4.0, body_size * 0.55):
        return True
    short = (column_right - previous['bbox'][2]) > max(10.0, body_size * 0.9)
    return short and bool(re.search(r'[.!?;:。！？；：][)\]"”’]*\s*$', previous['text']))


def _append_text(text, addition):
    if re.search(r'[A-Za-z]-$', text) and addition[:1].islower():
        return text[:-1] + addition
    if layout.has_cjk(text[-1:]) or layout.has_cjk(addition[:1]):
        return text + addition
    return text + ' ' + addition


def _blocks(pages, body_size):
    blocks = []
    for page in pages:
        lines = sorted([line for line in page['lines'] if 'order' in line], key=lambda l: l['order'])
        lefts = _column_left(lines)
        rights = {}
        for column in page['columns']:
            members = [line['bbox'][2] for line in lines
                       if line['column'] == column['index'] and line['role'] == 'body']
            rights[column['index']] = max(members) if members else column['x1']
        current = None
        for line in lines:
            role = line['role']
            if role == 'caption_line':
                role = 'caption'
            if role in ('label', 'artifact', 'contact'):
                current = None
                continue
            if role in ('heading', 'title', 'caption', 'equation', 'affiliation'):
                current = None
                blocks.append({'type': role, 'text': line['text'], 'page': page['page'],
                               'bbox': list(line['bbox']), 'line_ids': [line['id']],
                               'column': line['column'], 'order': line['order'],
                               'size': line['size'], 'bold': line['bold'],
                               'sup_sub': line['sup_sub'], 'pages': [page['page']]})
                continue
            if role != 'body':
                continue
            left = lefts.get(line['column'], page['columns'][0]['x0'] if page['columns'] else 0)
            right = rights.get(line['column'], page['width'])
            if current is None or _starts_paragraph(line, current['_last'], left, body_size, right):
                current = {'type': 'paragraph', 'text': line['text'], 'page': page['page'],
                           'bbox': list(line['bbox']), 'line_ids': [line['id']],
                           'column': line['column'], 'order': line['order'], 'size': line['size'],
                           'bold': line['bold'], 'pages': [page['page']], '_last': line,
                           'cross_page': False}
                blocks.append(current)
            else:
                current['text'] = _append_text(current['text'], line['text'])
                current['bbox'] = [min(current['bbox'][0], line['bbox'][0]),
                                   min(current['bbox'][1], line['bbox'][1]),
                                   max(current['bbox'][2], line['bbox'][2]),
                                   max(current['bbox'][3], line['bbox'][3])]
                current['line_ids'].append(line['id'])
                current['_last'] = line
    for block in blocks:
        block.pop('_last', None)
    return _merge_cross_page(blocks)


def _merge_cross_page(blocks):
    merged = []
    for block in blocks:
        previous = merged[-1] if merged else None
        if (previous and block['type'] == 'paragraph' and previous['type'] == 'paragraph'
                and block['page'] == previous['pages'][-1] + 1
                and block['column'] == previous['column']
                and not re.search(r'[.!?。！？]["”’)\]]?\s*$', previous['text'])
                and re.match(r'^[a-z]', block['text'])):
            previous['text'] = _append_text(previous['text'], block['text'])
            previous['line_ids'].extend(block['line_ids'])
            previous['pages'].append(block['page'])
            previous['cross_page'] = True
            previous['bbox'] = [min(previous['bbox'][0], block['bbox'][0]),
                                min(previous['bbox'][1], block['bbox'][1]),
                                max(previous['bbox'][2], block['bbox'][2]),
                                max(previous['bbox'][3], block['bbox'][3])]
            continue
        merged.append(block)
    return merged


def _merge_multiline_blocks(blocks, body_size):
    """A wrapped heading or title is one element, not two."""
    merged = []
    for block in blocks:
        previous = merged[-1] if merged else None
        if (previous and block['type'] in ('heading', 'title') and previous['type'] == block['type']
                and block['page'] == previous['page'] and block['column'] == previous['column']
                and abs((block['size'] or 0) - (previous['size'] or 0)) <= 1.0
                and block['bbox'][1] - previous['bbox'][3] <= body_size * 0.9
                and not re.search(r'[.:;]$', previous['text'].strip())
                and (block['type'] == 'title' or block['text'][:1].islower()
                     or block['text'][:1] in '(-–—' or layout.has_cjk(block['text'][:1]))):
            joiner = '' if (layout.has_cjk(previous['text'][-1:]) or previous['text'].endswith('-')) else ' '
            previous['text'] = previous['text'].rstrip('-') + joiner + block['text']
            previous['line_ids'].extend(block['line_ids'])
            previous['bbox'] = [min(previous['bbox'][0], block['bbox'][0]),
                                min(previous['bbox'][1], block['bbox'][1]),
                                max(previous['bbox'][2], block['bbox'][2]),
                                max(previous['bbox'][3], block['bbox'][3])]
            continue
        merged.append(block)
    return merged


def _absorb_caption_tails(blocks, body_size):
    """Panel descriptions and wrapped caption lines belong to the caption, not the body."""
    merged, index = [], 0
    while index < len(blocks):
        block = blocks[index]
        merged.append(block)
        if block['type'] != 'caption':
            index += 1
            continue
        cursor = index + 1
        while cursor < len(blocks):
            candidate = blocks[cursor]
            if (candidate['type'] != 'paragraph' or candidate['page'] != block['page']
                    or candidate['column'] != block['column']):
                break
            gap = candidate['bbox'][1] - block['bbox'][3]
            if gap < -2 or gap > body_size * 2.4:
                break
            small = (candidate['size'] or body_size) <= body_size * 1.02
            panel = bool(re.match(r'^\([A-Za-z]\)', candidate['text']))
            if small and (panel or len(candidate['text']) <= 140):
                block['text'] = _append_text(block['text'], candidate['text'])
                block['line_ids'].extend(candidate['line_ids'])
                block['bbox'] = [min(block['bbox'][0], candidate['bbox'][0]),
                                 min(block['bbox'][1], candidate['bbox'][1]),
                                 max(block['bbox'][2], candidate['bbox'][2]),
                                 max(block['bbox'][3], candidate['bbox'][3])]
                cursor += 1
                continue
            break
        index = cursor
    return merged


def _merge_caption_fragments(blocks):
    merged = []
    for block in blocks:
        previous = merged[-1] if merged else None
        if (previous and block['type'] == 'caption' and previous['type'] == 'caption'
                and block['page'] == previous['page']
                and not layout.CAPTION_RE.match(block['text'])
                and block['bbox'][1] - previous['bbox'][3] < 460):
            overlap = min(previous['bbox'][2], block['bbox'][2]) - max(previous['bbox'][0], block['bbox'][0])
            narrower = min(previous['bbox'][2] - previous['bbox'][0],
                           block['bbox'][2] - block['bbox'][0]) or 1
            if overlap / narrower > 0.4:
                previous['text'] = _append_text(previous['text'], block['text'])
                previous['line_ids'].extend(block['line_ids'])
                previous['bbox'] = [min(previous['bbox'][0], block['bbox'][0]),
                                    min(previous['bbox'][1], block['bbox'][1]),
                                    max(previous['bbox'][2], block['bbox'][2]),
                                    max(previous['bbox'][3], block['bbox'][3])]
                continue
        merged.append(block)
    return merged


def _heading_level(text, size, body_size):
    match = re.match(r'^\s*(\d{1,2}(?:\.\d{1,2}){0,3})[.\s]', text)
    if match and len(match.group(1)) <= 6:
        return min(4, match.group(1).count('.') + 1)
    bare = text.strip().casefold().strip(' .:0123456789')
    if bare in layout.SECTION_WORDS:
        return 1
    letters = [char for char in text if char.isalpha()]
    if letters and all(char.isupper() for char in letters) and len(text) <= 60:
        return 1
    return 2 if size >= body_size * 1.25 else 3


def _sections(blocks, body_size):
    root = {'id': 's0000', 'level': 0, 'title': 'Document', 'children': [], 'paragraphs': []}
    stack, counter = [root], 0
    for block in blocks:
        if block['type'] != 'heading':
            if block['type'] == 'paragraph' and stack[-1] is not root:
                stack[-1]['paragraphs'].append(block)
            continue
        level = _heading_level(block['text'], block['size'] or body_size, body_size)
        counter += 1
        node = {'id': f's{counter:04d}', 'level': level, 'title': block['text'].strip(),
                'number': (re.match(r'^\s*(\d{1,2}(?:\.\d{1,2}){0,3})', block['text'].strip()) or [None, None])[1]
                if re.match(r'^\s*\d', block['text']) else None,
                'page': block['page'], 'bbox': block['bbox'], 'line_ids': block['line_ids'],
                'paragraphs': [], 'children': []}
        while len(stack) > 1 and stack[-1]['level'] >= level:
            stack.pop()
        stack[-1]['children'].append(node)
        stack.append(node)
    return root


def _flatten(section):
    yield section
    for child in section['children']:
        yield from _flatten(child)


def _captions(blocks):
    captions = []
    for block in blocks:
        if block['type'] != 'caption':
            continue
        match = re.match(r'^\s*(fig(?:ure)?|table|图|表)\s*\.?\s*([0-9]{1,3}[A-Za-z]?|[IVX]{1,5}|[一二三四五六七八九十]{1,3})',
                         block['text'], re.IGNORECASE)
        block['label'] = match.group(1).casefold() if match else ''
        block['number'] = match.group(2) if match else None
        block['is_table'] = block['label'] in ('table', '表')
        captions.append(block)
    return captions


def _attach_captions(pages, captions):
    for page in pages:
        for table in page['tables']:
            candidates = [caption for caption in captions
                          if caption['page'] == page['page'] and caption['is_table']]
            above = sorted([c for c in candidates if c['bbox'][3] <= table['bbox'][1] + 2
                            and table['bbox'][1] - c['bbox'][3] < 70],
                           key=lambda c: table['bbox'][1] - c['bbox'][3])
            below = sorted([c for c in candidates if c['bbox'][1] >= table['bbox'][3] - 2
                            and c['bbox'][1] - table['bbox'][3] < 40],
                           key=lambda c: c['bbox'][1] - table['bbox'][3])
            chosen = (above or below)
            if chosen:
                caption = chosen[0]
                table['caption'] = caption['text']
                table['caption_bbox'] = caption['bbox']
                table['caption_line_ids'] = caption['line_ids']
                table['label'] = _caption_label(caption)
        for figure in page['figures']:
            candidates = [caption for caption in captions
                          if caption['page'] == page['page'] and not caption['is_table']]
            below = sorted([c for c in candidates if c['bbox'][1] >= figure['bbox'][3] - 2
                            and c['bbox'][1] - figure['bbox'][3] < 60],
                           key=lambda c: c['bbox'][1] - figure['bbox'][3])
            above = sorted([c for c in candidates if c['bbox'][3] <= figure['bbox'][1] + 2
                            and figure['bbox'][1] - c['bbox'][3] < 40],
                           key=lambda c: figure['bbox'][1] - c['bbox'][3])
            chosen = (below or above)
            if chosen:
                caption = chosen[0]
                figure['caption'] = caption['text']
                figure['caption_bbox'] = caption['bbox']
                figure['caption_line_ids'] = caption['line_ids']
                figure['label'] = _caption_label(caption)
    return pages


def _caption_label(caption):
    prefix = caption['label'].title() if caption['label'].isascii() else caption['label']
    return f"{prefix} {caption['number'] or ''}".strip()


def _merge_table_continuations(pages):
    previous = None
    for page in pages:
        for table in page['tables']:
            if previous and page['page'] == previous['page'] + 1 and table['n_cols'] == previous['n_cols']:
                caption = (table.get('caption') or '').casefold()
                continued = 'continued' in caption or '续' in caption
                header = tablelib.caption_matches(previous['rows'][0] if previous['rows'] else [],
                                                  table['rows'][0] if table['rows'] else [])
                if (continued or header) and table['bbox'][1] < page['height'] * 0.32:
                    offset = len(previous['rows'])
                    previous['rows'].extend(table['rows'])
                    for cell in table['cells']:
                        cell['row'] += offset
                        previous['cells'].append(cell)
                    previous['n_rows'] = len(previous['rows'])
                    previous['html'] = tablelib.to_html(previous['rows'], previous['cells'], previous['n_cols'])
                    previous['markdown'] = tablelib.to_markdown(previous['rows'])
                    previous.setdefault('continued_on_pages', []).append(page['page'])
                    table['merged_into'] = previous['id']
            if not table.get('merged_into'):
                previous = table
    return pages


def _equations(blocks, body_size):
    equations, current = [], None
    for block in blocks:
        if block['type'] != 'equation':
            current = None
            continue
        match = layout.EQ_NUMBER_RE.search(block['text'])
        number = match.group(1) if match else None
        text = layout.EQ_NUMBER_RE.sub('', block['text']).strip() if match else block['text']
        if (current and current['page'] == block['page'] and number is None
                and block['bbox'][1] - current['bbox'][3] < body_size * 1.2
                and block['column'] == current['column']):
            current['text'] += ' ' + text
            current['line_ids'].extend(block['line_ids'])
            current['bbox'] = [min(current['bbox'][0], block['bbox'][0]),
                               min(current['bbox'][1], block['bbox'][1]),
                               max(current['bbox'][2], block['bbox'][2]),
                               max(current['bbox'][3], block['bbox'][3])]
            continue
        current = {'id': f'e{len(equations) + 1:03d}', 'number': number, 'page': block['page'],
                   'bbox': list(block['bbox']), 'text': text, 'raw': block['text'],
                   'line_ids': list(block['line_ids']), 'column': block['column'],
                   'sup_sub': block.get('sup_sub') or [],
                   'symbols': sorted({char for char in block['text'] if char in layout.MATH_CHARS}),
                   'unresolved_glyphs': sorted(set(re.findall(r'\(cid:\d+\)', block['text']))),
                   'symbol_status': ('partially_unresolved'
                                     if '(cid:' in block['text'] else 'text_layer')}
        equations.append(current)
    return equations


def _join_lines(lines):
    text = ''
    for line in lines:
        text = _append_text(text, line['text'].strip()) if text else line['text'].strip()
    return text


def _collect_references(pages):
    start = None
    for page in pages:
        for line in sorted(page['lines'], key=lambda l: l.get('order', 0)):
            if line['role'] == 'heading' and REFERENCE_HEADING.match(line['text']):
                start = (page['page'], line.get('order', 0))
                break
        if start:
            break
    if not start:
        runs = []
        for page in pages:
            for line in sorted(page['lines'], key=lambda l: l.get('order', 0)):
                if line['role'] == 'reference_line':
                    runs.append(dict(line, page=page['page']))
        return _split_references(runs) if len(runs) >= 5 else []
    lines = []
    for page in pages:
        if page['page'] < start[0]:
            continue
        for line in sorted(page['lines'], key=lambda l: l.get('order', 0)):
            if page['page'] == start[0] and line.get('order', 0) <= start[1]:
                continue
            if line['role'] == 'heading':
                return _split_references(lines)
            if line['role'] in ('running_head', 'running_footer', 'page_number', 'footnote',
                                'table_line', 'figure_text', 'caption_line', 'caption',
                                'label', 'artifact', 'contact'):
                continue
            lines.append(dict(line, page=page['page']))
    return _split_references(lines)


def _split_references(lines):
    entries, current = [], []
    for line in lines:
        text = line['text'].strip()
        if not text:
            continue
        if ENTRY_START.match(text) and current:
            entries.append(current)
            current = []
        current.append(line)
    if current:
        entries.append(current)
    records = []
    for group in entries:
        text = _join_lines(group)
        if len(text) < 25:
            continue
        bracket = re.match(r'^\s*\[(\d{1,3})\]', text)
        numbered = re.match(r'^\s*(\d{1,3})[.)]\s', text)
        years = YEAR_RE.findall(text)
        doi = DOI_RE.search(text)
        records.append({'id': f'r{len(records) + 1:03d}', 'text': text,
                        'index': int(bracket.group(1)) if bracket else (int(numbered.group(1)) if numbered else None),
                        'year': int(years[-1]) if years else None,
                        'doi': doi.group(0).rstrip('.,;') if doi else None,
                        'page': group[0].get('page'),
                        'bbox': [min(line['bbox'][0] for line in group),
                                 min(line['bbox'][1] for line in group),
                                 max(line['bbox'][2] for line in group),
                                 max(line['bbox'][3] for line in group)],
                        'line_ids': [line['id'] for line in group]})
    return records


def _front_matter(blocks, pages, body_size):
    title = next((block for block in blocks if block['type'] == 'title'), None)
    authors, affiliations = [], []
    first = next((page for page in pages if title and page['page'] == title['page']), None) or \
        next((page for page in pages if page.get('lines')), None)
    if title and first and title['page'] == first['page']:
        stop = first['height']
        for line in first['lines']:
            if line['role'] in ('heading', 'affiliation') and line['bbox'][1] > title['bbox'][3]:
                stop = min(stop, line['bbox'][1])
        author_lines = [line for line in first['lines']
                        if title['bbox'][3] - 1 <= line['bbox'][1] < stop
                        and line['role'] not in ('running_head', 'running_footer', 'page_number',
                                                 'artifact', 'label', 'caption', 'title')
                        and (line['size'] or body_size) <= body_size * 1.3
                        and (',' in line['text'] or ' and ' in line['text'].casefold())]
        if author_lines:
            authors.append({'text': _join_lines(author_lines), 'page': first['page'],
                            'bbox': [min(line['bbox'][0] for line in author_lines),
                                     min(line['bbox'][1] for line in author_lines),
                                     max(line['bbox'][2] for line in author_lines),
                                     max(line['bbox'][3] for line in author_lines)],
                            'line_ids': [line['id'] for line in author_lines]})
        groups, current = [], []
        for line in first['lines']:
            if line['role'] == 'affiliation':
                current.append(line)
            elif current:
                groups.append(current)
                current = []
        if current:
            groups.append(current)
        for group in groups:
            affiliations.append({'text': _join_lines(group), 'page': first['page'],
                                 'bbox': [min(line['bbox'][0] for line in group),
                                          min(line['bbox'][1] for line in group),
                                          max(line['bbox'][2] for line in group),
                                          max(line['bbox'][3] for line in group)]})
    abstract_text, abstract_page, abstract_bbox, abstract_lines = None, None, None, []
    for index, block in enumerate(blocks):
        if block['type'] == 'heading' and ABSTRACT_HEADING.match(block['text']):
            following = []
            for candidate in blocks[index + 1:]:
                if candidate['type'] == 'heading':
                    break
                if candidate['type'] == 'paragraph':
                    following.append(candidate)
            if following:
                abstract_text = ' '.join(candidate['text'] for candidate in following)
                abstract_page = following[0]['page']
                abstract_bbox = following[0]['bbox']
                abstract_lines = [line_id for candidate in following for line_id in candidate['line_ids']]
            break
    keywords = []
    for page in pages[:4]:
        for line in page['lines']:
            match = KEYWORDS_RE.match(line['text'])
            if match:
                keywords = [item.strip() for item in re.split(r'[;；,，]', match.group(2)) if item.strip()]
                break
        if keywords:
            break
    doi = None
    for page in pages[:3]:
        for line in page['lines']:
            match = DOI_RE.search(line['text'])
            if match:
                doi = match.group(0).rstrip('.,;')
                break
        if doi:
            break
    return {'title': ({'text': title['text'], 'page': title['page'], 'bbox': title['bbox'],
                       'line_ids': title['line_ids']} if title else None),
            'authors': authors, 'affiliations': affiliations,
            'abstract': ({'text': abstract_text, 'page': abstract_page, 'bbox': abstract_bbox,
                          'line_ids': abstract_lines} if abstract_text else None),
            'keywords': keywords, 'doi': doi}


def _coverage(pages, blocks, tables):
    total = sum(len(page['lines']) for page in pages)
    assigned = sum(len(block['line_ids']) for block in blocks)
    table_lines = sum(1 for page in pages for line in page['lines'] if line['role'] == 'table_line')
    margin = sum(1 for page in pages for line in page['lines']
                 if line['role'] in ('running_head', 'running_footer', 'page_number', 'footnote'))
    figure_text = sum(1 for page in pages for line in page['lines'] if line['role'] == 'figure_text')
    other = sum(1 for page in pages for line in page['lines']
                if line['role'] in ('label', 'artifact', 'contact', 'reference_line'))
    accounted = assigned + table_lines + margin + figure_text + other
    source_characters = sum(_nonspace(line['text']) for page in pages for line in page['lines'])
    body_characters = sum(_nonspace(block['text']) for block in blocks)
    table_characters = sum(_nonspace(cell.get('text') or '') for table in tables for cell in table['cells'])
    side_characters = sum(_nonspace(line['text']) for page in pages for line in page['lines']
                          if line['role'] not in ('body', 'table_line', 'heading', 'caption',
                                                  'equation', 'title', 'affiliation'))
    return {'extracted_lines': total, 'body_block_lines': assigned, 'table_lines': table_lines,
            'marginalia_lines': margin, 'figure_label_lines': figure_text, 'metadata_lines': other,
            'accounted_lines': accounted, 'unaccounted_lines': max(0, total - accounted),
            'source_characters': source_characters, 'body_characters': body_characters,
            'table_characters': table_characters, 'side_characters': side_characters,
            'paragraphs': len([block for block in blocks if block['type'] == 'paragraph'])}


def _diagnostic(page):
    return {'page': page['page'], 'width': page['width'], 'height': page['height'],
            'columns': len(page['columns']), 'gutters': page['gutters'],
            'rotation': page.get('rotation', 0), 'sparse': page.get('sparse', False),
            'replacement_characters': page.get('replacement_characters', 0),
            'rotated_characters': page.get('rotated_characters', 0),
            'counts': dict(Counter(line['role'] for line in page['lines'])),
            'tables': len(page['tables']), 'figures': len(page['figures']),
            'error': page.get('error')}


def analyze(path, pages=None, table_mode='auto', max_tables=4):
    import pdfplumber
    path = str(path)
    with pdfplumber.open(path) as pdf:
        page_count = len(pdf.pages)
        selected = parse_pages(pages, page_count) or list(range(1, page_count + 1))
        sample = selected[:min(6, len(selected))]
        body_size = _sample_body_size(pdf, sample + selected[-2:])
        models, warnings = [], []
        first_text_page = None
        for page_no in selected:
            try:
                page = pdf.pages[page_no - 1]
                body_chars = sum(1 for char in page.chars
                                 if char.get('upright', True)
                                 and abs((char.get('size') or 0) - body_size) <= body_size * 0.12)
                if first_text_page is None and body_chars > 500:
                    first_text_page = page_no
                models.append(_page_model(page, page_no, body_size, table_mode, max_tables,
                                          first_page=(page_no == first_text_page)))
            except Exception as exc:
                warnings.append(f'Page {page_no} layout failed: {type(exc).__name__}: {exc}')
                models.append({'page': page_no, 'width': 0, 'height': 0, 'columns': [], 'gutters': [],
                               'lines': [], 'tables': [], 'figures': [], 'rules': [],
                               'sparse': True, 'replacement_characters': 0,
                               'rotated_characters': 0, 'error': f'{type(exc).__name__}: {exc}'})
        _mark_marginalia(models, body_size)
        for page in models:
            by_id = {line['id']: line for line in page['lines']}
            for figure in page['figures']:
                ids = figure.pop('label_text_ids', [])
                figure['label_text'] = ' '.join(by_id[i]['text'] for i in ids if i in by_id).strip() or None
            _order(page)
        blocks = _blocks(models, body_size)
        blocks = _merge_multiline_blocks(blocks, body_size)
        blocks = _absorb_caption_tails(blocks, body_size)
        blocks = _merge_caption_fragments(blocks)
        captions = _captions(blocks)
        _attach_captions(models, captions)
        _merge_table_continuations(models)
        root = _sections(blocks, body_size)
        tables = [table for page in models for table in page['tables'] if not table.get('merged_into')]
        figures = [figure for page in models for figure in page['figures']]
        marginalia = {'running_heads': [], 'running_footers': [], 'page_numbers': []}
        footnotes = []
        for page in models:
            for line in page['lines']:
                key = {'running_head': 'running_heads', 'running_footer': 'running_footers',
                       'page_number': 'page_numbers'}.get(line['role'])
                if key:
                    marginalia[key].append({'text': line['text'], 'page': page['page'],
                                            'bbox': line['bbox']})
                elif line['role'] == 'footnote':
                    marker = SUP_MARK_RE.match(line['text'])
                    footnotes.append({'id': f'fn{len(footnotes) + 1:03d}', 'page': page['page'],
                                      'bbox': line['bbox'], 'text': line['text'],
                                      'marker': marker.group(1) if marker else None,
                                      'line_ids': [line['id']]})
        document = _front_matter(blocks, models, body_size)
        if not document['abstract']:
            warnings.append('No abstract heading was found; the abstract field is left empty.')
        references = _collect_references(models)
        if not references:
            warnings.append('No reference section was found; references are empty.')
        if any(page.get('error') for page in models):
            warnings.append('Some pages failed layout analysis; see page errors.')
        unresolved = [equation['id'] for equation in _equations(blocks, body_size)
                      if equation.get('unresolved_glyphs')]
        if unresolved:
            warnings.append('Some equation glyphs have no Unicode mapping in the text layer '
                            f'({", ".join(unresolved[:5])}); inspect the rendered page before quoting them.')
        return {'schema': 'paper-model/v1', 'producer': PRODUCER,
                'source': {'name': path.replace('\\', '/').split('/')[-1], 'sha256': sha256(path),
                           'page_count': page_count, 'pages_processed': selected,
                           'scope': 'selected' if pages else 'full', 'engine': 'pdfplumber'},
                'document': document, 'sections': root['children'],
                'section_index': [{'id': section['id'], 'level': section['level'],
                                   'title': section['title'], 'page': section['page'],
                                   'bbox': section['bbox']}
                                  for section in _flatten(root) if section['id'] != 's0000'],
                'references': references, 'figures': figures, 'tables': tables,
                'equations': _equations(blocks, body_size), 'footnotes': footnotes,
                'marginalia': marginalia,
                'blocks': [block for block in blocks if block['type'] == 'paragraph'],
                'coverage': _coverage(models, blocks, tables), 'warnings': warnings,
                'page_diagnostics': [_diagnostic(page) for page in models]}


def dump(value, path):
    with open(path, 'w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
