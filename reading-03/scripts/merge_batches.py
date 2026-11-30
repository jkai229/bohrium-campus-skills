#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""merge_batches.py — 把逐批译文合并进 bilingual.json.

用法:
  python3 merge_batches.py <workdir>

读取 workdir/translations/batch_*.json (每批为 {"<seg_id>": "<译文>", ...},
可选 "_status": {"<seg_id>": "translated|uncertain"}), 与 scaffold.json 的段表
对齐: 写入 bilingual.json (含 meta + segments, target 为含占位符的译文;
verbatim 段 target 直接复制原文)。未知 seg_id、重复提交分别报告, 不静默丢弃。
缺失的段 target 保持 null (由 verify_translation.py 报 failed)。
退出码: 0 成功; 2 无 scaffold.json 或批次文件。
"""
import glob
import json
import os
import sys


def main(argv=None):
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    workdir = os.path.abspath(argv[1])
    scaffold_path = os.path.join(workdir, "scaffold.json")
    if not os.path.exists(scaffold_path):
        print("ERROR: 缺少 scaffold.json, 先运行 build_scaffold.py", file=sys.stderr)
        return 2
    with open(scaffold_path, encoding="utf-8") as f:
        scaffold = json.load(f)
    segments = scaffold["segments"]
    by_id = {s["id"]: s for s in segments}

    batch_files = sorted(glob.glob(os.path.join(workdir, "translations", "batch_*.json")))
    if not batch_files:
        print("ERROR: translations/ 下没有 batch_*.json", file=sys.stderr)
        return 2

    unknown, duplicated, filled, statuses = [], [], 0, {}
    for bf in batch_files:
        with open(bf, encoding="utf-8") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as e:
                print("ERROR: %s 不是合法 JSON: %s" % (bf, e), file=sys.stderr)
                return 2
        if not isinstance(data, dict):
            print("ERROR: %s 顶层应为 JSON 对象" % bf, file=sys.stderr)
            return 2
        st = data.pop("_status", {}) if isinstance(data.get("_status"), dict) else {}
        for seg_id, text in data.items():
            if not isinstance(text, str):
                continue
            seg = by_id.get(seg_id)
            if seg is None:
                unknown.append(seg_id)
                continue
            if seg.get("target"):
                duplicated.append(seg_id)
                continue
            seg["target"] = text
            filled += 1
            if st.get(seg_id):
                seg["status"] = st[seg_id]
            elif "〔待核" in text:
                seg["status"] = "uncertain"
            else:
                seg["status"] = "translated"

    for seg in segments:
        if seg.get("verbatim") and not seg.get("target"):
            seg["target"] = seg["source"]
            seg["status"] = "verbatim"
        if seg["id"] in scaffold.get("skipped_ids", []) or any(
                x["id"] == seg["id"] for x in scaffold.get("skipped", [])):
            if not seg.get("target"):
                seg["status"] = "skipped"
        # 未翻译段没有可回填的占位符: 清空映射, 避免严格回填误报
        if not (seg.get("target") or "").strip() and not seg.get("verbatim"):
            seg.pop("_formula_map", None)
        # 保留 _protected_source: restore --strict 失败时可直接就地重译该段

    bilingual = {
        "meta": {
            "title": scaffold["title"],
            "material": scaffold["material"],
            "pages": scaffold["pages"],
            "lang_in": scaffold["lang_in"],
            "lang_out": scaffold["lang_out"],
            "extraction": scaffold.get("extraction", "pdftotext"),
            "scope": scaffold["scope"],
            "column_warning_pages": scaffold["column_warning_pages"],
        },
        "segments": segments,
        "skipped": scaffold["skipped"],
    }
    out = os.path.join(workdir, "bilingual.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(bilingual, f, ensure_ascii=False, indent=2)
    print("merge: %d 段已填译文 (verbatim %d) -> %s" % (
        filled, sum(1 for s in segments if s.get("status") == "verbatim"), out))
    if unknown:
        print("WARNING: 未知 seg_id (已忽略): %s" % unknown[:20], file=sys.stderr)
    if duplicated:
        print("WARNING: 重复提交的 seg_id (保留首个): %s" % duplicated[:20], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
