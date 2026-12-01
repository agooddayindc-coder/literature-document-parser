#!/usr/bin/env python3
"""Page layout reconstruction for scholarly PDFs.

Builds a page model with columns, reading order, structural roles and element
boxes. Everything here is geometry and typography; the text itself is never
invented. Coordinates are PDF points from the top-left of the displayed page.
"""
import math
import re
import statistics
from collections import Counter, defaultdict

CAPTION_RE = re.compile(
    r'^\s*(?:(?:fig(?:ure)?|table|scheme|chart|algorithm|box|supplementary\s+fig(?:ure)?)'
    r'\.?\s*[0-9IVXＡ-Ｚ]|(?:图|表|附图|附表)\s*[0-9一二三四五六七八九十])',
    re.IGNORECASE)
PAGE_NUMBER_RE = re.compile(r'^\s*[-–—\[\(]?\s*(?:\d{1,4}|[ivxlcdm]{1,7})\s*[-–—\]\)]?\s*$', re.IGNORECASE)
EQ_NUMBER_RE = re.compile(r'\(\s*(\d{1,3}(?:[.\-]\d{1,3})?[a-zA-Z]?)\s*\)\s*$')
NUMBERED_HEADING_RE = re.compile(r'^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+\S')
UNNUMBERED_HEADING_RE = re.compile(r'^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s*$')
CJK_RE = re.compile(r'[\u3400-\u9fff\uf900-\ufaff]')
SECTION_WORDS = {
    'abstract', 'summary', 'introduction', 'background', 'related work', 'motivation',
    'materials and methods', 'methods', 'method', 'materials', 'results', 'results and discussion',
    'discussion', 'conclusion', 'conclusions', 'concluding remarks', 'limitations',
    'acknowledgements', 'acknowledgments', 'author contributions', 'funding',
    'data availability', 'conflict of interest', 'competing interests', 'references',
    'bibliography', 'literature cited', 'appendix', 'supplementary material',
    '摘要', '引言', '前言', '方法', '材料与方法', '结果', '讨论', '结论', '参考文献', '致谢',
}
BOLD_RE = re.compile(r'(?i)(bold|black|heavy|semibold|demibold|demi\b|cmbx|cmb\d|medi\b|bx\d)')
MATH_CHARS = set('∑∫∏√≤≥≈≠±×÷∂∇∈∉⊂⊃∪∩∞∝⋅·∘⊕⊗←→↔⇒⇔αβγδεζηθικλμνξοπρστυφχψωςΓΔΘΛΞΠΣΦΨΩ')


def r1(value):
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def median(values, default=0.0):
    values = [v for v in values if isinstance(v, (int, float))]
    return statistics.median(values) if values else default


def fingerprint(text):
    return re.sub(r'\s+', ' ', re.sub(r'\d+', '#', text.casefold())).strip()


def has_cjk(text):
    return bool(CJK_RE.search(text))


def is_bold(font):
    return bool(BOLD_RE.search(font or ''))


def norm_ligatures(text):
    table = {'\ufb00': 'ff', '\ufb01': 'fi', '\ufb02': 'fl', '\ufb03': 'ffi',
             '\ufb04': 'ffl', '\ufb05': 'st', '\ufb06': 'st', '\u00ad': ''}
    for source, target in table.items():
        if source in text:
            text = text.replace(source, target)
    return text


def _char_word(chars, space_before):
    sizes = [char.get('size') or 0 for char in chars if char.get('size')]
    fonts = Counter(char.get('fontname') or '' for char in chars)
    return {'text': ''.join(char['text'] for char in chars),
            'x0': min(char['x0'] for char in chars), 'x1': max(char['x1'] for char in chars),
            'top': min(char['top'] for char in chars), 'bottom': max(char['bottom'] for char in chars),
            'size': median(sizes, 0.0), 'font': fonts.most_common(1)[0][0],
            'upright': True, 'space_before': space_before}


