#!/usr/bin/env python3
"""make_result.py — 把 structure.json 映射进 output_contract 字段, 组装 result.json。

用法:
  python3 make_result.py <structure.json> <contract.json> <result.json> [--status partial|success]

只依赖标准库。规则:
  * 顶层必含 case_id、status、output_contract(契约字段名逐字照抄)。
  * 结构数据按字段名映射到契约字段(支持常见别名, 见 ALIASES); 映射不到的契约字段
    保留占位符并记入 uncertainties, 由 Agent 逐字段回填后重跑。
  * 结构完整快照始终附在 document 键下(除非 document 已是契约字段)。
"""
import json
import re
import sys
import os

# 契约字段名(小写归一) -> 结构键
ALIASES = {
    "document": "document", "content": "document", "parsed": "document",
    "parsed_document": "document", "result": "document", "text": "document",
    "title": "title", "paper_title": "title", "article_title": "title",
    "authors": "authors", "author": "authors", "author_list": "authors",
    "affiliations": "affiliations", "affiliation": "affiliations",
    "abstract": "abstract", "summary": "abstract",
    "sections": "sections", "section": "sections", "chapters": "sections",
    "toc": "sections", "outline": "sections", "headings": "sections",
    "section_titles": "sections", "chapter_titles": "sections",
    "body": "body", "paragraphs": "body", "body_text": "body",
    "first_sentences": "body", "paragraph_first_sentences": "body",
    "tables": "tables", "table": "tables", "table_list": "tables",
    "table_rows": "tables", "table_columns": "tables",
    "equations": "equations", "equation": "equations", "formulas": "equations",
    "equation_numbers": "equations", "formula_numbers": "equations",
    "figures": "figures", "figure": "figures", "figure_list": "figures",
    "captions": "figures",
    "references": "references", "bibliography": "references", "refs": "references",
    "footnotes": "footnotes", "footnote": "footnotes",
    "uncertainties": "uncertainties", "uncertainty": "uncertainties", "notes": "uncertainties",
}


def _norm(s):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(s).lower())


def _fuzzy_map(field_name):
    n = _norm(field_name)
    for alias, key in ALIASES.items():
        if n == alias or n.endswith(alias) or alias.endswith(n):
            return key
    # 前缀/包含匹配
    for alias, key in ALIASES.items():
        if n in alias or alias in n:
            return key
    return None


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(2)
    structure_path, contract_path, result_path = sys.argv[1], sys.argv[2], sys.argv[3]
    status = "partial"
    if "--status" in sys.argv:
        status = sys.argv[sys.argv.index("--status") + 1]
    for p in (structure_path, contract_path):
        if not os.path.exists(p):
            print("错误: 输入不存在: %s" % p)
            sys.exit(1)
    with open(structure_path, "r", encoding="utf-8") as f:
        structure = json.load(f)
    with open(contract_path, "r", encoding="utf-8") as f:
        contract = json.load(f)

    case_id = contract.get("case_id", "unknown")
    fields = contract.get("fields", [])
    raw = contract.get("raw_contract")

    document = {
        "title": structure.get("title"),
        "authors": structure.get("authors", []),
        "affiliations": structure.get("affiliations", []),
        "abstract": structure.get("abstract", []),
        "sections": structure.get("sections", []),
        "body": structure.get("body", []),
        "tables": structure.get("tables", []),
        "equations": structure.get("equations", []),
        "figures": structure.get("figures", []),
        "references": structure.get("references", []),
        "footnotes": structure.get("footnotes", []),
        "uncertainties": structure.get("uncertainties", []),
    }

    result = {"case_id": case_id, "status": status}
    unmapped = []
    for fld in fields:
        path = fld.get("path", "")
        top = path.split(".")[0]
        if top in ("case_id", "status"):
            continue  # 已直接设置，不覆盖
        key = _fuzzy_map(top)
        if key == "document":
            result[top] = document  # 整个结构快照
        elif key and key in document:
            result[top] = document[key]
        else:
            typ = fld.get("type", "string")
            result[top] = [] if typ in ("array", "list") else ({} if typ in ("object", "dict") else "")
            unmapped.append(path)

    # 完整快照: 若 document 未作为契约字段出现, 附一份
    if "document" not in result and not any(_norm(f.get("path", "").split(".")[0]) == "document" for f in fields):
        result["document"] = document

    # 保留原始契约引用(便于复核)
    if raw is not None and "output_contract" not in result:
        result["output_contract"] = {"case_id": case_id}

    unc = structure.get("uncertainties", [])
    if unmapped:
        unc = list(unc) + [{"kind": "contract_field_unmapped", "fields": unmapped,
                            "note": "以下契约字段未在结构中找到对应值, 已留占位符, 请 Agent 逐字段回填"}]
    result["uncertainties"] = unc

    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("result.json 组装完成 -> %s (契约字段 %d 个, 未映射 %d 个)"
          % (result_path, len(fields), len(unmapped)))
    if unmapped:
        print("未映射字段: %s" % ", ".join(unmapped))


if __name__ == "__main__":
    main()
