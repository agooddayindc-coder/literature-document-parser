#!/usr/bin/env python3
"""Check a result against the actual case contract; report exactly what was checked."""
import argparse
import json
from pathlib import Path
import sys


def load(path):
    def reject(value):
        raise ValueError("non-finite JSON number: " + value)
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError("duplicate JSON key: " + key)
            obj[key] = value
        return obj
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=reject, object_pairs_hook=pairs)


def check(case, result, root, files=(), evidence=None):
    errors, warnings, checks = [], [], ["strict_json", "case_id"]
    if not isinstance(case, dict) or not isinstance(result, dict):
        return {"status": "fail", "errors": ["case and result must be objects"], "warnings": [], "checks": checks}
    if "case_id" not in case or result.get("case_id") != case["case_id"]:
        errors.append("case_id missing or different from actual input")
    contract = case.get("output_contract")
    schema = None
    if isinstance(contract, dict):
        if isinstance(contract.get("schema"), dict):
            schema = contract["schema"]
        elif contract.get("type") == "object" or "properties" in contract:
            schema = contract
    if schema:
        # Never resolve remote references or fetch schema resources over the network.
        def external_refs(value):
            if isinstance(value, dict):
                return any((k in ("$ref", "$dynamicRef", "$recursiveRef") and isinstance(v, str) and not v.startswith("#")) or external_refs(v) for k, v in value.items())
            return isinstance(value, list) and any(external_refs(v) for v in value)
        if external_refs(schema):
            errors.append("external_schema_reference: needs explicit local resolution")
        else:
            try:
                import jsonschema
                cls = jsonschema.validators.validator_for(schema)
                cls.check_schema(schema)
                errors.extend("schema: " + e.json_path + ": " + e.message for e in cls(schema).iter_errors(result))
                checks.append("JSON_Schema")
            except ImportError:
                errors.append("JSON_Schema_validation_unavailable: jsonschema dependency missing")
            except Exception as exc:
                errors.append("schema_validation_failed: " + str(exc))
    else:
        fields = None
        if isinstance(contract, list) and all(isinstance(x, str) for x in contract):
            fields = contract
        elif isinstance(contract, dict):
            for key in ("required_fields", "fields", "required"):
                val = contract.get(key)
                if isinstance(val, list) and all(isinstance(x, str) for x in val):
                    fields = val
                    break
        if fields is not None:
            checks.append("explicit_top_level_field_presence")
            errors.extend("missing_contract_field: " + x for x in fields if x not in result)
        else:
            warnings.append("uninterpreted_output_contract: Agent must read and verify the original contract manually")
    root = Path(root).resolve()
    for relative in files:
        path = (root / relative).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            errors.append("artifact_escapes_output: " + relative)
            continue
        if not path.is_file() or path.stat().st_size == 0:
            errors.append("missing_or_empty_artifact: " + relative)
        else:
            checks.append("nonempty_artifact: " + relative)
    if evidence is not None:
        # This optional sidecar is a local audit interface, NOT an official case schema.
        for item in evidence:
            try:
                source_path = (root / item["source_json"]).resolve()
                source_path.relative_to(root)
                source = load(source_path)
                rows = [z for p in source["pages"] if p["page"] == item["page"] for z in p["lines"] if z["id"] == item["line_id"]]
                if len(rows) != 1 or not item.get("quote") or item["quote"] not in rows[0]["text"]:
                    errors.append("evidence_anchor_or_quote_mismatch: " + str(item.get("line_id")))
            except Exception as exc:
                errors.append("evidence_check_failed: " + str(exc))
        checks.append("evidence_quote_location_only")
    warnings.append("Pass covers listed mechanical checks only. It does not establish answer correctness, semantic entailment, full coverage, or truthful status.")
    return {"status": "fail" if errors else "mechanical_pass", "errors": errors, "warnings": warnings, "checks": checks}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--artifact", action="append", default=[], help="case-required path relative to result directory; repeatable")
    ap.add_argument("--evidence", help="optional local quote-anchor audit list; not a platform contract")
    ap.add_argument("--report", required=True)
    args = ap.parse_args()
    try:
        report = check(load(args.case), load(args.result), Path(args.result).parent, args.artifact,
                       load(args.evidence) if args.evidence else None)
    except Exception as exc:
        report = {"status": "fail", "errors": [str(exc)], "warnings": [], "checks": []}
    path = Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return 2 if report["status"] == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