def words_of(page):
    """Group glyphs into visual lines, then into words with a size-relative gap."""
    try:
        chars = [char for char in page.chars
                 if char.get('upright', True) and (char.get('text') or '') != '']
    except (AttributeError, KeyError, TypeError):
        chars = []
    chars.sort(key=lambda char: (char['top'], char['x0']))
    rows = []
    for char in chars:
        size = char.get('size') or 10.0
        if rows and abs(char['top'] - rows[-1][0]) <= max(0.8, size * 0.12):
            rows[-1][1].append(char)
        else:
            rows.append([char['top'], [char]])
    words = []
    for _, row in rows:
        row.sort(key=lambda char: char['x0'])
        current, space_before = [], False
        for char in row:
            if char['text'] in (' ', '\u00a0'):
                if current:
                    words.append(_char_word(current, space_before))
                    current = []
                space_before = True
                continue
            if not current:
                current = [char]
                continue
            previous = current[-1]
            size = median([item.get('size') or 0 for item in current], 10.0) or 10.0
            gap = char['x0'] - previous['x1']
            if -size * 0.6 <= gap <= max(0.55, size * 0.13):
                current.append(char)
            else:
                words.append(_char_word(current, space_before))
                current = [char]
                space_before = False
        if current:
            words.append(_char_word(current, space_before))
    return words


def body_size_of(words):
    counter = Counter()
    for word in words:
        if word['size'] and word['upright']:
            counter[round(word['size'] * 2) / 2] += len(word['text'])
    if not counter:
        return 10.0
    return counter.most_common(1)[0][0]


def detect_columns(words, page_width, page_height, body_size):
    """Find vertical gutters from a 2-D occupancy map of body-size words."""
    body = [w for w in words
            if body_size * 0.95 <= w['size'] <= body_size * 1.12
            and (w['x1'] - w['x0']) < page_width * 0.45
            and page_height * 0.06 < w['top'] < page_height * 0.94]
    if len(body) < 30:
        return [{'index': 0, 'x0': 0.0, 'x1': r1(page_width)}], []
    band = 16.0
    bands = max(8, int(page_height / band))
    step = 0.5
    bins = int(page_width / step) + 2
    masks = [0] * bins
    for word in body:
        low = max(0, int(word['top'] / band))
        high = min(bands - 1, int(word['bottom'] / band))
        mask = ((1 << (high - low + 1)) - 1) << low
        for index in range(max(0, int(word['x0'] / step)),
                           min(bins - 1, int(math.ceil(word['x1'] / step))) + 1):
            masks[index] |= mask
    counts = [mask.bit_count() for mask in masks]
    peak = max(counts) if counts else 0
    if peak < 4:
        return [{'index': 0, 'x0': 0.0, 'x1': r1(page_width)}], []
    solid = peak * 0.22
    runs, index = [], 0
    while index < bins:
        if counts[index] > solid:
            index += 1
            continue
        end = index
        while end + 1 < bins and counts[end + 1] <= solid:
            end += 1
        if (end - index + 1) * step >= 5.0:
            runs.append((index * step, (end + 1) * step))
        index = end + 1
    if not runs:
        return [{'index': 0, 'x0': 0.0, 'x1': r1(page_width)}], []
    left_edge, right_edge = min(w['x0'] for w in body), max(w['x1'] for w in body)
    text_width = max(1.0, right_edge - left_edge)
    gaps = []
    for gap in runs:
        if gap[0] <= left_edge + text_width * 0.08 or gap[1] >= right_edge - text_width * 0.08:
            continue
        left_mask = right_mask = 0
        for i in range(bins):
            if i * step < gap[0] - 1:
                left_mask |= masks[i]
            elif i * step > gap[1] + 1:
                right_mask |= masks[i]
        both = (left_mask & right_mask).bit_count()
        smaller = min(left_mask.bit_count(), right_mask.bit_count())
        if both >= 3 and smaller and both / smaller >= 0.5:
            gaps.append({'gap': gap, 'both': both})
    if not gaps:
        return [{'index': 0, 'x0': 0.0, 'x1': r1(page_width)}], []
    gaps.sort(key=lambda item: item['gap'][0])
    merged = []
    for item in gaps:
        if merged and item['gap'][0] - merged[-1]['gap'][1] < 12.0:
            if item['both'] > merged[-1]['both']:
                merged[-1] = item
        else:
            merged.append(dict(item))
    merged.sort(key=lambda item: -item['both'])
    keep = sorted(merged[:3], key=lambda item: item['gap'][0])
    lefts = [w['x0'] for w in body]
    rights = [w['x1'] for w in body]
    bounds = [min(lefts)] + [sum(item['gap']) / 2 for item in keep] + [max(rights)]
    columns = [{'index': number, 'x0': r1(bounds[number]), 'x1': r1(bounds[number + 1])}
               for number in range(len(bounds) - 1)]
    text_width = max(1.0, bounds[-1] - bounds[0])
    if any((col['x1'] - col['x0']) < text_width * 0.12 for col in columns):
        return [{'index': 0, 'x0': r1(bounds[0]), 'x1': r1(bounds[-1])}], []
    return columns, [r1((item['gap'][0] + item['gap'][1]) / 2) for item in keep]


