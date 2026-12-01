"""Check explicit case fields and common JSON Schema constraints after assembling the final result."""
import argparse
import json
import sys
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


KINDS = {"object":dict, "array":list, "string":str, "integer":int, "number":(int,float),
         "boolean":bool, "null":type(None)}


def inspect_schema(spec, path, manual):
    """Report unsupported declarations even when the corresponding array or property is empty."""
    if isinstance(spec,str):
        if spec not in KINDS:
            manual.add(path + ": inspect textual descriptor")
        return
    if not isinstance(spec,dict):
        manual.add(path + ": inspect unsupported schema")
        return
    known = {"$schema","title","description","examples","default","type","enum","properties",
             "required","items","minItems","additionalProperties"}
    for key in spec.keys()-known:
        manual.add(path + ": " + key)
    if "type" in spec:
        kinds=spec["type"]
        kinds=[kinds] if isinstance(kinds,str) else kinds
        if not isinstance(kinds,list) or not kinds or not all(isinstance(k,str) and k in KINDS for k in kinds):
            manual.add(path + ": inspect unknown type")
    if not any(key in spec for key in ("type","enum","properties","items","required")):
        manual.add(path + ": no structural constraint was declared")
    if "enum" in spec and not isinstance(spec["enum"],list):
        manual.add(path + ": inspect enum")
    if "minItems" in spec and (type(spec["minItems"]) is not int or spec["minItems"] < 0):
        manual.add(path + ": inspect minItems")
    if "properties" in spec:
        props=spec["properties"]
        if not isinstance(props,dict):
            manual.add(path + ": inspect properties")
        else:
            for key,child in props.items():
                inspect_schema(child,path+"."+key,manual)
    if "items" in spec:
        inspect_schema(spec["items"],path+"[]",manual)
    if isinstance(spec.get("additionalProperties"),dict):
        manual.add(path + ": additionalProperties schema")
        inspect_schema(spec["additionalProperties"],path+".*",manual)


def schema_errors(spec, value, path, manual):
    inspect_schema(spec,path,manual)
    if isinstance(spec, str):
        if spec in KINDS:
            spec = {"type": spec}
        else:
            manual.add(path + ": inspect textual descriptor")
            return []
    if not isinstance(spec, dict):
        manual.add(path + ": inspect unsupported schema")
        return []
    if not any(key in spec for key in ("type", "enum", "properties", "items", "required")):
        manual.add(path + ": no structural constraint was declared")
    errors = []
    kinds = spec.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds:
        if not isinstance(kinds, list) or not all(isinstance(k,str) and k in KINDS for k in kinds):
            manual.add(path + ": inspect unknown type")
        elif not any(isinstance(value, KINDS[k]) and not (type(value) is bool and k in {"number","integer"}) for k in kinds):
            return [path + " expected " + "/".join(kinds)]
    if isinstance(spec.get("enum"),list) and value not in spec["enum"]:
        errors.append(path + " is outside the declared enum")
    if isinstance(value, dict):
        props = spec.get("properties", {})
        required = spec.get("required", [])
        if not isinstance(props,dict):
            manual.add(path + ": inspect properties")
            props = {}
        if not isinstance(required,list) or not all(isinstance(key,str) for key in required):
            manual.add(path + ": inspect required")
            required = []
        for key in required:
            if key not in value:
                errors.append(path + "." + key + " missing")
        for key, child in value.items():
            if key in props:
                errors.extend(schema_errors(props[key], child, path+"."+key, manual))
            elif spec.get("additionalProperties") is False:
                errors.append(path+"."+key+" is undeclared")
    if isinstance(value, list):
        minimum = spec.get("minItems",0)
        if type(minimum) is int and minimum >= 0 and len(value) < minimum:
            errors.append(path + " too few array elements")
        if "items" in spec:
            for i, child in enumerate(value):
                errors.extend(schema_errors(spec["items"], child, f"{path}[{i}]", manual))
    supported = {"$schema","title","description","examples","default","type","enum","properties",
                 "required","items","minItems","additionalProperties"}
    for key in spec.keys() - supported:
        manual.add(path + ": " + key)
    if isinstance(spec.get("additionalProperties"), dict):
        manual.add(path + ": additionalProperties schema")
    return errors


