#!/usr/bin/env python3
"""Table structure recovery: ruled tables, booktabs tables, spans, HTML/Markdown."""
import html
import re

RULED = {'vertical_strategy': 'lines', 'horizontal_strategy': 'lines'}
TEXT_LINES = {'vertical_strategy': 'text', 'horizontal_strategy': 'lines', 'text_tolerance': 3}
TEXT_TEXT = {'vertical_strategy': 'text', 'horizontal_strategy': 'text', 'text_tolerance': 3}


def _unique(values, tolerance=1.0):
    result = []
    for value in sorted(values):
        if not result or value - result[-1] > tolerance:
            result.append(value)
    return result


def _boundaries(table):
    xs = [table.bbox[0], table.bbox[2]]
    ys = [table.bbox[1], table.bbox[3]]
    for row in table.rows:
        for cell in row.cells:
            if cell:
                xs.extend((cell[0], cell[2]))
                ys.extend((cell[1], cell[3]))
    return _unique(xs), _unique(ys)


def _index(boundaries, value):
    if not boundaries:
        return 0
    return min(range(len(boundaries)), key=lambda i: abs(boundaries[i] - value))


def _plausible(table, page):
    """Reject grids that are really a body column or a figure frame."""
    try:
        rows = table.extract() or []
    except Exception:
        return False
    if not 2 <= len(rows) <= 80:
        return False
    width = max((len(row) for row in rows), default=0)
    if not 2 <= width <= 15:
        return False
    area = (table.bbox[2] - table.bbox[0]) * (table.bbox[3] - table.bbox[1])
    if area > page.width * page.height * 0.7:
        return False
    filled = sum(1 for row in rows for cell in row if (cell or '').strip())
    total = sum(len(row) for row in rows) or 1
    if filled / total < 0.22:
        return False
    return sum(1 for row in rows for cell in row if len((cell or '').strip()) >= 12) >= 3


def find_tables(page, table_hint=False, max_tables=4):
    """Ruled tables always; text-aligned tables only when a Table caption exists."""
    for level, settings in enumerate((RULED, TEXT_LINES, TEXT_TEXT)):
        if level and not table_hint:
            break
        try:
            candidates = page.find_tables(table_settings=settings)
        except Exception:
            continue
        accepted = []
        for table in candidates:
            if len(table.rows) < 2 or len(table.rows[0].cells) < 2:
                continue
            if level and not _plausible(table, page):
                continue
            table._level = level
            accepted.append(table)
        if accepted:
            return accepted[:max_tables]
    return []


def build(table, page_no):
    """Ruled table: keep every cell box and derive row/column spans from it."""
    try:
        text_rows = table.extract() or []
    except Exception:
        text_rows = []
    xs, ys = _boundaries(table)
    height = len(table.rows)
    width = max((len(row.cells) for row in table.rows), default=0)
    cells, grid = [], [['' for _ in range(width)] for _ in range(height)]
    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            if not cell:
                continue
            c0, c1 = _index(xs, cell[0]), _index(xs, cell[2])
            r0, r1 = _index(ys, cell[1]), _index(ys, cell[3])
            text = ''
            if r < len(text_rows) and c < len(text_rows[r]):
                text = re.sub(r'\s+', ' ', text_rows[r][c] or '').strip()
            record = {'row': r0, 'col': c0, 'rowspan': max(1, r1 - r0),
                      'colspan': max(1, c1 - c0), 'text': text,
                      'bbox': [round(v, 1) for v in cell]}
            cells.append(record)
            grid[r0][c0] = text
    keep = [index for index, row in enumerate(grid)
            if any((value or '').replace('\u00a0', ' ').strip() for value in row)]
    remap = {old: new for new, old in enumerate(keep)}
    rows = [grid[index] for index in keep]
    for cell in cells:
        cell['row'] = remap.get(cell['row'], 10 ** 6)
    cells = [cell for cell in cells if cell['row'] < len(rows)]
    n_cols = max((len(row) for row in rows), default=0)
    return {'page': page_no, 'bbox': [round(v, 1) for v in table.bbox],
            'n_rows': len(rows), 'n_cols': n_cols, 'rows': rows, 'cells': cells,
            'header_rows': 1, 'source_engine': 'pdfplumber',
            'settings': f'lines-{getattr(table, "_level", 0)}',
            'html': to_html(rows, cells, n_cols), 'markdown': to_markdown(rows)}