def _row_groups(words, tolerance):
    rows = []
    for word in sorted(words, key=lambda w: (w['top'], w['x0'])):
        if rows and abs(word['top'] - rows[-1][0]['top']) <= tolerance:
            rows[-1].append(word)
        else:
            rows.append([word])
    return rows


def _merge_overlapping_rows(rows):
    """Attach superscript/subscript fragments to the line they belong to."""
    merged = []
    for row in rows:
        top = min(w['top'] for w in row)
        bottom = max(w['bottom'] for w in row)
        if merged:
            previous = merged[-1]
            ptop = min(w['top'] for w in previous)
            pbottom = max(w['bottom'] for w in previous)
            overlap = min(bottom, pbottom) - max(top, ptop)
            height = min(bottom - top, pbottom - ptop)
            # A raised fragment overlaps the upper part of the previous line.
            if height > 0 and overlap / height > 0.55:
                merged[-1] = previous + row
                continue
        merged.append(list(row))
    return merged


NO_SPACE_BEFORE = set(',.;:!?)]}’”»、，。；：！？）】》')
NO_SPACE_AFTER = set('([{‘“«（【《')


def _join(row):
    """Join words the way a reader sees them: keep real spaces, never invent word breaks."""
    row = sorted(row, key=lambda w: w['x0'])
    base = max((w['size'] for w in row), default=10.0)
    text = ''
    previous = None
    for word in row:
        piece = word['text']
        if previous is None:
            text = piece
        else:
            gap = word['x0'] - previous['x1']
            size = max(word['size'], previous['size'], 1.0)
            small = size < base * 0.9 and len(piece) <= 4
            cjk = has_cjk(piece) and has_cjk(text[-1:])
            tight = piece[:1] in NO_SPACE_BEFORE or text[-1:] in NO_SPACE_AFTER
            if word.get('space_before'):
                separator = ' '
            elif small or cjk or tight:
                separator = ''
            elif gap > max(0.85, size * 0.12):
                separator = ' '
            else:
                separator = ''
            if separator and not text.endswith((' ', '\u00a0')):
                text += ' '
            text += piece
        previous = word
    return re.sub(r'[ \t]{2,}', ' ', text).strip()


def _sup_sub(row):
    """Describe small raised/lowered fragments; text is reported separately."""
    sizes = [w['size'] for w in row if w['size']]
    if not sizes:
        return [], None
    base = max(sizes)
    baseline = max((w['bottom'] for w in row if w['size'] >= base * 0.9), default=None)
    if baseline is None:
        return [], None
    marks = []
    for word in row:
        if word['size'] >= base * 0.9 or len(word['text']) > 6:
            continue
        if word['bottom'] < baseline - base * 0.12:
            marks.append({'text': word['text'], 'kind': 'superscript', 'bbox': [r1(v) for v in
                         (word['x0'], word['top'], word['x1'], word['bottom'])]})
        elif word['top'] > baseline - base * 0.55 and word['bottom'] > baseline + base * 0.05:
            marks.append({'text': word['text'], 'kind': 'subscript', 'bbox': [r1(v) for v in
                         (word['x0'], word['top'], word['x1'], word['bottom'])]})
    return marks, r1(baseline)