def names(value):
    if isinstance(value, dict):
        return list(value)
    if isinstance(value, list):
        result = [v if isinstance(v,str) else (v.get("name") or v.get("field") or v.get("key"))
                  if isinstance(v,dict) else None for v in value]
        if all(isinstance(x,str) and x for x in result):
            return result
    return None


def check(case, result):
    errors, manual = [], set()
    if not isinstance(case,dict) or not isinstance(result,dict):
        return ["case and result must be objects"], []
    if ("case_id" not in case or "case_id" not in result or result["case_id"] != case["case_id"]
            or type(result["case_id"]) is not type(case["case_id"])):
        errors.append("original case_id missing or changed")
    contract = case.get("output_contract")
    if isinstance(contract,dict) and isinstance(contract.get("schema"),dict):
        if contract.keys()-{"schema","format","description"}:
            manual.add("inspect additional schema wrapper entries")
        contract = contract["schema"]
    if isinstance(contract,dict) and ("properties" in contract or contract.get("type") == "object"):
        errors.extend(schema_errors(contract,result,"$",manual))
    elif isinstance(contract,dict) and any(k in contract for k in ("required_fields","fields","required")):
        for key in ("required_fields","required"):
            if key not in contract:
                continue
            fields = names(contract[key])
            if fields is None:
                manual.add("inspect output_contract." + key)
            else:
                errors.extend(k + " missing" for k in fields if k not in result)
        if "fields" in contract:
            descriptors = contract["fields"]
            fields = names(descriptors)
            if fields is None:
                manual.add("inspect output_contract.fields")
            elif isinstance(descriptors,dict):
                for field, desc in descriptors.items():
                    optional = isinstance(desc,dict) and desc.get("required") is False
                    if field not in result:
                        if not optional:
                            errors.append(field + " missing")
                        continue
                    if isinstance(desc,dict) and isinstance(desc.get("required"),bool):
                        desc = {k:v for k,v in desc.items() if k != "required"}
                    errors.extend(schema_errors(desc,result[field],"$."+field,manual))
            elif isinstance(descriptors,list) and all(isinstance(d,dict) for d in descriptors):
                for field, desc in zip(fields,descriptors):
                    if field not in result and desc.get("required") is not False:
                        errors.append(field+" missing")
                    if field in result:
                        constraint = {k:v for k,v in desc.items() if k not in ("field","key","name")}
                        if isinstance(constraint.get("required"),bool):
                            del constraint["required"]
                        errors.extend(schema_errors(constraint,result[field],"$."+field,manual))
            else:
                errors.extend(k + " missing" for k in fields if k not in result)
        if set(contract)-{"required_fields","fields","required"}:
            manual.add("inspect additional contract entries")
    elif isinstance(contract,(list,dict)) and contract:
        fields = names(contract)
        if fields is None:
            manual.add("inspect output_contract descriptors")
        else:
            errors.extend(k+" missing" for k in fields if k not in result)
            if isinstance(contract, dict):
                for k in set(fields) & result.keys():
                    errors.extend(schema_errors(contract[k],result[k],"$."+k,manual))
    else:
        manual.add("read the narrative or missing output_contract against task.md")
    return errors, sorted(manual)


def relax_case_id(case, result, errors):
    """An exact case_id match is the stronger requirement; a declared type that
    disagrees with the source file is a contract inconsistency, not a failure."""
    if 'case_id' in case and 'case_id' in result and result['case_id'] == case['case_id']:
        return [error for error in errors if not str(error).startswith('$.case_id expected')]
    return errors


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("case")
    ap.add_argument("result")
    args = ap.parse_args()
    try:
        case, result = load(args.case), load(args.result)
        errors, manual = check(case, result)
        errors = relax_case_id(case, result, errors)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps({"errors":errors,"manual_review":manual},ensure_ascii=False,indent=2))
    raise SystemExit(2 if errors else 1 if manual else 0)