def to_html(rows, cells, width):
    lookup = {(cell['row'], cell['col']): cell for cell in cells}
    parts = ['<table>']
    for r, row in enumerate(rows):
        parts.append('<tr>')
        for c in range(width):
            cell = lookup.get((r, c))
            if not cell:
                continue
            span = ''
            if cell['rowspan'] > 1:
                span += f' rowspan="{cell["rowspan"]}"'
            if cell['colspan'] > 1:
                span += f' colspan="{cell["colspan"]}"'
            tag = 'th' if r == 0 else 'td'
            parts.append(f'<{tag}{span}>{html.escape(cell["text"]).replace(chr(10), "<br/>")}</{tag}>')
        parts.append('</tr>')
    parts.append('</table>')
    return ''.join(parts)


def to_markdown(rows):
    if not rows:
        return ''
    width = max(len(row) for row in rows)
    rows = [list(row) + [''] * (width - len(row)) for row in rows]
    clean = lambda value: (value or '').replace('|', '\\|').replace('\n', ' ')
    lines = ['| ' + ' | '.join(clean(value) for value in rows[0]) + ' |',
             '| ' + ' | '.join('---' for _ in rows[0]) + ' |']
    for row in rows[1:]:
        lines.append('| ' + ' | '.join(clean(value) for value in row) + ' |')
    return '\n'.join(lines)


def caption_matches(first, second, tolerance=1):
    if not first or not second:
        return False
    a = [re.sub(r'\W+', '', (value or '')).casefold() for value in first[:8]]
    b = [re.sub(r'\W+', '', (value or '')).casefold() for value in second[:8]]
    if not any(a):
        return False
    same = sum(1 for x, y in zip(a, b) if x and x == y)
    return same >= max(1, min(len([x for x in a if x]), len([y for y in b if y])) - tolerance)


def _rules(page, top, bottom):
    result = []
    for item in getattr(page, 'lines', []) or []:
        try:
            y0, y1 = float(item['top']), float(item['bottom'])
            x0, x1 = float(item['x0']), float(item['x1'])
        except (KeyError, TypeError, ValueError):
            continue
        if abs(y1 - y0) < 2.5 and x1 - x0 > page.width * 0.15 and top - 4 <= y0 <= bottom:
            result.append((y0, x0, x1))
    return sorted(result)


def _cluster(values, tolerance):
    groups = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] <= tolerance:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [sum(group) / len(group) for group in groups]


