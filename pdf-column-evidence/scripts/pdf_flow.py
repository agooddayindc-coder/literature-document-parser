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

VERSION = "1.1.1"
BACKENDS = ("pymupdf", "pdfplumber", "poppler")
PLATFORM_TOOLS = ("pdf-text-tool", "pdf-render-tool", "ocr-tool")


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


def plumber_module():
    try:
        mod = importlib.import_module("pdfplumber")
        return mod if hasattr(mod, "open") else None
    except ImportError:
        return None


def poppler_versions():
    """Return {'pdftotext': ..., 'pdfinfo': ..., 'pdftoppm': ...} for working binaries."""
    found = {}
    for name in ("pdftotext", "pdfinfo", "pdftoppm"):
        binary = shutil.which(name)
        if not binary:
            continue
        try:
            run = subprocess.run([binary, "-v"], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
        text = (run.stdout + run.stderr).decode("utf-8", errors="replace")
        match = re.search(name + r"\s+version\s+([^\s]+)", text, re.I)
        if run.returncode == 0 and match:
            found[name] = match.group(1)
    return found


def probe_backends():
    """Machine-readable environment report; also used by the Agent to pick a backend."""
    probes = []
    mod = fitz_module()
    probes.append({"name": "pymupdf", "available": bool(mod),
                   "version": getattr(mod, "VersionBind", None) if mod else None,
                   "detail": None if mod else "not importable"})
    plumber = plumber_module()
    probes.append({"name": "pdfplumber", "available": bool(plumber),
                   "version": getattr(plumber, "__version__", None) if plumber else None,
                   "detail": None if plumber else "not importable"})
    poppler = poppler_versions()
    ready = "pdftotext" in poppler and "pdfinfo" in poppler
    probes.append({"name": "poppler", "available": ready,
                   "version": poppler.get("pdftotext"),
                   "detail": None if ready else "pdftotext + pdfinfo required on PATH",
                   "binaries": poppler})
    return probes


def platform_tools():
    return [{"name": name, "on_path": bool(shutil.which(name))} for name in PLATFORM_TOOLS]


def error_chain(exc):
    """Flatten an exception and its causes: pdfplumber wraps pdfminer with an empty message."""
    parts, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        parts.append(type(exc).__name__ + " " + str(exc))
        exc = exc.__cause__ or exc.__context__
    return " ".join(parts).strip()


def rounded(box):
    return [round(float(v), 3) for v in box]


class BackendUnavailable(Exception):
    """The backend cannot run here; try the next one."""


class BackendFailed(Exception):
    """The backend runs but could not open this file; try the next, keep the reason."""


class Reader:
    def __init__(self, path, backend="auto"):
        self.path = str(Path(path).resolve())
        if not Path(path).is_file():
            raise ValueError("missing_input: " + str(path))
        self.probes = probe_backends()
        self.doc = None
        self.plumber = None
        self.count = 0
        names = BACKENDS if backend == "auto" else (backend,)
        reasons, failures = [], []
        for name in names:
            try:
                getattr(self, "_open_" + name)()
                self.backend = name
                break
            except BackendUnavailable as exc:
                reasons.append(f"{name}: {exc}")
                self.close()
            except BackendFailed as exc:
                failures.append(f"{name}: {exc}")
                self.close()
        else:
            if failures:
                raise ValueError("unreadable_pdf: " + failures[0]
                                 + (f". Other probes: {'; '.join(reasons)}" if reasons else ""))
            raise ValueError("missing_dependency: no usable backend; " + "; ".join(reasons)
                             + f". Platform tools may provide extraction: {platform_tools()}. "
                             + "Run `pdf_flow.py probe` for the environment report.")

    def close(self):
        if self.doc is not None:
            try:
                self.doc.close()
            finally:
                self.doc = None
        if self.plumber is not None:
            try:
                self.plumber.close()
            finally:
                self.plumber = None

    # --- backends -------------------------------------------------------
    def _open_pymupdf(self):
        mod = fitz_module()
        if not mod:
            raise BackendUnavailable("PyMuPDF not importable")
        try:
            doc = mod.open(self.path)
        except Exception as exc:
            raise BackendFailed("open failed: " + error_chain(exc)[:200])
        if doc.needs_pass:
            doc.close()
            raise ValueError("encrypted_pdf: password required; do not guess passwords")
        if not doc.is_pdf:
            doc.close()
            raise ValueError("not_a_pdf")
        self.mod = mod
        self.doc = doc
        self.count = len(doc)
        self.version = str(mod.VersionBind)

    def _open_pdfplumber(self):
        mod = plumber_module()
        if not mod:
            raise BackendUnavailable("pdfplumber not importable")
        try:
            doc = mod.open(self.path)
            self.count = len(doc.pages)
        except Exception as exc:
            message = error_chain(exc)
            lowered = message.lower()
            if "password" in lowered or "encrypt" in lowered:
                raise ValueError("encrypted_pdf: password required; do not guess passwords")
            raise BackendFailed("open failed: " + message[:200])
        if not self.count:
            doc.close()
            raise ValueError("empty_pdf: zero pages")
        self.plumber = doc
        self.version = str(getattr(mod, "__version__", "unknown"))

    def _open_poppler(self):
        poppler = poppler_versions()
        if not poppler.get("pdftotext") or not poppler.get("pdfinfo"):
            raise BackendUnavailable("pdftotext + pdfinfo not on PATH")
        info = subprocess.run(["pdfinfo", self.path], capture_output=True, timeout=30)
        if info.returncode:
            detail = info.stderr.decode("utf-8", errors="replace")
            if "password" in detail.lower() or "encrypt" in detail.lower():
                raise ValueError("encrypted_pdf: password required; do not guess passwords")
            raise BackendFailed("pdfinfo failed: " + detail[:200])
        text = info.stdout.decode("utf-8", errors="replace")
        match = re.search(r"^Pages:\s+(\d+)", text, re.M)
        if not match:
            raise BackendUnavailable("pdfinfo reported no page count")
        if re.search(r"^Encrypted:\s+yes", text, re.M):
            raise ValueError("encrypted_pdf: password required; do not guess passwords")
        self.count = int(match.group(1))
        self.version = poppler["pdftotext"]

    # --- pages ----------------------------------------------------------
    def page(self, number):
        if self.backend == "pymupdf":
            return self._pymupdf_page(number)
        if self.backend == "pdfplumber":
            return self._pdfplumber_page(number)
        return self._poppler_page(number)

    def _pymupdf_page(self, number):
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

    def _pdfplumber_page(self, number):
        page = self.plumber.pages[number - 1]
        words = page.extract_words(extra_attrs=["size", "fontname"], keep_blank_chars=False,
                                   use_text_flow=False, x_tolerance=1.5, y_tolerance=2.5)
        lines = []
        for row in _word_rows(words):
            for part in _split_row(row):
                ordered = sorted(part, key=lambda w: w["x0"])
                spans = [{"text": w["text"], "bbox": rounded([w["x0"], w["top"], w["x1"], w["bottom"]]),
                          "font": w.get("fontname") or "", "size": round(float(w.get("size") or 0), 3),
                          "flags": 0, "origin": rounded([w["x0"], w["bottom"]])} for w in ordered]
                text = " ".join(w["text"] for w in ordered)
                if not text.strip():
                    continue
                lines.append({"id": f"p{number:04d}-b{len(lines):04d}-l0000", "page": number,
                              "block": len(lines), "bbox": rounded([min(w["x0"] for w in ordered),
                                                                    min(w["top"] for w in ordered),
                                                                    max(w["x1"] for w in ordered),
                                                                    max(w["bottom"] for w in ordered)]),
                              "text": text, "dir": [1.0, 0.0], "spans": spans})
        images = []
        for item in getattr(page, "images", []) or []:
            box = [item.get("x0"), item.get("top"), item.get("x1"), item.get("bottom")]
            if all(isinstance(v, (int, float)) for v in box) and box[2] > box[0] and box[3] > box[1]:
                size = item.get("srcsize") or (0, 0)
                images.append({"bbox": rounded(box), "width": int(size[0]), "height": int(size[1])})
        return {"page": number, "width": round(float(page.width), 3), "height": round(float(page.height), 3),
                "rotation": getattr(page, "rotation", 0) or 0, "lines": lines, "images": images,
                "coordinate_system": "page points, top-left origin; words joined with single spaces"}

    def _poppler_page(self, number):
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


def _word_rows(words):
    """Group words into visual rows; pdfplumber reports words, not lines."""
    rows = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        size = float(word.get("size") or 10.0)
        if rows and abs(word["top"] - rows[-1]["top"]) <= max(1.5, size * 0.42):
            rows[-1]["words"].append(word)
        else:
            rows.append({"top": word["top"], "words": [word]})
    return [row["words"] for row in rows]


def _split_row(row):
    """Split one visual row at a gutter-sized gap.

    A gutter is an outlier among the word gaps of a row, not merely a wide space,
    so the threshold is derived from the row itself.
    """
    ordered = sorted(row, key=lambda w: w["x0"])
    gaps = [b["x0"] - a["x1"] for a, b in zip(ordered, ordered[1:])]
    positive = [g for g in gaps if g > 0]
    if len(positive) >= 4:
        limit = max(8.0, statistics.median(positive) * 2.2)
    else:
        limit = 8.0
    parts, current = [], [ordered[0]]
    for word, gap in zip(ordered[1:], gaps):
        if gap > limit:
            parts.append(current)
            current = [word]
        else:
            current.append(word)
    parts.append(current)
    return parts


def edge_key(line, page):
    box = line["bbox"]
    if box[1] < page["height"] * .08 or box[3] > page["height"] * .92:
        return re.sub(r"\d+", "#", line["text"].strip()) if len(line["text"]) < 120 else None
    return None


def _union_length(intervals):
    if not intervals:
        return 0.0
    ordered = sorted(intervals)
    total, start, end = 0.0, ordered[0][0], ordered[0][1]
    for low, high in ordered[1:]:
        if low > end:
            total += end - start
            start, end = low, high
        else:
            end = max(end, high)
    return total + end - start


def _longest_hole(intervals, top, bottom):
    """Longest vertical stretch inside [top, bottom] that no line covers."""
    if not intervals:
        return bottom - top
    ordered = sorted(intervals)
    best, cursor = 0.0, top
    for low, high in ordered:
        if low > cursor:
            best = max(best, low - cursor)
        cursor = max(cursor, high)
    return max(best, bottom - cursor)


def find_gutters(lines, width, height):
    """Return every persistent vertical whitespace channel that separates text columns."""
    eligible = [z for z in lines if abs(z["dir"][1]) < .1 and
                z["bbox"][2] - z["bbox"][0] > width * .12]
    if len(eligible) < 8:
        return []
    top = min(z["bbox"][1] for z in eligible)
    bottom = max(z["bbox"][3] for z in eligible)
    span = max(1.0, bottom - top)
    step = max(1.0, width / 420.0)
    samples, x = [], width * .10
    while x <= width * .90:
        left = [z for z in eligible if z["bbox"][2] <= x - 1]
        right = [z for z in eligible if z["bbox"][0] >= x + 1]
        cross = [z for z in eligible if z["bbox"][0] < x - 1 and z["bbox"][2] > x + 1]
        channel = _longest_hole([(z["bbox"][1], z["bbox"][3]) for z in cross], top, bottom) / span
        covered = _union_length([(z["bbox"][1], z["bbox"][3]) for z in cross]) / span
        samples.append({"x": x, "left": len(left), "right": len(right),
                        "channel": channel, "covered": covered})
        x += step
    runs = []
    for sample in samples:
        if sample["channel"] >= .28 and sample["covered"] <= .30 and min(sample["left"], sample["right"]) >= 4:
            if runs and sample["x"] - runs[-1][-1]["x"] <= step * 1.5:
                runs[-1].append(sample)
            else:
                runs.append([sample])
    candidates = []
    for run in runs:
        if len(run) < 2:
            continue
        centre = (run[0]["x"] + run[-1]["x"]) / 2
        width_pt = run[-1]["x"] - run[0]["x"] + step
        support = min(min(s["left"], s["right"]) for s in run)
        candidates.append({"x": centre, "gap": width_pt, "support": support})
    if not candidates:
        return []
    merged = []
    for item in sorted(candidates, key=lambda c: c["x"]):
        if merged and item["x"] - merged[-1]["x"] < width * .045:
            if item["support"] > merged[-1]["support"]:
                merged[-1] = item
        else:
            merged.append(dict(item))
    edges = [min(z["bbox"][0] for z in eligible)] + [c["x"] for c in merged] + \
            [max(z["bbox"][2] for z in eligible)]
    keep = []
    for index, candidate in enumerate(merged):
        low, high = edges[index], edges[index + 2]
        inside = [z for z in eligible if z["bbox"][0] >= low - 1 and z["bbox"][2] <= high + 1]
        if len(inside) >= 3:
            keep.append(candidate)
    # A page rarely needs more than three gutters; keep the best-supported ones.
    keep = sorted(keep, key=lambda c: -c["support"])[:3]
    return sorted(keep, key=lambda c: c["x"])


def row_order(lines):
    return sorted(lines, key=lambda z: (round(z["bbox"][1], 1), z["bbox"][0], z["id"]))


def column_index(line, xs):
    """Column number of a line by horizontal centre, given gutter positions."""
    centre = (line["bbox"][0] + line["bbox"][2]) / 2
    for index, x in enumerate(xs):
        if centre < x:
            return index
    return len(xs)


def column_order(body, gutters):
    """Column-major order inside vertical bands split by full-width lines."""
    xs = [g["x"] for g in gutters]
    left = min(z["bbox"][0] for z in body)
    right = max(z["bbox"][2] for z in body)
    count = len(xs) + 1

    def column_of(line):
        return column_index(line, xs)

    spanning, narrow = [], []
    for line in body:
        box = line["bbox"]
        if any(box[0] < x - 1.5 and box[2] > x + 1.5 for x in xs):
            spanning.append(line)
        else:
            narrow.append(line)
    groups = []
    for line in row_order(spanning):
        if groups and line["bbox"][1] <= groups[-1]["end"] + 3:
            groups[-1]["lines"].append(line)
            groups[-1]["end"] = max(groups[-1]["end"], line["bbox"][3])
        else:
            groups.append({"start": line["bbox"][1], "end": line["bbox"][3], "lines": [line]})
    ordered, issues = [], []
    remaining = narrow[:]
    for group in groups:
        band = [z for z in remaining if (z["bbox"][1] + z["bbox"][3]) / 2 < group["start"]]
        if band:
            taken = {z["id"] for z in band}
            remaining = [z for z in remaining if z["id"] not in taken]
        buckets = [[] for _ in range(count)]
        for line in band:
            buckets[column_of(line)].append(line)
        for bucket in buckets:
            ordered.extend(row_order(bucket))
        ordered.extend(row_order(group["lines"]))
        if any(z["bbox"][1] < group["end"] and z["bbox"][3] > group["start"] for z in remaining):
            issues.append("span_overlaps_column: local order uncertain")
    buckets = [[] for _ in range(count)]
    for line in remaining:
        buckets[column_of(line)].append(line)
    for bucket in buckets:
        ordered.extend(row_order(bucket))
    # Never lose a line if the geometry is inconsistent.
    emitted = {z["id"] for z in ordered}
    for line in body:
        if line["id"] not in emitted:
            ordered.append(line)
            issues.append("unplaced_line_recovered: " + line["id"])
    return ordered, issues


def order_page(page, repeated):
    peripheral, body = [], []
    for line in page["lines"]:
        key = edge_key(line, page)
        numeric_edge = key == "#"
        (peripheral if (key in repeated or numeric_edge) else body).append(line)
    gutters = find_gutters(body, page["width"], page["height"])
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
    # Vector figures and tables may have no embedded raster image at all. Short
    # lines only count as cells when they are short relative to one text column;
    # prose in a narrow column is still full-width prose.
    columns = len(gutters) + 1
    text_width = max(1.0, max((z["bbox"][2] for z in body), default=0.0)
                     - min((z["bbox"][0] for z in body), default=0.0))
    column_width = text_width / columns
    page_fragments = [z for z in body if len(z["text"].strip()) <= 24
                      and z["bbox"][2] - z["bbox"][0] < page["width"] * .18]
    dense = len(page_fragments) / max(1, len(body))
    cells = [z for z in body if len(z["text"].strip()) <= 24
             and z["bbox"][2] - z["bbox"][0] < column_width * .45]
    fragment_rows = 0
    last_top = None
    for z in sorted(cells, key=lambda z: z["bbox"][1]):
        if last_top is None or z["bbox"][1] - last_top > 3:
            fragment_rows += 1
            last_top = z["bbox"][1]
    if fragment_rows >= 10 and dense >= .45:
        issues.append("fragmented_rows: possible vector figure/table; line order does not recover cell or diagram relationships")
    head = [z["text"].strip() for z in sorted(body, key=lambda z: z["bbox"][1])[:3]]
    table_page = any(re.match(r"(?i)^(table|continued|续表|表)\b", text) and len(text) < 90 for text in head)
    if table_page and dense >= .25:
        issues.append("table_page: caption or continuation marker with dense short rows; rows kept in reading order")

    if not gutters:
        ordered, method = row_order(body), "single-column-or-unresolved"
    elif table_page and dense >= .25:
        # Column-major order would group cells by column and break row associations.
        ordered, method = row_order(body), "table-row-order"
    else:
        ordered, extra = column_order(body, gutters)
        issues.extend(extra)
        columns = len(gutters) + 1
        method = {2: "two-column-spanning-bands", 3: "three-column-spanning-bands"}.get(
            columns, "multi-column-spanning-bands")
        if columns >= 3:
            issues.append(f"{columns}_columns_detected: column boundaries are heuristic; verify each boundary visually")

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
    return {"page": page["page"], "method": method, "gutters": gutters,
            "gutter": gutters[0] if len(gutters) == 1 else None,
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
                  "backend_probe": reader.probes,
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
            save_outputs(out, source)
        # Completeness depends on the final inventory, not on the loop body:
        # a resumed run that already holds every page never re-enters the loop.
        failed = any(e.get("kind") == "page_failed" for e in source["errors"])
        source["extraction_complete"] = len(source["pages"]) == reader.count and not failed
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
    if not source.get("pages"):
        errors.append("no_pages_checked: nothing was extracted, so the audit cannot certify an empty inventory")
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
                  "input_sha256": digest(args.pdf), "checked_pages": len(source["pages"]),
                  "backend": source.get("backend")}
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


def probe(args):
    backends = probe_backends()
    report = {"version": VERSION, "python": sys.version.split()[0],
              "backends": backends, "platform_tools": platform_tools(),
              "recommended": next((p["name"] for p in backends if p["available"]), None)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["recommended"] else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sp = ap.add_subparsers(dest="command", required=True)
    p = sp.add_parser("extract")
    p.add_argument("--pdf", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--backend", choices=("auto",) + BACKENDS, default="auto")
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
    p = sp.add_parser("probe", help="report available extraction backends and platform tools")
    p.set_defaults(func=probe)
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