def build_lines(words, columns, body_size):
    """Rows are decided first; a row is spanning only when its words run across the gutter."""
    rows = _merge_overlapping_rows(_row_groups(words, max(1.8, body_size * 0.35)))
    gutters = [(columns[i]['x1'] + columns[i + 1]['x0']) / 2 for i in range(len(columns) - 1)]
    lines = []
    for row in rows:
        row.sort(key=lambda word: word['x0'])
        gaps = [b['x0'] - a['x1'] for a, b in zip(row, row[1:]) if b['x0'] - a['x1'] > 0]
        median_gap = median(gaps) if gaps else 0.0
        crosses = any(word['x0'] < gutter - 2 < word['x1'] for word in row for gutter in gutters)
        continuous = bool(gaps) and max(gaps) <= max(8.0, median_gap * 1.8)
        if crosses or (len(columns) > 1 and continuous and _spread(row, columns, gutters)):
            lines.append(_line_from_row(row, -1, body_size))
            continue
        buckets = defaultdict(list)
        for word in row:
            centre = (word['x0'] + word['x1']) / 2
            index = 0
            for number, column in enumerate(columns):
                if column['x0'] - 2 <= centre <= column['x1'] + 2:
                    index = number
                    break
            buckets[index].append(word)
        for index, bucket in buckets.items():
            lines.append(_line_from_row(bucket, index, body_size))
    lines = [line for line in lines if line['text']]
    for number, line in enumerate(sorted(lines, key=lambda l: (l['bbox'][1], l['bbox'][0])), 1):
        line['id'] = f'l{number:04d}'
    return lines


def _spread(row, columns, gutters):
    """True when the row has words on both sides of at least one gutter."""
    for gutter in gutters:
        if any(word['x1'] <= gutter for word in row) and any(word['x0'] >= gutter for word in row):
            return True
    return False


def _line_from_row(row, column, body_size):
    row = sorted(row, key=lambda w: w['x0'])
    sizes = [w['size'] for w in row if w['size']]
    size = median(sizes, body_size)
    bold_chars = sum(len(w['text']) for w in row if is_bold(w['font']))
    total_chars = sum(len(w['text']) for w in row) or 1
    marks, baseline = _sup_sub(row)
    return {'id': None, 'text': _join(row), 'column': column,
            'bbox': [r1(min(w['x0'] for w in row)), r1(min(w['top'] for w in row)),
                     r1(max(w['x1'] for w in row)), r1(max(w['bottom'] for w in row))],
            'size': r1(size), 'bold': bold_chars / total_chars >= 0.6,
            'font': Counter(w['font'] for w in row).most_common(1)[0][0],
            'baseline': baseline, 'sup_sub': marks,
            'word_count': len(row)}


def image_boxes(page, page_area):
    boxes = []
    for image in getattr(page, 'images', []) or []:
        try:
            box = [float(image[key]) for key in ('x0', 'top', 'x1', 'bottom')]
        except (KeyError, TypeError, ValueError):
            continue
        if box[2] - box[0] <= 1 or box[3] - box[1] <= 1:
            continue
        boxes.append(box)
    return merge_boxes(boxes, gap=12.0, min_area=page_area * 0.004)


def vector_boxes(page, page_area, excluded=()):
    """Cluster ruling/curve primitives into figure-sized vector regions."""
    primitives = []
    for kind in ('lines', 'rects', 'curves'):
        for item in getattr(page, kind, []) or []:
            try:
                box = [float(item['x0']), float(item['top']), float(item['x1']), float(item['bottom'])]
            except (KeyError, TypeError, ValueError):
                continue
            if box[2] - box[0] < 0.5 and box[3] - box[1] < 0.5:
                continue
            primitives.append(box)
    if not primitives:
        return []
    clusters = merge_boxes(primitives, gap=6.0, min_area=0)
    result = []
    for box in clusters:
        width, height = box[2] - box[0], box[3] - box[1]
        if width * height < page_area * 0.02 or width < 40 or height < 40:
            continue
        if any(_overlaps(box, other, 0.6) for other in excluded):
            continue
        result.append(box)
    return result


def merge_boxes(boxes, gap=8.0, min_area=0.0):
    boxes = [list(box) for box in boxes]
    changed = True
    while changed and len(boxes) > 1:
        changed = False
        merged = []
        used = [False] * len(boxes)
        for i, box in enumerate(boxes):
            if used[i]:
                continue
            current = box
            for j in range(i + 1, len(boxes)):
                if used[j]:
                    continue
                other = boxes[j]
                if (current[0] - gap <= other[2] and other[0] - gap <= current[2]
                        and current[1] - gap <= other[3] and other[1] - gap <= current[3]):
                    current = [min(current[0], other[0]), min(current[1], other[1]),
                               max(current[2], other[2]), max(current[3], other[3])]
                    used[j] = True
                    changed = True
            merged.append(current)
            used[i] = True
        boxes = merged
    return [[r1(v) for v in box] for box in boxes
            if (box[2] - box[0]) * (box[3] - box[1]) >= min_area]


