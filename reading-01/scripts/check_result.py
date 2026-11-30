"""Check the case ID, declared result fields and explicitly named output files."""

import argparse
import json
from pathlib import Path
import sys


SCHEMA_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
SCHEMA_BRANCHES = {"$ref", "anyOf", "oneOf", "if", "dependentRequired", "dependentSchemas"}


def fields(spec, review):
    """Return named slots and their descriptions for the non-JSON-Schema forms."""
    if isinstance(spec, dict):
        return list(spec.items())
    named = []
    for entry in spec if isinstance(spec, list) else [spec]:
        if isinstance(entry, str) and entry and not any(c.isspace() for c in entry):
            named.append((entry, {}))
        elif isinstance(entry, dict):
            name = next((entry[k] for k in ("name", "field", "field_name", "key")
                         if isinstance(entry.get(k), str) and entry[k]), None)
            if name is not None:
                named.append((name, entry))
            else:
                review.add("Review the unnamed field description in output_contract.")
        else:
            review.add("Read the free-form or unnamed requirement in output_contract.")
    return named


def check_schema(schema, value, at, errors, review):
    """Walk required object members, nested properties, array items and allOf."""
    if not isinstance(schema, dict):
        return
    if SCHEMA_BRANCHES.intersection(schema):
        review.add(f"{at}: review referenced, alternative or conditional schema branches.")
    for branch in schema.get("allOf", []) if isinstance(schema.get("allOf"), list) else []:
        check_schema(branch, value, at, errors, review)
    kind = schema.get("type")
    if kind == "object" and not isinstance(value, dict):
        errors.append(f"{at}: expected an object")
    if kind == "array" and not isinstance(value, list):
        errors.append(f"{at}: expected an array")
    if isinstance(value, dict):
        required = schema.get("required", [])
        if isinstance(required, list):
            for name in required:
                if isinstance(name, str) and name not in value:
                    errors.append(f"{at}: missing {name!r}")
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for name, child in properties.items():
                if name in value:
                    check_schema(child, value[name], f"{at}.{name}", errors, review)
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            check_schema(schema["items"], item, f"{at}[{i}]", errors, review)


def check_contract(spec, result, errors, review):
    if not isinstance(spec, (list, dict)):
        review.add("Read the original output_contract and task.md to establish the required fields.")
        return
    if isinstance(spec, dict):
        for wrapper in ("json_schema", "schema"):
            if isinstance(spec.get(wrapper), dict):
                check_contract(spec[wrapper], result, errors, review)
                return
        kind = spec.get("type")
        if ("properties" in spec or "$schema" in spec or "allOf" in spec
                or SCHEMA_BRANCHES.intersection(spec)
                or isinstance(kind, str) and kind in SCHEMA_TYPES):
            check_schema(spec, result, "$", errors, review)
            if not any(isinstance(spec.get(k), (list, dict))
                       for k in ("fields", "required_fields", "optional_fields")):
                return

    required = {}
    if isinstance(spec, dict) and any(isinstance(spec.get(k), (list, dict)) for k in
                                      ("fields", "required_fields", "required", "optional_fields")):
        has_required_list = "required" in spec or "required_fields" in spec
        optional = dict(fields(spec.get("optional_fields", []), review))
        for key, desc in fields(spec.get("fields", []), review):
            explicitly_required = isinstance(desc, dict) and desc.get("required") is True
            if key not in optional and (not has_required_list or explicitly_required):
                required[key] = desc
        for label in ("required", "required_fields"):
            for key, desc in fields(spec.get(label, []), review):
                required[key] = desc
    else:
        required.update(fields(spec, review))
    for key, desc in required.items():
        if isinstance(desc, dict) and (desc.get("optional") is True or desc.get("required") is False):
            continue
        if key not in result:
            errors.append(f"$: missing {key!r}")
        elif isinstance(desc, dict):
            check_schema(desc, result[key], f"$.{key}", errors, review)


def check_artifact(name, result_dir):
    path = Path(name)
    if path.is_relative_to("/app/output"):
        path = path.relative_to("/app/output")
    path = (result_dir / path).resolve()
    if not path.is_relative_to(result_dir) or not path.is_file() or path.stat().st_size == 0:
        return f"missing, empty, or outside output directory: {name}"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--artifact", action="append", default=[], metavar="FILE",
                        help="Check a file explicitly required by this case; repeat as needed")
    args = parser.parse_args()
    try:
        case = json.loads(args.case.read_text(encoding="utf-8"))
        result = json.loads(args.result.read_text(encoding="utf-8"))
        if not isinstance(case, dict) or not isinstance(result, dict):
            raise ValueError("case.json and result.json must both contain JSON objects")
    except (OSError, ValueError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    errors = []
    review = set()
    if "case_id" not in case:
        errors.append("case.json does not supply case_id; check the original case")
    elif ("case_id" not in result or type(case["case_id"]) is not type(result["case_id"])
          or case["case_id"] != result["case_id"]):
        errors.append("result.case_id must match case.case_id, including its type")
    check_contract(case.get("output_contract"), result, errors, review)
    for name in args.artifact:
        message = check_artifact(name, args.result.parent.resolve())
        if message:
            errors.append(message)
    for message in sorted(review):
        print(f"Manual review: {message}")
    for message in dict.fromkeys(errors):
        print(f"Error: {message}", file=sys.stderr)
    if errors:
        return 1
    print("Explicit field-presence and requested file checks passed. Verify values against the PDF.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
