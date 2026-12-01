#!/usr/bin/env python3
"""validate_result.py — 校验 result.json 是否覆盖 output_contract 全字段与证据锚点。

用法:
  python3 validate_result.py <case.json> <result.json>

只依赖标准库。校验项:
  1. case_id 一致; 2. status 非空; 3. 每个契约字段名在 result.json 顶层存在;
  4. sections/tables/equations/figures 每条带 source.page(可核验锚点);
  5. 有 uncertainties(诚实标注)。发现问题时打印明细并以非零码退出。
"""
import json
import sys
import os

CONTRACT_KEYS = (
    "output_contract", "outputContract", "output_contract_fields",
    "output_fields", "contract", "result_schema", "output_schema",
    "expected_output",
)


def collect_fields(contract, prefix=""):
    out = []
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            for name, spec in contract["properties"].items():
                out.append(prefix + name)
        elif isinstance(contract.get("fields"), list):
            for item in contract["fields"]:
                if isinstance(item, dict):
                    out.append(prefix + str(item.get("name") or item.get("field") or item.get("key")))
                elif isinstance(item, str):
                    out.append(prefix + item)
        elif isinstance(contract.get("required"), list):
            out += [prefix + n for n in contract["required"]]
        else:
            for name in contract:
                if name in ("properties", "fields", "required", "type", "title", "description", "$schema"):
                    continue
                out.append(prefix + name)
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, dict):
                out.append(prefix + str(item.get("name") or item.get("field") or item.get("key")))
            elif isinstance(item, str):
                out.append(prefix + item)
    return out


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    case_path, result_path = sys.argv[1], sys.argv[2]
    if not os.path.exists(case_path):
        print("错误: case.json 不存在")
        sys.exit(1)
    if not os.path.exists(result_path):
        print("错误: result.json 不存在")
        sys.exit(1)
    with open(case_path, "r", encoding="utf-8") as f:
        case = json.load(f)
    with open(result_path, "r", encoding="utf-8") as f:
        result = json.load(f)

    problems = []
    # 1. case_id
    cid = case.get("case_id") or case.get("caseId") or case.get("id")
    rid = result.get("case_id")
    if cid and rid and str(cid) != str(rid):
        problems.append("case_id 不一致: case=%s result=%s" % (cid, rid))
    # 2. status
    if not result.get("status"):
        problems.append("缺少 status")
    # 3. 契约字段
    contract = None
    for k in CONTRACT_KEYS:
        if k in case:
            contract = case[k]
            break
    if contract is None and "output" in case and isinstance(case["output"], dict):
        contract = case["output"]
    fields = collect_fields(contract) if contract is not None else []
    for fld in fields:
        top = fld.split(".")[0]
        if top not in result:
            problems.append("契约字段缺失: %s" % top)
    # 4. 锚点
    for grp in ("sections", "tables", "equations", "figures"):
        for obj in result.get(grp, []) or []:
            src = obj.get("source") if isinstance(obj, dict) else None
            if not src or src.get("page") in (None, ""):
                problems.append("%s 元素缺 source.page: %s" % (grp, obj.get("id") if isinstance(obj, dict) else "?"))
    # 5. uncertainties
    if "uncertainties" not in result:
        problems.append("缺少 uncertainties(诚实标注)")

    if problems:
        print("校验失败, %d 个问题:" % len(problems))
        for p in problems:
            print("  - %s" % p)
        sys.exit(1)
    print("校验通过: case_id=%s, 契约字段 %d 个齐备, 锚点完整" % (rid, len(fields)))
    sys.exit(0)


if __name__ == "__main__":
    main()