def _overlaps(a, b, ratio=0.5):
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return False
    inter = width * height
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return smaller > 0 and inter / smaller >= ratio


def _inside(point, box):
    return box[0] - 1 <= point[0] <= box[2] + 1 and box[1] - 1 <= point[1] <= box[3] + 1


LABELS = {'article', 'review', 'letter', 'report', 'research article', 'original article',
          'brief communication', 'short communication', 'editorial', 'perspective', 'commentary',
          'communication', 'research', 'resource', 'correspondence'}


def classify_line(line, page_no, page_height, body_size, column_left, first_page=False, title_size=None):
    text = line['text'].strip()
    size = line['size'] or body_size
    role = 'body'
    letters = sum(char.isalpha() for char in text)
    if letters == 0 and len(text) <= 4:
        return 'artifact'
    if len(text) <= 3 and ' ' not in text and size > body_size * 1.2:
        return 'artifact'
    if CAPTION_RE.match(text):
        role = 'caption'
    elif EQ_NUMBER_RE.search(text) and len(text) < 220:
        role = 'equation'
    elif (first_page and title_size and size >= title_size * 0.98 and 15 <= len(text) <= 250
          and len(text.split()) >= 2 and line['bbox'][1] < page_height * 0.36):
        role = 'title'
    elif (size >= body_size * 1.06 or line['bold']) and len(text) <= 120:
        bare = text.casefold().strip(' .:0123456789')
        numbered = bool(NUMBERED_HEADING_RE.match(text) or UNNUMBERED_HEADING_RE.match(text))
        words = len(text.split())
        ends_sentence = bool(re.search(r'[.!?。！？]\s*$', text))
        starts_at_margin = abs(line['bbox'][0] - column_left) <= max(3.0, body_size * 0.6)
        sentence_break = bool(re.search(r'[.!?]\s+[A-Za-z]', text))
        starts_lower = bool(re.match(r'^[a-z]', text))
        if bare in LABELS and size <= body_size * 2.0:
            role = 'label'
        elif not starts_lower and not sentence_break and (
                (bare in SECTION_WORDS and words <= 8) or
                (numbered and words <= 14 and not ends_sentence) or
                (line['bold'] and starts_at_margin and words <= 14 and not ends_sentence)):
            role = 'heading'
    if role == 'body' and size < body_size * 1.02 and len(text) > 20:
        lower = text.casefold()
        if re.match(r'^\s*\*?\s*(correspondence|corresponding author|lead contact|e-?mail)', lower):
            return 'contact'
        if any(token in lower for token in ('university', 'institute', 'department', 'laboratory',
                                            'hospital', 'college', 'academy', '@')) and len(text) < 300:
            role = 'affiliation'
    return role


def order_items(lines, elements, columns, page_height):
    """Column-major order inside bands separated by full-width items."""
    gutters = [(columns[i]['x1'] + columns[i + 1]['x0']) / 2 for i in range(len(columns) - 1)]
    items = []
    for line in lines:
        box = line['bbox']
        spanning = line['column'] == -1 or any(box[0] < g - 2 and box[2] > g + 2 for g in gutters)
        items.append({'kind': 'line', 'box': box, 'column': line['column'], 'spanning': spanning,
                      'ref': line['id']})
    for element in elements:
        box = element['bbox']
        spanning = any(box[0] < g - 2 and box[2] > g + 2 for g in gutters)
        items.append({'kind': element['kind'], 'box': box, 'column': -1, 'spanning': spanning,
                      'ref': element['id']})
    if not items:
        return []
    spans = sorted([item for item in items if item['spanning']],
                   key=lambda i: (i['box'][1], i['box'][0]))
    bands = [[] for _ in range(len(spans) + 1)]
    for item in items:
        if item['spanning']:
            continue
        index = 0
        while index < len(spans) and spans[index]['box'][1] <= item['box'][1] + 0.5:
            index += 1
        bands[index].append(item)
    ordered = []
    for index, band in enumerate(bands):
        ordered.extend(sorted(band, key=lambda i: (i['column'] if i['column'] >= 0 else 99,
                                                   i['box'][1], i['box'][0])))
        if index < len(spans):
            ordered.append(spans[index])
    # Any item omitted by an inconsistent geometry is appended rather than lost.
    emitted = {item['ref'] for item in ordered}
    for item in items:
        if item['ref'] not in emitted:
            ordered.append(item)
    return ordered
