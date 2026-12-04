#!/usr/bin/env python3
"""Check a result against the actual case contract; report exactly what was checked."""
import argparse
import json
from pathlib import Path
import sys

TYPES = ("string", "integer", "number", "boolean", "array", "object", "null")
ALIASES = {"str": "string", "text": "string", "int": "integer", "float": "number",
           "num": "number", "bool": "boolean", "list": "array", "dict": "object",
           "obj": "object", "map": "object", "mapping": "object"}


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


def normalize_type(value):
    if isinstance(value, dict):
        value = value.get("type")
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    text = ALIASES.get(text, text)
    return text if text in TYPES else None


def matches(value, expected):
    if expected is None:
        return True
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "null":
        return value is None
    return True


def parse_contract(contract):
    """Return (fields, shape) for the contract shapes seen in practice."""
    if isinstance(contract, list) and contract:
        if all(isinstance(item, str) for item in contract):
            return [{"name": item, "type": None} for item in contract], "field_name_list"
        if all(isinstance(item, dict) for item in contract):
            fields = []
            for item in contract:
                name = item.get("name") or item.get("field") or item.get("key")
                if not isinstance(name, str):
                    return None, None
                fields.append({"name": name, "type": normalize_type(item.get("type"))})
            return fields, "field_objects"
        return None, None
    if isinstance(contract, dict) and contract:
        for key in ("required_fields", "fields", "required"):
            value = contract.get(key)
            if isinstance(value, list) and value and all(isinstance(x, str) for x in value):
                return [{"name": x, "type": None} for x in value], "field_name_list"
            if isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
                fields = []
                for item in value:
                    name = item.get("name") or item.get("field") or item.get("key")
                    if not isinstance(name, str):
                        return None, None
                    fields.append({"name": name, "type": normalize_type(item.get("type"))})
                return fields, "field_objects"
        pairs = [(key, normalize_type(value)) for key, value in contract.items()]
        if all(isinstance(key, str) and kind for key, kind in pairs):
            return [{"name": key, "type": kind} for key, kind in pairs], "field_type_map"
    return None, None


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
            except ImportError:
                # A missing optional dependency must not read as a delivery failure:
                # check the mechanical subset that needs no library and say so.
                required = schema.get("required")
                if isinstance(required, list):
                    errors.extend("missing_contract_field: " + name for name in required
                                  if isinstance(name, str) and name not in result)
                properties = schema.get("properties")
                if isinstance(properties, dict):
                    for name, spec in properties.items():
                        if name not in result:
                            continue
                        expected = normalize_type(spec)
                        if expected and not matches(result[name], expected):
                            errors.append(f"field_type_mismatch: {name} expected {expected}, "
                                          f"got {type(result[name]).__name__}")
                warnings.append("JSON_Schema_validation_unavailable: jsonschema is not installed; "
                                "only required keys and declared top-level types were checked")
                checks.append("schema_required_and_type_subset")
            else:
                try:
                    cls = jsonschema.validators.validator_for(schema)
                    cls.check_schema(schema)
                    errors.extend("schema: " + e.json_path + ": " + e.message for e in cls(schema).iter_errors(result))
                    checks.append("JSON_Schema")
                except Exception as exc:
                    errors.append("schema_validation_failed: " + str(exc))
    else:
        fields, shape = parse_contract(contract)
        if fields is not None:
            checks.append("explicit_top_level_field_presence")
            checks.append("contract_shape:" + str(shape))
            errors.extend("missing_contract_field: " + field["name"] for field in fields
                          if field["name"] not in result)
            typed = [field for field in fields if field["type"] and field["name"] in result]
            for field in typed:
                if not matches(result[field["name"]], field["type"]):
                    errors.append(f"field_type_mismatch: {field['name']} expected {field['type']}, "
                                  f"got {type(result[field['name']]).__name__}")
            if typed:
                checks.append("declared_field_types")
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
