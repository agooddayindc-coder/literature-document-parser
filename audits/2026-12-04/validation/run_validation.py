"""Local functional/regression tests. Never formal platform test cases or Agent scores."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SUB = ROOT / "submission"
WORK = ROOT / "validation" / "runs" / ("run-" + str(time.time_ns()))
WORK.mkdir(parents=True, exist_ok=True)
try:
    import pymupdf as fitz
except ImportError:
    import fitz


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


flow = module("flow", SUB / "scripts/pdf_flow.py")
delivery = module("delivery", SUB / "scripts/check_delivery.py")
example = module("example", SUB / "examples/make_example.py")


def cli(command, pdf, out, *extra):
    run = subprocess.run([sys.executable, str(SUB / "scripts/pdf_flow.py"), command,
                          "--pdf", str(pdf), "--out", str(out), *extra], capture_output=True, text=True, encoding="utf-8")
    return run


def new_pdf(name, pages=1, kind="text"):
    path = WORK / (name + ".pdf")
    doc = fitz.open()
    for n in range(pages):
        p = doc.new_page(width=600, height=800)
        if kind == "text":
            p.insert_text((45, 30), "RUNNING HEADER", fontsize=10)
            for i in range(8):
                p.insert_text((50, 100 + i * 20), f"Page {n+1} line {i}: native text with verifiable source evidence.")
            p.insert_text((290, 780), str(n+1), fontsize=9)
        elif kind == "chinese":
            for i in range(6):
                p.insert_text((50, 100 + i * 22), f"第{i}行：原始材料与证据位置必须保持一致。", fontname="china-s", fontsize=12)
        elif kind == "scan":
            with fitz.open(WORK / "fixture" / "example.pdf") as original:
                pix = original[0].get_pixmap()
                p.insert_image(p.rect, stream=pix.tobytes("png"))
        elif kind == "table":
            p.insert_text((50, 80), "Table 1. Row associations must be preserved")
            for i in range(8):
                p.insert_text((50, 130 + i * 25), f"Sample{i} independent control group")
                p.insert_text((325, 130 + i * 25), f"Value{i} measured concentration units")
        if kind == "rotated":
            p.insert_text((50, 100), "Rotation is a source coordinate complication")
            p.set_rotation(90)
    if kind == "encrypted":
        doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="test-owner", user_pw="test-reader")
    else:
        doc.save(path)
    doc.close()
    return path


class Functional(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pdf = example.make(WORK / "fixture")
        cls.out = WORK / "normal"
        run = cli("extract", cls.pdf, cls.out)
        assert run.returncode == 0, run.stderr
        cls.source = flow.read_json(cls.out / "source.json")
        cls.parsed = flow.read_json(cls.out / "parsed.json")

    def test_01_independent_marker_order(self):
        expected = flow.read_json(WORK / "fixture/expected.json")["order"]
        rows = {z["id"]: z["text"].split()[0] for z in self.source["pages"][0]["lines"]}
        actual = [rows[x] for x in self.parsed["pages"][0]["body_order"]]
        self.assertEqual(actual, expected)

    def test_02_native_source_reaudit(self):
        self.assertEqual(cli("audit", self.pdf, self.out).returncode, 0)

    def mutate(self, name, target, change):
        out = WORK / name
        out.mkdir(exist_ok=True)
        for filename in ("source.json", "parsed.json"):
            obj = copy.deepcopy(self.source if filename == "source.json" else self.parsed)
            if filename == target:
                change(obj)
            flow.write_json(out / filename, obj)
        return cli("audit", self.pdf, out), out

    def test_03_missing_line(self):
        run, _ = self.mutate("missing-line", "parsed.json", lambda d: d["pages"][0]["body_order"].pop())
        self.assertEqual(run.returncode, 2)

    def test_04_duplicate_line(self):
        run, _ = self.mutate("duplicate-line", "parsed.json", lambda d: d["pages"][0]["body_order"].append(d["pages"][0]["body_order"][0]))
        self.assertEqual(run.returncode, 2)

    def test_05_tampered_source_text(self):
        run, _ = self.mutate("tampered", "source.json", lambda d: d["pages"][0]["lines"][0].update(text="Fabricated scientific claim"))
        self.assertEqual(run.returncode, 2)

    def test_06_wrong_order_can_pass_structural_audit(self):
        run, _ = self.mutate("semantic-counterexample", "parsed.json", lambda d: d["pages"][0]["body_order"].reverse())
        self.assertEqual(run.returncode, 0)  # Documented limit, not a semantic success.

    def test_07_missing_input(self):
        run = cli("extract", WORK / "absent.pdf", WORK / "missing-input")
        self.assertEqual(run.returncode, 2)
        self.assertTrue((WORK / "missing-input/failure.json").exists())

    def test_08_corrupt_input(self):
        path = WORK / "corrupt.pdf"
        path.write_bytes(b"%PDF-1.7\ntruncated invalid PDF")
        self.assertEqual(cli("extract", path, WORK / "corrupt").returncode, 2)

    def test_09_encrypted_input(self):
        path = new_pdf("encrypted", kind="encrypted")
        self.assertEqual(cli("extract", path, WORK / "encrypted").returncode, 2)
        self.assertIn("encrypted_pdf", (WORK / "encrypted/failure.json").read_text())

    def test_10_blank_page_explicit_gap(self):
        path = new_pdf("blank", kind="blank")
        self.assertEqual(cli("extract", path, WORK / "blank").returncode, 0)
        self.assertTrue(flow.read_json(WORK / "blank/parsed.json")["pages"][0]["issues"])

    def test_11_scan_not_claimed_as_text(self):
        path = new_pdf("scan", kind="scan")
        self.assertEqual(cli("extract", path, WORK / "scan").returncode, 0)
        d = flow.read_json(WORK / "scan/parsed.json")
        self.assertEqual(d["status"], "extracted_needs_review")
        self.assertTrue(any("no_body_text" in s for s in d["pages"][0]["issues"]))

    def test_12_chinese_unicode_preservation(self):
        path = new_pdf("chinese", kind="chinese")
        self.assertEqual(cli("extract", path, WORK / "chinese").returncode, 0)
        lines = flow.read_json(WORK / "chinese/source.json")["pages"][0]["lines"]
        self.assertIn("原始材料", lines[0]["text"])
        self.assertEqual(cli("audit", path, WORK / "chinese").returncode, 0)

    def test_13_checkpoint_resume_and_headers(self):
        path = new_pdf("long", pages=40)
        out = WORK / "long"
        # Clean restart uses extract without --resume; output input hash may change because PDF IDs change.
        if (out / "source.json").exists():
            out = WORK / ("long-" + str(time.time_ns()))
        self.assertEqual(cli("extract", path, out, "--max-pages", "3").returncode, 0)
        self.assertEqual(flow.read_json(out / "parsed.json")["status"], "partial")
        self.assertEqual(cli("audit", path, out).returncode, 0)
        self.assertEqual(cli("extract", path, out, "--resume", "--max-pages", "50").returncode, 0)
        source = flow.read_json(out / "source.json")
        self.assertEqual(len(source["pages"]), 40)
        self.assertTrue(source["extraction_complete"])
        layout = flow.read_json(out / "parsed.json")
        self.assertTrue(all(len(p["peripheral_order"]) == 2 for p in layout["pages"]))
        self.assertEqual(cli("audit", path, out).returncode, 0)

    def test_14_changed_input_invalidates_resume(self):
        path = new_pdf("changed")
        self.assertEqual(cli("extract", path, self.out, "--resume").returncode, 2)

    def test_15_rotated_flag(self):
        path = new_pdf("rotated", kind="rotated")
        self.assertEqual(cli("extract", path, WORK / "rotated").returncode, 0)
        self.assertTrue(any("rotated_page" in s for s in flow.read_json(WORK / "rotated/parsed.json")["pages"][0]["issues"]))

    def test_16_poppler_fallback(self):
        if not shutil.which("pdftotext") or not shutil.which("pdfinfo"):
            self.skipTest("Poppler not available")
        out = WORK / "poppler"
        self.assertEqual(cli("extract", self.pdf, out, "--backend", "poppler").returncode, 0)
        self.assertTrue(flow.read_json(out / "source.json")["extraction_complete"])
        self.assertGreater(len(flow.read_json(out / "source.json")["pages"][0]["lines"]), 30)
        self.assertEqual(cli("audit", self.pdf, out).returncode, 0)

    def test_17_case_contract_and_artifact(self):
        case = {"case_id": "local-only", "output_contract": {"required_fields": ["answer", "status", "sources"]}}
        result = {"case_id": "local-only", "answer": "example", "status": "partial", "sources": []}
        self.assertEqual(delivery.check(case, result, WORK)["status"], "mechanical_pass")
        self.assertEqual(delivery.check(case, {"case_id": "different"}, WORK)["status"], "fail")
        self.assertEqual(delivery.check(case, result, WORK, ["missing-artifact.csv"])["status"], "fail")
        self.assertEqual(delivery.check(case, result, WORK, ["../outside"])["status"], "fail")

    def test_18_json_schema_type_error(self):
        case = {"case_id": "local-only", "output_contract": {"type": "object", "properties": {"answer": {"type": "number"}}, "required": ["answer"]}}
        self.assertEqual(delivery.check(case, {"case_id": "local-only", "answer": "wrong type"}, WORK)["status"], "fail")
        self.assertEqual(delivery.check(case, {"case_id": "local-only", "answer": 3}, WORK)["status"], "mechanical_pass")

    def test_19_evidence_wrong_quote(self):
        case = {"case_id": "local-only", "output_contract": ["case_id"]}
        z = self.source["pages"][0]["lines"][0]
        ev = [{"source_json": "normal/source.json", "page": 1, "line_id": z["id"], "quote": z["text"]}]
        self.assertEqual(delivery.check(case, {"case_id": "local-only"}, WORK, evidence=ev)["status"], "mechanical_pass")
        ev[0]["quote"] = "unreported invented number"
        self.assertEqual(delivery.check(case, {"case_id": "local-only"}, WORK, evidence=ev)["status"], "fail")

    def test_20_table_semantic_counterexample(self):
        path = new_pdf("table", kind="table")
        out = WORK / "table"
        self.assertEqual(cli("extract", path, out).returncode, 0)
        self.assertEqual(cli("audit", path, out).returncode, 0)
        p = flow.read_json(out / "parsed.json")["pages"][0]
        self.assertEqual(p["method"], "two-column-spanning-bands")
        # It outputs labels as a column, not label-value records. Explicitly NOT table reconstruction.
        self.assertTrue(p["review_required"])

    def test_21_strict_json(self):
        p = WORK / "bad.json"
        for value in ('{"x":1,"x":2}', '{"x":NaN}'):
            p.write_text(value, encoding="utf-8")
            with self.assertRaises(ValueError):
                delivery.load(p)

    def test_22_refresh_after_manual_order_fix(self):
        out = WORK / "refresh"
        out.mkdir(exist_ok=True)
        changed = copy.deepcopy(self.parsed)
        changed["pages"][0]["body_order"].reverse()
        flow.write_json(out / "source.json", self.source)
        flow.write_json(out / "parsed.json", changed)
        original_hash = flow.digest(out / "source.json")
        run = subprocess.run([sys.executable, str(SUB / "scripts/pdf_flow.py"), "refresh", "--out", str(out)], capture_output=True)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(original_hash, flow.digest(out / "source.json"))
        view = (out / "reading.md").read_text(encoding="utf-8")
        self.assertLess(view.index("BR7"), view.index("TITLE"))

    def test_23_external_schema_references_refused(self):
        for ref in ("https://example.invalid/a", "//example.invalid/a", "other-schema.json", "file:///a"):
            case = {"case_id": "local-only", "output_contract": {"type": "object", "properties": {"x": {"$ref": ref}}}}
            report = delivery.check(case, {"case_id": "local-only", "x": 1}, WORK)
            self.assertIn("external_schema_reference", report["errors"][0])


def benchmark():
    source = flow.read_json(WORK / "normal/source.json")
    expected = flow.read_json(WORK / "fixture/expected.json")["order"]
    rank = {x: i for i, x in enumerate(expected)}
    page = source["pages"][0]
    rows = [z for z in page["lines"] if z["text"].split()[0] in rank]
    lookup = {z["id"]: z for z in rows}
    gutter = flow.find_gutters(rows, page["width"], page["height"])[0]["x"]
    methods = {
        "native_paint_order": lambda: rows,
        "top_left_yx": lambda: flow.row_order(rows),
        "ablation_columns_without_spanning_bands": lambda: flow.row_order([z for z in rows if z["bbox"][2] <= gutter]) + flow.row_order([z for z in rows if z["bbox"][0] >= gutter]) + flow.row_order([z for z in rows if z["bbox"][0] < gutter < z["bbox"][2]]),
        "skill_spanning_bands": lambda: [lookup[x] for x in flow.order_page(page, set())["body_order"]],
    }
    results = {}
    for name, fn in methods.items():
        times = []
        for _ in range(3):
            start = time.perf_counter()
            output = fn()
            times.append((time.perf_counter() - start) * 1000)
        markers = [z["text"].split()[0] for z in output]
        indices = [rank[m] for m in markers]
        errors = sum(a > b for i, a in enumerate(indices) for b in indices[i+1:])
        results[name] = {"pairwise_order_errors": errors, "possible_pairs": len(rank) * (len(rank)-1) // 2,
                         "exact_order": markers == expected, "markers_preserved": len(markers),
                         "median_sort_ms_3_runs": round(statistics.median(times), 4)}
    return {"kind": "tool_level_same_extracted_input_NOT_agent_comparison", "sample_count": 1,
            "fixture": "original synthetic spanning two-column PDF", "methods": results}


if __name__ == "__main__":
    started = time.perf_counter()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Functional)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    report = {"work_directory": str(WORK), "tests_run": result.testsRun, "failures": [str(t) for t, _ in result.failures],
              "errors": [str(t) for t, _ in result.errors], "skipped": [str(t) for t, _ in result.skipped],
              "elapsed_seconds": round(time.perf_counter() - started, 3),
              "python": sys.version, "pymupdf": str(fitz.VersionBind), "benchmark": benchmark()}
    flow.write_json(ROOT / "validation/results.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if result.wasSuccessful() else 1)