def from_words(page, caption_bbox, max_rows=80):
    """Booktabs-style table: horizontal rules bound it, text geometry gives columns."""
    if not caption_bbox:
        return None
    rules = _rules(page, caption_bbox[3] - 1, caption_bbox[3] + 440)
    if len(rules) < 2:
        return None
    y0, y1 = rules[0][0] - 2, rules[-1][0] + 22
    x0, x1 = min(rule[1] for rule in rules), max(rule[2] for rule in rules)
    words = []
    for word in page.extract_words(extra_attrs=['size'], x_tolerance=1.5, y_tolerance=3):
        cx, cy = (word['x0'] + word['x1']) / 2, (word['top'] + word['bottom']) / 2
        if x0 - 6 <= cx <= x1 + 6 and y0 <= cy <= y1:
            words.append(word)
    if len(words) < 6:
        return None
    size = sorted(word.get('size') or 10 for word in words)[len(words) // 2]
    rows = []
    for word in sorted(words, key=lambda w: (w['top'], w['x0'])):
        if rows and abs(word['top'] - rows[-1][0]) <= max(1.5, size * 0.45):
            rows[-1][1].append(word)
        else:
            rows.append([word['top'], [word]])
    if len(rows) > max_rows:
        return None
    separators = []
    for _, row in rows:
        ordered = sorted(row, key=lambda w: w['x0'])
        separators += [(a['x1'] + b['x0']) / 2 for a, b in zip(ordered, ordered[1:])
                       if b['x0'] - a['x1'] > max(6.0, size * 0.9)]
    if not separators:
        return None
    minimum = max(2, int(len(rows) * 0.35))
    boundaries = []
    for centre in _cluster(separators, max(4.0, size * 0.6)):
        hits = 0
        for _, row in rows:
            ordered = sorted(row, key=lambda w: w['x0'])
            if any(abs((a['x1'] + b['x0']) / 2 - centre) <= max(4.0, size * 0.8)
                   for a, b in zip(ordered, ordered[1:])):
                hits += 1
        if hits >= minimum:
            boundaries.append(centre)
    if not boundaries:
        return None
    edges = [x0] + boundaries + [x1]
    n_cols = len(edges) - 1

    def column_of(value):
        for index in range(n_cols):
            if edges[index] <= value < edges[index + 1]:
                return index
        return n_cols - 1

    grid = [['' for _ in range(n_cols)] for _ in rows]
    cells = []
    for r, (_, row) in enumerate(rows):
        buckets = [[] for _ in range(n_cols)]
        for word in sorted(row, key=lambda w: w['x0']):
            buckets[column_of((word['x0'] + word['x1']) / 2)].append(word)
        for column, bucket in enumerate(buckets):
            text = ''
            for word in bucket:
                text = (text + ' ' + word['text']).strip() if text else word['text']
            grid[r][column] = text
            if bucket:
                cells.append({'row': r, 'col': column, 'rowspan': 1, 'colspan': 1, 'text': text,
                              'bbox': [round(min(w['x0'] for w in bucket), 1),
                                       round(min(w['top'] for w in bucket), 1),
                                       round(max(w['x1'] for w in bucket), 1),
                                       round(max(w['bottom'] for w in bucket), 1)]})
    grid, cells = _fold_sparse_rows(grid, cells)
    grid, cells = _drop_empty_rows(grid, cells)
    if not grid:
        return None
    _infer_spans(grid, cells, edges)
    n_cols = max(len(row) for row in grid)
    return {'page': None, 'bbox': [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
            'n_rows': len(grid), 'n_cols': n_cols, 'rows': grid, 'cells': cells,
            'header_rows': 1, 'source_engine': 'pdfplumber', 'settings': 'rules+text',
            'span_inference': 'header cells inferred from centred text',
            'html': to_html(grid, cells, n_cols), 'markdown': to_markdown(grid)}


def _drop_empty_rows(grid, cells):
    keep = [r for r in range(len(grid)) if any((value or '').strip() for value in grid[r])]
    if len(keep) == len(grid):
        return grid, cells
    remap = {old: new for new, old in enumerate(keep)}
    grid = [grid[r] for r in keep]
    for cell in cells:
        cell['row'] = remap.get(cell['row'], 10 ** 6)
    return grid, [cell for cell in cells if cell['row'] < len(grid)]


def _fold_sparse_rows(grid, cells):
    """A vertically centred multirow label sits on its own sparse line; fold it up."""
    index = 1
    while index < len(grid):
        filled = [c for c, value in enumerate(grid[index]) if (value or '').strip()]
        previous = [c for c, value in enumerate(grid[index - 1]) if (value or '').strip()]
        if 0 < len(filled) <= 2 and previous and not set(filled) & set(previous):
            for column in filled:
                grid[index - 1][column] = grid[index][column]
            for cell in cells:
                if cell['row'] == index and cell['col'] in filled:
                    cell['row'] = index - 1
                    cell['rowspan'] = max(2, cell['rowspan'])
                elif cell['row'] > index:
                    cell['row'] -= 1
            del grid[index]
            continue
        index += 1
    return grid, cells


def _infer_spans(grid, cells, edges):
    """Span a header cell only when its text is centred over the merged columns."""
    rows, cols = len(grid), max(len(row) for row in grid)
    lookup = {(cell['row'], cell['col']): cell for cell in cells}
    owner = [[None] * cols for _ in range(rows)]
    for r in range(rows):
        for c in range(len(grid[r])):
            if grid[r][c] and (r, c) in lookup:
                owner[r][c] = (r, c)
    for r in range(min(3, rows)):
        for c in range(cols):
            if owner[r][c] is not None:
                continue
            best = None
            for neighbour in (owner[r][c - 1] if c > 0 else None,
                              owner[r][c + 1] if c + 1 < cols else None):
                if neighbour is None or (r + 1, c) not in lookup:
                    continue
                cell = lookup[neighbour]
                first = min(cell['col'], c)
                last = max(cell['col'] + cell['colspan'] - 1, c)
                start, end = edges[first], edges[last + 1]
                left = cell['bbox'][0] - start
                right = end - cell['bbox'][2]
                width = max(1.0, cell['bbox'][2] - cell['bbox'][0])
                if left >= -2 and right >= -2 and abs(left - right) <= max(6.0, width * 0.35):
                    score = abs(left - right)
                    if best is None or score < best[0]:
                        best = (score, cell, first, last)
            if best:
                _, cell, first, last = best
                cell['col'] = first
                cell['colspan'] = last - first + 1
                for x in range(first, last + 1):
                    owner[r][x] = (cell['row'], first)
    for r in range(rows - 1):
        for c in range(cols):
            if owner[r][c] is None or owner[r + 1][c] is not None or grid[r + 1][c]:
                continue
            cell = lookup.get(owner[r][c])
            if cell and cell['row'] + cell['rowspan'] - 1 == r:
                cell['rowspan'] += 1
                owner[r + 1][c] = owner[r][c]
