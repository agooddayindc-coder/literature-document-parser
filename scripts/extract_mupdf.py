#!/usr/bin/env python3
"""Extract candidate text blocks with PyMuPDF when the primary text layer fragments."""
import argparse
import sys
from pathlib import Path

from extract_pdf import parse_page_ranges, source_hash, write_outputs


def get_engine():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        try:
            import fitz
            if not hasattr(fitz, 'open'):
                raise ImportError('fitz is not PyMuPDF')
            return fitz
        except ImportError as exc:
            raise RuntimeError('PyMuPDF is not installed.') from exc


def order_blocks(blocks, width, height):
    """Keep source blocks intact and order likely two-column bands conservatively."""
    mid = width / 2
    body = [b for b in blocks if .05 * height < b['bbox'][1] < .94 * height
            and .18 * width < b['bbox'][2] - b['bbox'][0] < .52 * width]
    left = [b for b in body if (b['bbox'][0] + b['bbox'][2]) / 2 < mid]
    right = [b for b in body if (b['bbox'][0] + b['bbox'][2]) / 2 >= mid]
    two_columns = len(left) >= 2 and len(right) >= 2
    if not two_columns:
        return blocks, False
    spans = [b for b in blocks if b['bbox'][0] < mid < b['bbox'][2]
             and b['bbox'][2] - b['bbox'][0] >= .55 * width
             and b['bbox'][3] - b['bbox'][1] <= .20 * height]
    spans.sort(key=lambda b: (b['bbox'][1], b['bbox'][0]))
    barriers = {id(b) for b in spans}
    bands = [[] for _ in range(len(spans) + 1)]
    for block in blocks:
        if id(block) in barriers:
            continue
        midpoint = (block['bbox'][1] + block['bbox'][3]) / 2
        idx = sum((span['bbox'][1] + span['bbox'][3]) / 2 < midpoint for span in spans)
        bands[idx].append(block)
    ordered = []
    for i, band in enumerate(bands):
        band.sort(key=lambda b: (0 if (b['bbox'][0] + b['bbox'][2]) / 2 < mid else 1,
                                 b['bbox'][1], b['bbox'][0]))
        ordered.extend(band)
        if i < len(spans):
            ordered.append(spans[i])
    return ordered, True


def page_layout(page, page_number):
    fitz = get_engine()
    flags = getattr(fitz, 'TEXTFLAGS_DICT', 71) & ~getattr(fitz, 'TEXT_PRESERVE_IMAGES', 4)
    data = page.get_text('dict', flags=flags, sort=False)
    # Text and image bboxes use the unrotated crop-box coordinate system.
    # page.rect and get_pixmap's clip use the displayed page orientation.
    width, height = page.rect.width, page.rect.height
    raw_width, raw_height = page.cropbox.width, page.cropbox.height
    matrix = page.rotation_matrix

    def display_bbox(box):
        return [round(value, 1) for value in (fitz.Rect(box) * matrix)]

    source_blocks = [b for b in data.get('blocks', []) if b.get('type') == 0]
    source_blocks, two_columns = order_blocks(source_blocks, raw_width, raw_height)
    lines, rotated = [], []
    for block_index, block in enumerate(source_blocks, 1):
        box = block['bbox']
        column = ('left' if (box[0] + box[2]) / 2 < raw_width / 2 else 'right') if two_columns else 'unknown'
        if two_columns and box[0] < raw_width / 2 < box[2] and box[2] - box[0] >= .55 * raw_width:
            column = 'spanning'
        is_sidebar = box[2] <= raw_width * .25 and box[2] - box[0] < raw_width * .22
        for source_line in block.get('lines', []):
            spans = source_line.get('spans', [])
            text = ''.join(span.get('text', '') for span in spans).strip()
            if not text:
                continue
            bbox = display_bbox(source_line['bbox'])
            direction = source_line.get('dir', (1, 0))
            if abs(direction[0] - 1) > .01 or abs(direction[1]) > .01:
                rotated.append({'text': text, 'bbox': bbox})
                continue
            small = [{'text': span.get('text', ''), 'bbox': display_bbox(span['bbox']),
                      'position': 'raised'}
                     for span in spans if span.get('flags', 0) & getattr(fitz, 'TEXT_FONT_SUPERSCRIPT', 1)]
            lines.append({'id': f'p{page_number}-l{len(lines)+1}', 'text': text,
                          'bbox': bbox, 'column': column, 'source_block': block_index,
                          'sidebar_candidate': is_sidebar, 'small_glyph_candidates': small,
                          'candidate_tables': []})
    image_candidates = []
    try:
        for idx, image in enumerate(page.get_image_info(), 1):
            box = image.get('bbox')
            if box:
                image_candidates.append({'id': f'p{page_number}-i{idx}', 'bbox': display_bbox(box),
                                         'verified': False})
    except Exception:
        pass
    length = sum(len(line['text']) for line in lines)
    return {'page': page_number, 'width': width, 'height': height,
            'two_column_heuristic': two_columns,
            'gutter_x': round(raw_width/2, 1) if two_columns and page.rotation == 0 else None,
            'rotation': page.rotation, 'coordinate_system': 'displayed_page_top_left_pdf_points',
            'source_engine': 'pymupdf', 'sparse_text': length < 80,
            'replacement_characters': sum(line['text'].count('\ufffd') for line in lines),
            'rotated_characters_excluded': sum(len(line['text']) for line in rotated),
            'rotated_characters': rotated, 'candidate_tables': [], 'candidate_images': image_candidates,
            'lines': lines}


def extract(pdf_path, selected_pages=None):
    fitz = get_engine()
    result = {'source': pdf_path.name, 'source_sha256': source_hash(pdf_path),
              'selected_pages': selected_pages, 'status': 'in_progress', 'pages': [], 'warnings': [
                  'MuPDF text and layout are unverified. Image-only pages need OCR; rotated text is recorded separately.',
                  'Table structure requires a separate available table extractor and visual review.']}
    with fitz.open(pdf_path) as doc:
        if doc.needs_pass:
            raise ValueError('PDF is encrypted or requires a password.')
        result['page_count'] = len(doc)
        if selected_pages and selected_pages[-1] > len(doc):
            raise ValueError('Requested page exceeds the PDF page count.')
        result['pdf_metadata'] = {k: str(v) for k, v in (doc.metadata or {}).items()
                                  if k in ('title', 'author', 'subject', 'creator') and v}
        for n in selected_pages or range(1, len(doc) + 1):
            try:
                result['pages'].append(page_layout(doc[n-1], n))
            except Exception as exc:
                result['pages'].append({'page': n, 'error': str(exc) or type(exc).__name__, 'lines': []})
                result['warnings'].append(f'Page {n} failed: {str(exc) or type(exc).__name__}')
    result['status'] = 'partial' if any(p.get('error') for p in result['pages']) else 'first_pass_complete'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--pages')
    args = parser.parse_args()
    try:
        if not args.pdf.is_file():
            raise ValueError('Input PDF does not exist.')
        if args.pdf.resolve() == args.output_dir.resolve():
            raise ValueError('Output directory cannot be the input PDF.')
        selected = parse_page_ranges(args.pages) if args.pages else None
        result = extract(args.pdf, selected)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        write_outputs(args.output_dir, result)
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f'PDF could not be processed: {exc}')
    print(f"MuPDF extracted {len(result['pages'])} pages to {args.output_dir}; status: {result['status']}")


if __name__ == '__main__':
    main()
