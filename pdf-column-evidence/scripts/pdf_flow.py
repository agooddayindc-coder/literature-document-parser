#!/usr/bin/env python3
"""Evidence-preserving PDF line extraction and column ordering. No network calls."""
import argparse
from collections import Counter
import hashlib
import importlib
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

VERSION = "1.0.0"


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fitz_module():
    for name in ("pymupdf", "fitz"):
        try:
            mod = importlib.import_module(name)
            if hasattr(mod, "open") and hasattr(mod, "Rect"):
                return mod
        except ImportError:
            pass
    return None


def rounded(box):
    return [round(float(v), 3) for v in box]


class Reader:
    def __init__(self, path, backend="auto"):
        self.path = str(Path(path).resolve())
        if not Path(path).is_file():
            raise ValueError("missing_input: " + str(path))
        self.mod = fitz_module() if backend != "poppler" else None
        self.doc = None
        if self.mod:
            self.doc = self.mod.open(self.path)
            if self.doc.needs_pass:
                self.doc.close()
                raise ValueError("encrypted_pdf: password required; do not guess passwords")
            if not self.doc.is_pdf:
                self.doc.close()
                raise ValueError("not_a_pdf")
            self.count = len(self.doc)
            self.backend = "pymupdf"
            self.version = str(self.mod.VersionBind)
        else:
            if backend == "pymupdf":
                raise ValueError("missing_dependency: PyMuPDF")
            if not shutil.which("pdftotext") or not shutil.which("pdfinfo"):
                raise ValueError("missing_dependency: need PyMuPDF OR pdftotext + pdfinfo")
            info = subprocess.run(["pdfinfo", self.path], capture_output=True, timeout=30)
            txt = info.stdout.decode("utf-8", errors="replace")
            if info.returncode:
                raise ValueError("unreadable_pdf: " + info.stderr.decode("utf-8", errors="replace")[:500])
            m = re.search(r"^Pages:\s+(\d+)", txt, re.M)
            if not m:
                raise ValueError("pdfinfo_missing_page_count")
            self.count = int(m.group(1))
            self.backend = "poppler"
            version = subprocess.run(["pdftotext", "-v"], capture_output=True, timeout=10)
            if version.returncode:
                raise ValueError("unusable_dependency: pdftotext -v failed; select a working runtime binary via PATH")
            version_text = (version.stdout + version.stderr).decode("utf-8", errors="replace")
            match = re.search(r"pdftotext version\s+([^\s]+)", version_text, re.I)
            self.version = match.group(0) if match else "binary-sha256:" + digest(shutil.which("pdftotext"))

    def close(self):
        if self.doc is not None:
            self.doc.close()

    def page(self, number):
        if self.doc is not None:
            page = self.doc[number - 1]
            data = page.get_text("dict", flags=self.mod.TEXTFLAGS_DICT & ~self.mod.TEXT_PRESERVE_IMAGES, sort=False)
            lines, images = [], []
            for bi, block in enumerate(data["blocks"]):
                if block["type"] != 0:
                    continue
                for li, line in enumerate(block["lines"]):
                    spans = [{"text": s["text"], "bbox": rounded(s["bbox"]),
                              "font": s["font"], "size": round(s["size"], 3),
                              "flags": s["flags"], "origin": rounded(s["origin"])} for s in line["spans"]]
                    text = "".join(s["text"] for s in spans)
                    if not text.strip():
                        continue
                    lines.append({"id": f"p{number:04d}-b{bi:04d}-l{li:04d}", "page": number,
                                  "block": bi, "bbox": rounded(line["bbox"]), "text": text,
                                  "dir": rounded(line.get("dir", [1, 0])), "spans": spans})
            try:
                images = [{"bbox": rounded(x["bbox"]), "width": x["width"], "height": x["height"]}
                          for x in page.get_image_info()]
            except (AttributeError, RuntimeError):
                pass
            return {"page": number, "width": data["width"], "height": data["height"],
                    "rotation": page.rotation, "lines": lines, "images": images,
                    "coordinate_system": "unrotated page points, top-left origin"}
        run = subprocess.run(["pdftotext", "-f", str(number), "-l", str(number),
                              "-bbox-layout", "-enc", "UTF-8", self.path, "-"],
                             capture_output=True, timeout=40)
        if run.returncode:
            raise ValueError("pdftotext_failed: " + run.stderr.decode("utf-8", errors="replace")[:500])
        # Some distributions wrap stdout with diagnostic banners. Select the XML
        # document boundaries without modifying any text inside the document.
        payload = run.stdout
        start = payload.find(b"<?xml")
        if start < 0:
            start = payload.find(b"<html")
        end = payload.rfind(b"</html>")
        if start < 0 or end < start:
            raise ValueError("pdftotext_missing_bbox_xml")
        root = ET.fromstring(payload[start:end + len(b"</html>")])
        pages = [e for e in root.iter() if e.tag.split("}")[-1] == "page"]
        if len(pages) != 1:
            raise ValueError("pdftotext_page_count_mismatch")
        page = pages[0]
        lines = []
        for bi, block in enumerate(e for e in page.iter() if e.tag.split("}")[-1] == "block"):
            for li, line in enumerate(e for e in block if e.tag.split("}")[-1] == "line"):
                words = [e for e in line if e.tag.split("}")[-1] == "word"]
                text = " ".join("".join(e.itertext()) for e in words)
                if text.strip():
                    box = [float(line.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax")]
                    lines.append({"id": f"p{number:04d}-b{bi:04d}-l{li:04d}", "page": number,
                                  "block": bi, "bbox": rounded(box), "text": text,
                                  "dir": [1.0, 0.0], "spans": []})
        return {"page": number, "width": float(page.attrib["width"]),
                "height": float(page.attrib["height"]), "rotation": None,
                "lines": lines, "images": [], "coordinate_system": "Poppler bbox page points, top-left origin"}


def edge_key(line, page):
    box = line["bbox"]
    if box[1] < page["height"] * .08 or box[3] > page["height"] * .92:
        return re.sub(r"\d+", "#", line["text"].strip()) if len(line["text"]) < 120 else None
    return None


def find_gutter(lines, width):
    """Find one persistent gap supported by substantial horizontal text on both sides."""
    eligible = [x for x in lines if abs(x["dir"][1]) < .1 and
                x["bbox"][2] - x["bbox"][0] > width * .12]
    best = None
    for step in range(28, 73):
        x = width * step / 100
        left = [z for z in eligible if z["bbox"][2] <= x - 3]
        right = [z for z in eligible if z["bbox"][0] >= x + 3]
        cross = [z for z in eligible if z["bbox"][2] > x - 3 and z["bbox"][0] < x + 3]
        if min(len(left), len(right)) < 4 or len(cross) > .35 * len(eligible):
            continue
        overlap = min(max(z["bbox"][3] for z in left), max(z["bbox"][3] for z in right)) - max(
            min(z["bbox"][1] for z in left), min(z["bbox"][1] for z in right))
        if overlap < 24:
            continue
        gap = min(z["bbox"][0] for z in right) - max(z["bbox"][2] for z in left)
        score = min(len(left), len(right)) * 3 + len(left) + len(right) - len(cross) * 4 - abs(step - 50) * .05
        if best is None or score > best[0]:
            best = (score, (min(z["bbox"][0] for z in right) + max(z["bbox"][2] for z in left)) / 2, gap)
    return None if best is None else {"x": round(best[1], 3), "gap": round(best[2], 3)}


def row_order(lines):
    return sorted(lines, key=lambda z: (round(z["bbox"][1], 1), z["bbox"][0], z["id"]))


def order_page(page, repeated):
    peripheral, body = [], []
    for line in page["lines"]:
        key = edge_key(line, page)
        numeric_edge = key == "#"
        (peripheral if (key in repeated or numeric_edge) else body).append(line)
    gutter = find_gutter(body, page["width"])
    issues = []
    if page["rotation"]:
        issues.append("rotated_page: inspect orientation and coordinate convention")
    if any(abs(z["dir"][1]) > .1 for z in body):
        issues.append("nonhorizontal_text: reading direction needs visual review")
    if not body:
        issues.append("no_body_text: blank/image-only/unreadable must be distinguished visually")
    elif sum(len(z["text"]) for z in body) < 100:
        issues.append("sparse_text: possible scan, image content or legitimately sparse page")
    if any("\ufffd" in z["text"] or any(0xE000 <= ord(c) <= 0xF8FF for c in z["text"]) for z in body):
        issues.append("suspect_font_mapping: replacement/private-use characters")
    if page["images"]:
        issues.append("image_regions: text extraction cannot establish image content coverage")
    # Vector figures and tables may have no embedded raster image at all.
    fragments = [z for z in body if len(z["text"].strip()) <= 24 and z["bbox"][2] - z["bbox"][0] < page["width"] * .18]
    dense_rows = Counter(round((z["bbox"][1] + z["bbox"][3]) / 10) for z in fragments)
    if sum(v for v in dense_rows.values() if v >= 3) >= 8:
        issues.append("fragmented_rows: possible vector figure/table; line order does not recover cell or diagram relationships")
    if not gutter:
        ordered, method = row_order(body), "single-column-or-unresolved"
    else:
        x = gutter["x"]
        spans = row_order([z for z in body if z["bbox"][0] < x < z["bbox"][2]])
        narrow = [z for z in body if z not in spans]
        groups = []
        for z in spans:
            if groups and z["bbox"][1] <= groups[-1]["end"] + 3:
                groups[-1]["lines"].append(z)
                groups[-1]["end"] = max(groups[-1]["end"], z["bbox"][3])
            else:
                groups.append({"start": z["bbox"][1], "end": z["bbox"][3], "lines": [z]})
        ordered = []
        remaining = narrow[:]
        for group in groups:
            band = [z for z in remaining if (z["bbox"][1] + z["bbox"][3]) / 2 < group["start"]]
            remaining = [z for z in remaining if z not in band]
            ordered.extend(row_order([z for z in band if z["bbox"][2] <= x]))
            ordered.extend(row_order([z for z in band if z["bbox"][0] >= x]))
            ordered.extend(row_order(group["lines"]))
            if any(z["bbox"][1] < group["end"] and z["bbox"][3] > group["start"] for z in remaining):
                issues.append("span_overlaps_column: local order uncertain")
        ordered.extend(row_order([z for z in remaining if z["bbox"][2] <= x]))
        ordered.extend(row_order([z for z in remaining if z["bbox"][0] >= x]))
        method = "two-column-spanning-bands"
    candidates = []
    for z in body:
        t = z["text"].strip()
        role = None
        if re.match(r"^(?:Fig(?:ure)?\.?|Table|图|表)\s*\d", t, re.I):
            role = "caption_candidate"
        elif re.match(r"^(?:\d+(?:\.\d+)*\s+\S|Abstract$|References$|摘要$|参考文献$)", t, re.I) and len(t) < 120:
            role = "heading_candidate"
        elif re.search(r"\(\d+[a-z]?\)\s*$", t) and len(t) < 100:
            role = "equation_or_citation_candidate"
        if role:
            candidates.append({"line_id": z["id"], "role": role, "verified": False})
    return {"page": page["page"], "method": method, "gutter": gutter,
            "body_order": [z["id"] for z in ordered],
            "peripheral_order": [z["id"] for z in row_order(peripheral)],
            "candidates": candidates, "issues": sorted(set(issues)),
            "review_required": True}


def derive(source):
    counts = Counter()
    for page in source["pages"]:
        counts.update({edge_key(z, page) for z in page["lines"]} - {None})
    repeated = {k for k, count in counts.items() if count >= max(2, math.ceil(len(source["pages"]) * .5))}
    return {"version": VERSION, "input_sha256": source["input_sha256"],
            "page_count": source["page_count"], "processed_pages": len(source["pages"]),
            "status": "extracted_needs_review" if source["extraction_complete"] else "partial",
            "semantic_validation": "not_performed", "errors": source["errors"],
            "pages": [order_page(p, repeated) for p in source["pages"]]}


def save_outputs(out, source, parsed=None):
    parsed = derive(source) if parsed is None else parsed
    write_json(out / "source.json", source)
    write_json(out / "parsed.json", parsed)
    parts = ["# Extracted reading order (unverified)", "", "Physical PDF pages are 1-based. Original line breaks and text are retained.", ""]
    for page, layout in zip(source["pages"], parsed["pages"]):
        lookup = {z["id"]: z for z in page["lines"]}
        parts.extend([f"## PDF page {page['page']}", ""])
        for title, key in (("Body", "body_order"), ("Peripheral candidates (retained)", "peripheral_order")):
            parts.extend([f"### {title}", ""])
            for ident in layout[key]:
                z = lookup[ident]
                parts.extend([f"[{ident}] bbox={z['bbox']}", z["text"], ""])
        parts.extend(["Review flags: " + "; ".join(layout["issues"]), ""])
    temp = out / "reading.md.tmp"
    temp.write_text("\n".join(parts), encoding="utf-8")
    temp.replace(out / "reading.md")
    return parsed


def refresh(args):
    out = Path(args.out)
    source, parsed = read_json(out / "source.json"), read_json(out / "parsed.json")
    if source["input_sha256"] != parsed["input_sha256"]:
        raise ValueError("source_layout_hash_mismatch")
    if [p["page"] for p in source["pages"]] != [p["page"] for p in parsed["pages"]]:
        raise ValueError("source_layout_page_mismatch")
    for page, layout in zip(source["pages"], parsed["pages"]):
        if Counter(z["id"] for z in page["lines"]) != Counter(layout["body_order"] + layout["peripheral_order"]):
            raise ValueError("missing_duplicate_or_extra_line")
    save_outputs(out, source, parsed)
    print(json.dumps({"status": "derived_view_refreshed", "semantic_status": "unverified"}))
    return 0


def extract(args):
    started = time.monotonic()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sha = digest(args.pdf)
    reader = Reader(args.pdf, args.backend)
    try:
        old = read_json(out / "source.json") if (out / "source.json").exists() else None
        if old and old["input_sha256"] != sha:
            raise ValueError("input_changed: use a new output directory; old evidence was preserved")
        if args.resume and old and (old["backend"] != reader.backend or old["backend_version"] != reader.version or old["version"] != VERSION):
            raise ValueError("resume_version_changed: use a new output directory")
        source = {"version": VERSION, "input_file": str(Path(args.pdf).resolve()), "input_sha256": sha,
                  "backend": reader.backend, "backend_version": reader.version,
                  "page_count": reader.count, "pages": [], "errors": [], "extraction_complete": False,
                  "text_policy": "no dehyphenation, normalization or scientific correction"}
        if args.resume and old:
            source["pages"] = old["pages"]
        save_outputs(out, source)
        already = {p["page"] for p in source["pages"]}
        for number in range(1, reader.count + 1):
            if number in already:
                continue
            if len(source["pages"]) >= args.max_pages or time.monotonic() - started >= args.seconds:
                source["errors"].append({"kind": "budget_limit", "next_page": number})
                break
            try:
                source["pages"].append(reader.page(number))
            except Exception as exc:
                source["errors"].append({"kind": "page_failed", "page": number, "reason": str(exc)[:600]})
            source["pages"].sort(key=lambda p: p["page"])
            source["extraction_complete"] = len(source["pages"]) == reader.count
            save_outputs(out, source)
        source["elapsed_seconds"] = round(time.monotonic() - started, 4)
        parsed = save_outputs(out, source)
        print(json.dumps({"status": parsed["status"], "backend": reader.backend,
                          "pages": len(source["pages"]), "total_pages": reader.count,
                          "elapsed_seconds": source["elapsed_seconds"],
                          "issues": sum(len(p["issues"]) for p in parsed["pages"])}, ensure_ascii=False))
        return 0
    finally:
        reader.close()


def audit(args):
    """Re-extract actual PDF; do not trust the generated inventory as ground truth."""
    out = Path(args.out)
    source, parsed = read_json(out / "source.json"), read_json(out / "parsed.json")
    errors, warnings = [], ["Structural audit cannot prove reading order, glyph fidelity, task coverage or scientific correctness."]
    if digest(args.pdf) != source.get("input_sha256") or source.get("input_sha256") != parsed.get("input_sha256"):
        errors.append("input_hash_mismatch")
    reader = Reader(args.pdf, source["backend"])
    try:
        if source.get("backend_version") != reader.version:
            errors.append("backend_version_changed: exact re-extraction is not comparable")
        for label, values in (("source_pages", source["pages"]), ("parsed_pages", parsed["pages"])):
            ids = [p["page"] for p in values]
            if len(set(ids)) != len(ids):
                errors.append(label + ":duplicate")
        if {p["page"] for p in source["pages"]} != {p["page"] for p in parsed["pages"]}:
            errors.append("source_layout_page_mismatch")
        if source["page_count"] != reader.count or parsed["page_count"] != reader.count:
            errors.append("page_count_mismatch")
        if {p["page"] for p in source["pages"]} != set(range(1, reader.count + 1)):
            warnings.append("partial_page_coverage")
            if source["extraction_complete"] or parsed["status"] != "partial":
                errors.append("false_complete_status")
        layouts = {p["page"]: p for p in parsed["pages"]}
        for page in source["pages"]:
            n = page["page"]
            actual = reader.page(n)
            if page != actual:
                errors.append(f"p{n}: source_differs_from_actual_pdf")
            ids = [z["id"] for z in actual["lines"]]
            layout = layouts.get(n, {})
            ordered = layout.get("body_order", []) + layout.get("peripheral_order", [])
            if Counter(ids) != Counter(ordered):
                errors.append(f"p{n}: missing_duplicate_or_extra_line")
        report = {"structural_status": "pass" if not errors else "fail", "errors": errors,
                  "warnings": warnings, "semantic_status": "unverified",
                  "input_sha256": digest(args.pdf), "checked_pages": len(source["pages"])}
        write_json(out / "audit.json", report)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if not errors else 2
    finally:
        reader.close()


def render(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    mod = fitz_module()
    numbers = sorted({int(n) for n in args.pages.split(",")})
    if any(n < 1 for n in numbers):
        raise ValueError("pages must be 1-based positive integers")
    if not mod:
        if not shutil.which("pdftoppm"):
            raise ValueError("missing_dependency: PyMuPDF or pdftoppm required for previews")
        for n in numbers:
            run = subprocess.run(["pdftoppm", "-f", str(n), "-l", str(n), "-singlefile", "-scale-to", "1800",
                                  "-png", args.pdf, str(out / f"page-{n:04d}")], capture_output=True, timeout=40)
            if run.returncode:
                raise ValueError("render_failed: " + run.stderr.decode(errors="replace")[:500])
        print(json.dumps({"rendered": numbers, "overlay": False}))
        return 0
    with mod.open(args.pdf) as doc:
        parsed = read_json(args.layout) if args.layout else None
        source = read_json(Path(args.layout).parent / "source.json") if parsed else None
        if source and source["input_sha256"] != digest(args.pdf):
            raise ValueError("preview_input_hash_mismatch")
        for n in numbers:
            page = doc[n - 1]
            matrix = mod.Matrix(min(2, 1800 / max(page.rect.width, page.rect.height)), min(2, 1800 / max(page.rect.width, page.rect.height)))
            page.get_pixmap(matrix=matrix, alpha=False).save(str(out / f"page-{n:04d}.png"))
            if parsed:
                layout = next(p for p in parsed["pages"] if p["page"] == n)
                raw = next(p for p in source["pages"] if p["page"] == n)
                lookup = {z["id"]: z for z in raw["lines"]}
                for i, ident in enumerate(layout["body_order"] + layout["peripheral_order"], 1):
                    b = mod.Rect(lookup[ident]["bbox"])
                    page.draw_rect(b, color=(1, 0, 0), width=.35, overlay=True)
                    page.insert_text((max(0, b.x0 - 14), max(7, b.y0 + 6)), str(i), fontsize=6, color=(0, 0, 1))
                page.get_pixmap(matrix=matrix, alpha=False).save(str(out / f"page-{n:04d}-order.png"))
    print(json.dumps({"rendered": numbers, "overlay": bool(args.layout)}))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sp = ap.add_subparsers(dest="command", required=True)
    p = sp.add_parser("extract")
    p.add_argument("--pdf", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--backend", choices=["auto", "pymupdf", "poppler"], default="auto")
    p.add_argument("--seconds", type=float, default=180)
    p.add_argument("--max-pages", type=int, default=300)
    p.add_argument("--resume", action="store_true")
    p.set_defaults(func=extract)
    p = sp.add_parser("audit")
    p.add_argument("--pdf", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=audit)
    p = sp.add_parser("refresh", help="regenerate reading.md from reviewed order arrays, preserving raw source")
    p.add_argument("--out", required=True)
    p.set_defaults(func=refresh)
    p = sp.add_parser("render")
    p.add_argument("--pdf", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--pages", required=True, help="physical PDF pages: 1,2,5")
    p.add_argument("--layout", help="parsed.json for order overlays; PyMuPDF required")
    p.set_defaults(func=render)
    args = ap.parse_args()
    try:
        return args.func(args)
    except Exception as exc:
        failure = {"status": "failed", "command": args.command, "reason": type(exc).__name__ + ": " + str(exc)[:1000]}
        if getattr(args, "out", None):
            write_json(Path(args.out) / "failure.json", failure)
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
