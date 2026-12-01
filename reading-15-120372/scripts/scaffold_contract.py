#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scaffold_contract.py — 从 case.json 提取 output_contract 并生成 result.json 骨架。

用法:
  python3 scaffold_contract.py <case.json> <outdir>

动作:
  1. 读 case.json, 提取 case_id 与 output_contract 字段清单（字段名 + 可选类型）。
  2. 写 outdir/contract.json: 契约字段清单 + 原始契约对象（供模型逐字段回填）。
  3. 写 outdir/result_skeleton.json: 标准信封（图谱版）+ 每个契约字段以 null 占位。

契约位置探测（依次尝试以下键）:
  output_contract / outputContract / output_contract_fields / output_fields /
  contract / result_schema / output_schema / expected_output
契约形态:
  - dict: 若有 "properties"（JSON Schema 风格）取 properties 键; 若有 "fields" 取 fields;
    否则把 dict 的键当字段名, 值为类型/说明。
  - list: 元素为字符串（字段名）或 {"name"|"field"|"key": ...} 对象。

退出码: 0 成功; 2 文件缺失或 JSON 非法; 1 未找到契约（仍写出空骨架, 提示人工核对）。
仅依赖 Python 标准库。
"""
import json
import os
import sys

CONTRACT_KEYS = [
    "output_contract", "outputContract", "output_contract_fields",
    "output_fields", "contract", "result_schema", "output_schema",
    "expected_output",
]
CASE_ID_KEYS = ["case_id", "caseId", "id"]


def log(msg):
    print(msg, file=sys.stderr)


def field_type(v):
    if isinstance(v, str):
        return v if v in ("string", "number", "integer", "boolean",
                          "array", "object", "null") else None
    if isinstance(v, dict):
        return v.get("type")
    if isinstance(v, list):
        return "array"
    return None


def extract_fields(contract):
    fields = []
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            for name, spec in contract["properties"].items():
                t = spec.get("type") if isinstance(spec, dict) else None
                fields.append({"name": name, "type": t})
        elif isinstance(contract.get("fields"), list):
            for item in contract["fields"]:
                if isinstance(item, str):
                    fields.append({"name": item, "type": None})
                elif isinstance(item, dict):
                    name = item.get("name") or item.get("field") or item.get("key")
                    if name:
                        fields.append({"name": name, "type": item.get("type")})
        else:
            for name, spec in contract.items():
                if name in ("type", "required", "$schema", "title",
                            "description", "additionalProperties"):
                    continue
                fields.append({"name": name, "type": field_type(spec)})
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields.append({"name": item, "type": None})
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    fields.append({"name": name, "type": item.get("type")})
    seen, out = set(), []
    for f in fields:
        if f["name"] not in seen:
            seen.add(f["name"])
            out.append(f)
    return out


def main():
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, outdir = sys.argv[1], sys.argv[2]
    if not os.path.isfile(src):
        log("错误: case.json 不存在: %s" % src)
        return 2
    try:
        data = json.load(open(src, encoding="utf-8"))
    except (OSError, ValueError) as e:
        log("错误: case.json 无法解析: %s" % e)
        return 2
    if not isinstance(data, dict):
        log("错误: case.json 顶层不是对象")
        return 2

    case_id = next((data[k] for k in CASE_ID_KEYS if k in data), None)
    contract = None
    for k in CONTRACT_KEYS:
        if k in data and data[k] is not None:
            contract = data[k]
            break
    if contract is None and "output" in data and isinstance(data["output"], dict):
        contract = data["output"]

    fields = extract_fields(contract) if contract is not None else []
    os.makedirs(outdir, exist_ok=True)

    contract_out = {
        "case_id": case_id,
        "contract_found": contract is not None,
        "source_key": next((k for k in CONTRACT_KEYS if k in data), None),
        "fields": fields,
        "raw_contract": contract,
    }
    with open(os.path.join(outdir, "contract.json"), "w", encoding="utf-8") as f:
        json.dump(contract_out, f, ensure_ascii=False, indent=2)

    skeleton = {
        "case_id": case_id,
        "status": "success",
        "status_detail": "",
        "graph": {"nodes": [], "edges": [], "alignments": [],
                  "conflicts": [], "queries": []},
        "sources": [],
        "artifacts": [],
        "unreported": [],
        "uncertainty": [],
        "changes": [],
    }
    for f in fields:
        skeleton[f["name"]] = None
    with open(os.path.join(outdir, "result_skeleton.json"), "w",
              encoding="utf-8") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=2)

    log("契约字段 %d 个: %s" % (len(fields),
        ", ".join(f["name"] for f in fields) or "（无）"))
    log("骨架已写: %s" % os.path.join(outdir, "result_skeleton.json"))
    if not fields:
        log("警告: 未找到 output_contract, 请人工核对 case.json/task.md 的字段要求")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
