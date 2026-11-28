#!/usr/bin/env python3
"""Render one PDF page or a source-located region for visual verification."""
import argparse
import sys
from pathlib import Path

from extract_mupdf import get_engine


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('pdf', type=Path)
    p.add_argument('--page', type=int, required=True, help='One-based PDF page index.')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--bbox', nargs=4, type=float, metavar=('X0', 'TOP', 'X1', 'BOTTOM'),
                   help='Optional crop in source PDF points, top-left origin.')
    p.add_argument('--dpi', type=int, default=144)
    args = p.parse_args()
    try:
        if args.pdf.resolve() == args.out.resolve():
            raise ValueError('Output must not overwrite the source PDF.')
        if args.dpi < 36 or args.dpi > 300:
            raise ValueError('DPI must be between 36 and 300.')
        fitz = get_engine()
        with fitz.open(args.pdf) as doc:
            if doc.needs_pass:
                raise ValueError('PDF is encrypted or requires a password.')
            if not 1 <= args.page <= len(doc):
                raise ValueError('Page number outside PDF.')
            page = doc[args.page-1]
            clip = fitz.Rect(args.bbox) if args.bbox else None
            if clip and (clip.is_empty or not page.rect.contains(clip)):
                raise ValueError('Crop must be non-empty and within the PDF page.')
            pix = page.get_pixmap(dpi=args.dpi, clip=clip, alpha=False)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            pix.save(args.out)
    except (OSError, ValueError, RuntimeError) as exc:
        print('Page rendering failed: ' + str(exc), file=sys.stderr)
        raise SystemExit(2)
    print(f'Rendered PDF page {args.page}: {args.out}')


if __name__ == '__main__':
    main()
