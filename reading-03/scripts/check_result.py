#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_result.py — result.json 最终自检 (契约字段 + 状态 + 产物).

用法:
  python3 check_result.py <case.json> <result.json> [--output-dir /app/output]

检查:
  - case_id 存在且与 case.json 一致;
  - status 在 {success, partial, failed, stuck};
  - output_contract 含 case.json 中的每个契约字段 (无遗漏);
  - verification.failed_count 非 0 时 status 不得为 success;
  - artifacts 中 produced=true 的文件在输出目录真实存在;
  - 信封字段 (sources/artifacts/uncertainty/changes) 存在。

退出码: 0 通过; 1 有错误; 2 参数/文件缺失。
仅依赖 Python 标准库。
"""
import argparse
import json
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(description="result.json 最终自检")
    ap.add_argument("case")
    ap.add_argument("result")
    ap.add_argument("--output-dir", default=None)
    args = ap.parse_args(argv)

    if not os.path.exists(args.case) or not os.path.exists(args.result):
        print("fatal: case.json 或 result.json 不存在", file=sys.stderr)
        return 2
    with open(args.case, encoding="utf-8") as f:
        case = json.load(f)
    with open(args.result, encoding="utf-8") as f:
        result = json.load(f)

    out_dir = args.output_dir or os.path.dirname(os.path.abspath(args.result))
    errors, warnings = [], []

    case_id = case.get("case_id") or case.get("id")
    if not result.get("case_id") or result.get("case_id") == "unknown":
        errors.append("case_id 缺失或为 unknown")
    elif case_id and result.get("case_id") != case_id:
        errors.append("result.case_id=%r 与 case=%r 不一致"
                      % (result.get("case_id"), case_id))

    status = result.get("status")
    if status not in ("success", "partial", "failed", "stuck"):
        errors.append("status=%r 非法" % status)

    contract = case.get("output_contract")
    if isinstance(contract, dict):
        out_contract = result.get("output_contract")
        if not isinstance(out_contract, dict):
            errors.append("output_contract 缺失或非对象")
        else:
            for field in contract:
                if field not in out_contract:
                    errors.append("契约字段 %s 缺失" % field)
                elif out_contract[field] is None:
                    warnings.append("契约字段 %s 为 null" % field)

    ver = result.get("verification") or {}
    failed_n = ver.get("failed_count") or len(ver.get("failed", []) or [])
    if failed_n:
        if status == "success":
            errors.append("verification.failed_count=%d 但 status=success" % failed_n)
        else:
            warnings.append("verification.failed_count=%d, status=%s"
                            % (failed_n, status))

    for key in ("sources", "artifacts", "uncertainty", "changes", "output_contract"):
        if key not in result:
            errors.append("信封字段 %s 缺失" % key)

    for art in result.get("artifacts", []):
        path = art.get("path")
        produced = art.get("produced")
        if not isinstance(produced, bool):
            warnings.append("artifact %s 缺 produced 布尔值" % path)
        elif produced and path:
            if not os.path.exists(os.path.join(out_dir, path)):
                errors.append("artifact 声称 produced 但文件不存在: %s" % path)

    print("check_result: errors=%d warnings=%d" % (len(errors), len(warnings)))
    for e in errors:
        print("  ERROR   %s" % e)
    for w in warnings[:20]:
        print("  WARN    %s" % w)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
