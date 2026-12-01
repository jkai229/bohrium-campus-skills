#!/usr/bin/env python3
"""scaffold_contract.py — 从 case.json 提取 output_contract 并生成契约骨架。

用法:
  python3 scaffold_contract.py <case.json> <outdir>

步骤:
  1. 读 case.json, 提取 case_id 与 output_contract 字段清单(字段名 + 可选类型)。
  2. 写 <outdir>/contract.json: 契约字段清单 + 原始契约对象(供 make_result.py 组装)。
  3. 写 <outdir>/result_skeleton.json: 按字段名生成的空骨架(供 Agent 逐字段回填)。

契约键兼容: output_contract / outputContract / output_contract_fields / output_fields /
contract / result_schema / output_schema / expected_output / output。
"""
import json
import sys
import os

CONTRACT_KEYS = (
    "output_contract", "outputContract", "output_contract_fields",
    "output_fields", "contract", "result_schema", "output_schema",
    "expected_output",
)


def log(msg):
    print(msg, file=sys.stderr)


def extract_fields(contract, prefix=""):
    """递归提取字段名与类型。返回 [(path, type, required)]。"""
    out = []
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            for name, spec in contract["properties"].items():
                typ = spec.get("type", "string") if isinstance(spec, dict) else "string"
                req = name in (contract.get("required") or []) if isinstance(contract.get("required"), list) else False
                out.append((prefix + name, typ, req))
                if isinstance(spec, dict) and spec.get("type") == "object" and isinstance(spec.get("properties"), dict):
                    out += extract_fields({"properties": spec["properties"], "required": spec.get("required")}, prefix + name + ".")
        elif isinstance(contract.get("fields"), list):
            for item in contract["fields"]:
                if isinstance(item, dict):
                    name = item.get("name") or item.get("field") or item.get("key")
                    typ = item.get("type", "string")
                    req = item.get("required", False)
                    out.append((prefix + str(name), typ, req))
                elif isinstance(item, str):
                    out.append((prefix + item, "string", False))
        elif isinstance(contract.get("required"), list):
            for name in contract["required"]:
                out.append((prefix + name, "string", True))
        else:
            for name, spec in contract.items():
                if name in ("properties", "fields", "required", "type", "title", "description", "$schema"):
                    continue
                typ = spec.get("type", "string") if isinstance(spec, dict) else "string"
                out.append((prefix + name, typ, False))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                typ = item.get("type", "string")
                req = item.get("required", False)
                out.append((prefix + str(name), typ, req))
            elif isinstance(item, str):
                out.append((prefix + item, "string", False))
    return out


def skeleton_for(fields):
    sk = {}
    for path, typ, req in fields:
        top = path.split(".")[0]
        if top in sk:
            continue
        if typ == "array" or typ == "list":
            sk[top] = []
        elif typ in ("object", "dict"):
            sk[top] = {}
        elif typ in ("integer", "int", "number", "float"):
            sk[top] = 0
        elif typ in ("boolean", "bool"):
            sk[top] = False
        else:
            sk[top] = ""
    return sk


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    src, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    if not os.path.exists(src):
        log("错误: case.json 不存在: %s" % src)
        sys.exit(1)
    with open(src, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        log("错误: case.json 顶层不是对象")
        sys.exit(1)

    case_id = data.get("case_id") or data.get("caseId") or data.get("id") or "unknown"
    contract = None
    for k in CONTRACT_KEYS:
        if k in data:
            contract = data[k]
            break
    if contract is None and "output" in data and isinstance(data["output"], dict):
        contract = data["output"]

    fields = extract_fields(contract) if contract is not None else []
    contract_out = {
        "case_id": case_id,
        "contract_found": contract is not None,
        "contract_key": None,
        "fields": [{"path": p, "type": t, "required": r} for p, t, r in fields],
        "raw_contract": contract,
    }
    for k in CONTRACT_KEYS:
        if k in data:
            contract_out["contract_key"] = k
            break
    with open(os.path.join(outdir, "contract.json"), "w", encoding="utf-8") as f:
        json.dump(contract_out, f, ensure_ascii=False, indent=2)
    with open(os.path.join(outdir, "result_skeleton.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": case_id, "status": "partial", **skeleton_for(fields)},
                  f, ensure_ascii=False, indent=2)
    log("契约字段 %d 个%s -> %s/contract.json"
        % (len(fields), "" if contract_out["contract_found"] else " (未找到, 按 task.md 自定)",
           outdir))
    if not contract_out["contract_found"]:
        log("警告: 未找到 output_contract, 请按 task.md 输出要求自定字段并写进 result.json 的 uncertainty")


if __name__ == "__main__":
    main()
