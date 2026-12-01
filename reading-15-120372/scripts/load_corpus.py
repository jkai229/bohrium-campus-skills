#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""load_corpus.py — 读取两篇论文语料并归一化为带 source_id/paragraph_id 的段落索引。

用法:
  python3 load_corpus.py <输入目录或文件> <outdir>
  python3 load_corpus.py /input /app/work

输入（组织方 JATS 风格 JSON，实际字段名以文件为准）:
  corpus-manifest.json      列出各论文 DOI/作者/来源哈希/许可证
  material.json             两篇正文段落的汇总索引（可能已含 source_id+paragraph_id+text）
  primary-material.json     第一篇论文（原论文）
  secondary-material.json   第二篇论文（新增论文）
  secondary-publisher.xml   可选，原 JATS XML，供线性化公式核对

动作:
  1. 探测语料文件（按文件名 + 目录扫描兜底）。
  2. 从 corpus-manifest 提取来源元数据，确定 primary/secondary 的 source_id 映射。
  3. 递归提取两篇论文的段落（识别 id/paragraph_id + text/content 等键），
     每段赋予独立 source_id 与 paragraph_id。
  4. 若 material.json 已含段落索引，则与其对账（以实际段落文本为准，ID 缺失时补齐）。
  5. 写 outdir/corpus.json（sources + paragraphs + files + warnings）与
     outdir/corpus.txt（### source_id::paragraph_id 分隔的扁平文本，供人工/grep）。

关键约束（题面「输入修订」）:
  - 段落位置是组织方 JATS 段落 ID，不是 PDF 页码；本技能不自造页码。
  - 根 DOI/title/authors 属于第一篇，不得套到第二篇。
  - 正文行内公式/上下标已被线性化；不推断被线性化符号之外的数值。

退出码: 0 成功（即使有 warning）; 2 未找到任何可读段落或文件; 1 部分成功。
仅依赖 Python 标准库。
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

ID_KEYS = ["paragraph_id", "pid", "p_id", "id", "@id", "xml:id", "para_id",
           "paragraph", "key"]
TEXT_KEYS = ["text", "content", "body", "value", "p", "paragraph", "para",
             "string", "plain"]
LIST_KEYS = ["paragraphs", "sections", "sec", "body", "content", "article",
             "items", "paras", "blocks", "front", "back", "abstract",
             "main", "results", "methods"]
SKIP_META_KEYS = {"doi", "title", "authors", "author", "license", "sha256",
                  "sha", "hash", "source_hash", "type", "source", "url",
                  "year", "venue", "journal", "file", "filename", "path",
                  "name", "description", "publisher", "version", "id", "key",
                  "label", "status", "note", "format", "language", "lang"}


def log(msg):
    print(msg, file=sys.stderr)


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


ROLE_STEMS = {
    "manifest": {"corpus-manifest", "corpus_manifest", "manifest"},
    "primary": {"primary-material", "primary_material", "primary"},
    "secondary": {"secondary-material", "secondary_material", "secondary"},
    "xml": {"secondary-publisher", "secondary_publisher", "publisher"},
    "material": {"material"},
}


def role_of(name):
    """按「去扩展名后的 basename」精确匹配文件角色，避免子串误配
    （如 primary-material.json 被误判为 material）。"""
    stem = os.path.splitext(os.path.basename(name or ""))[0].lower()
    for role, exact in ROLE_STEMS.items():
        if stem in exact:
            return role
    return None


def find_corpus_files(root):
    """探测语料文件，返回 {role: path}。root 可为目录或文件。"""
    files = {}
    if os.path.isfile(root):
        role = role_of(os.path.basename(root)) or "material"
        files[role] = root
        return files
    if not os.path.isdir(root):
        return files
    entries = sorted(e for e in os.listdir(root)
                     if os.path.isfile(os.path.join(root, e)))
    # 每角色只取第一个精确命中的文件；角色遍历顺序与 ROLE_STEMS 一致（primary/secondary 先于 material）
    for role in ROLE_STEMS:
        if role in files:
            continue
        for e in entries:
            if role_of(e) == role:
                files[role] = os.path.join(root, e)
                break
    return files


def guess_role(name):
    """兼容旧调用：返回角色名或 None（供单文件入口使用）。"""
    return role_of(name)


def load_json(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return json.load(f)


def _local_name(tag):
    """去掉 XML 命名空间前缀，如 {ns}p → p。"""
    return tag.split("}")[-1] if isinstance(tag, str) else tag


def extract_xml_paragraphs(path):
    """从 JATS/XML 提取段落：优先 <p> 元素；有 id 属性用 id，否则合成 local:pN。

    返回 (paragraphs, warning)；paragraphs 为 [{"paragraph_id","section","text"}]。
    """
    paras, counter = [], [0]
    try:
        tree = ET.parse(path)
    except Exception as e:
        return paras, "XML 解析失败: %s" % e
    root = tree.getroot()

    def text_of(elem):
        return "".join(elem.itertext()).strip()

    def walk_elem(elem, section):
        tag = _local_name(elem.tag)
        if tag in ("title", "label") and text_of(elem):
            section = text_of(elem)
        if tag == "p":
            txt = text_of(elem)
            if txt:
                if elem.get("id"):
                    pid = elem.get("id")
                else:
                    counter[0] += 1
                    pid = "local:p%d" % counter[0]
                paras.append({"paragraph_id": pid, "section": section, "text": txt})
        for child in elem:
            walk_elem(child, section)

    walk_elem(root, None)
    if not paras:
        return paras, "XML 中未找到 <p> 段落元素"
    return paras, None


def extract_text_paragraphs(path):
    """把纯文本/Markdown 按空行切段，分配 local:pN。返回 [{"paragraph_id","section","text"}]。"""
    text = open(path, encoding="utf-8", errors="replace").read()
    paras = []
    blocks = re.split(r"\n\s*\n", text)
    counter = 0
    for b in blocks:
        b = norm_ws(b)
        if b:
            counter += 1
            paras.append({"paragraph_id": "local:p%d" % counter,
                          "section": None, "text": b})
    return paras


def is_paragraph(obj):
    if not isinstance(obj, dict):
        return False
    has_id = any(k in obj and isinstance(obj[k], (str, int)) and str(obj[k]).strip()
                 for k in ID_KEYS)
    has_text = any(k in obj and isinstance(obj[k], str) and norm_ws(obj[k])
                   for k in TEXT_KEYS)
    return has_id and has_text


def para_id(obj):
    for k in ID_KEYS:
        if k in obj and str(obj[k]).strip():
            return str(obj[k]).strip()
    return None


def para_text(obj):
    for k in TEXT_KEYS:
        if k in obj and isinstance(obj[k], str) and norm_ws(obj[k]):
            return obj[k]
    return None


def para_source_id(obj, default):
    """优先取段落对象自带的 source_id，否则用调用方给的默认值。"""
    for k in ("source_id", "sourceId", "source", "paper_id", "from"):
        v = obj.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    return default


def walk(obj, source_id, out, section=None, depth=0, seen_ids=None):
    """递归提取段落；返回提取到的段落数。"""
    if depth > 12:
        return 0
    if seen_ids is None:
        seen_ids = set()
    if isinstance(obj, list):
        n = 0
        for item in obj:
            n += walk(item, source_id, out, section, depth + 1, seen_ids)
        return n
    if not isinstance(obj, dict):
        return 0

    # 当前对象本身就是段落
    if is_paragraph(obj):
        pid = para_id(obj)
        txt = para_text(obj)
        sid = para_source_id(obj, source_id)
        key = (sid, pid)
        if key not in seen_ids and txt:
            seen_ids.add(key)
            out.append({"source_id": sid, "paragraph_id": pid,
                        "section": section, "text": txt})
            return 1
        return 0

    # 跟踪当前节的标题，供 section 字段
    cur_section = section
    if isinstance(obj.get("title"), str) and obj["title"].strip():
        cur_section = obj["title"].strip()
    if isinstance(obj.get("label"), str) and obj["label"].strip():
        cur_section = obj["label"].strip()

    n = 0
    for k, v in obj.items():
        if k in SKIP_META_KEYS and not isinstance(v, (list, dict)):
            continue
        if isinstance(v, (list, dict)):
            n += walk(v, source_id, out, cur_section, depth + 1, seen_ids)
    return n


def collect_strings(obj, acc, depth=0):
    """递归收集所有字符串值（用于兼容扁平结构，仅兜底）。"""
    if depth > 8:
        return
    if isinstance(obj, list):
        for it in obj:
            collect_strings(it, acc, depth + 1)
    elif isinstance(obj, dict):
        for v in obj.values():
            collect_strings(v, acc, depth + 1)
    elif isinstance(obj, str) and norm_ws(obj):
        acc.append(obj)


def extract_sources(manifest):
    """从 corpus-manifest 提取来源元数据列表。返回 [source dict...]。"""
    sources = []
    if manifest is None:
        return sources
    items = None
    if isinstance(manifest, list):
        items = manifest
    elif isinstance(manifest, dict):
        for k in ("papers", "sources", "corpus", "documents", "items",
                  "entries", "records"):
            if isinstance(manifest.get(k), list):
                items = manifest[k]
                break
        if items is None:
            # 单篇 manifest
            items = [manifest]
    if not items:
        return sources
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        sid = (it.get("source_id") or it.get("sourceId") or it.get("id")
               or it.get("paper_id") or it.get("doi")
               or "S%d" % (i + 1))
        sources.append({
            "source_id": str(sid),
            "type": it.get("type", "paper"),
            "title": it.get("title"),
            "authors": it.get("authors") if isinstance(it.get("authors"), list)
                       else ([it["authors"]] if isinstance(it.get("authors"), str)
                             else []),
            "year": it.get("year"),
            "doi": it.get("doi"),
            "venue": it.get("venue") or it.get("journal"),
            "license": it.get("license") or it.get("licence"),
            "sha256": (it.get("sha256") or it.get("source_hash")
                       or it.get("hash")),
            "identifier": (it.get("doi") or it.get("identifier")
                           or it.get("arxiv_id") or it.get("pmid")
                           or it.get("url")),
        })
    return sources


def load_combined_index(material):
    """若 material.json 已是段落索引，返回段落列表（含 source_id/paragraph_id/text）。"""
    paras = []
    if material is None:
        return paras
    if isinstance(material, list):
        walk(material, None, paras, None)
        return paras
    # dict：找段落容器
    for k in ("paragraphs", "items", "entries", "index", "records", "paras"):
        v = material.get(k)
        if isinstance(v, (list, dict)):
            walk(v, None, paras, None)
            return paras
    walk(material, None, paras, None)
    return paras


def main():
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, outdir = sys.argv[1], sys.argv[2]
    files = find_corpus_files(src)
    # 兜底：按名字没找到 primary/secondary 时，扫描目录里其它候选材料文件。
    # 排除元数据/产物文件名；优先 .xml/.txt/.md（论文正文）而非 .json（多为索引/产物）。
    if os.path.isdir(src) and ("primary" not in files or "secondary" not in files):
        assigned = set(files.values())
        meta_stems = ("corpus", "manifest", "material", "index", "audit", "graph",
                      "query", "result", "report", "selfcheck", "characterization",
                      "submission", "config", "challenge", "task", "run", "trace")
        def _is_meta(name):
            stem = os.path.splitext(os.path.basename(name))[0].lower()
            return any(m in stem for m in meta_stems)
        ext_rank = {".xml": 0, ".txt": 0, ".md": 0, ".text": 0, ".json": 1}
        candidates = []
        for e in sorted(os.listdir(src)):
            p = os.path.join(src, e)
            if not os.path.isfile(p) or p in assigned:
                continue
            if role_of(e) or _is_meta(e):
                continue
            ext = os.path.splitext(e)[1].lower()
            if ext in ext_rank:
                candidates.append((ext_rank[ext], p))
        candidates.sort(key=lambda x: (x[0], x[1]))
        for role in ("primary", "secondary"):
            if role not in files and candidates:
                files[role] = candidates.pop(0)[1]
    if not files:
        log("错误: 未找到语料文件（corpus-manifest/material/primary/secondary 或其它 json/xml/txt/md）: %s" % src)
        return 2

    warnings = []
    manifest = None
    material = None
    for role in ("manifest", "material"):
        p = files.get(role)
        if p:
            try:
                if role == "manifest":
                    manifest = load_json(p)
                else:
                    material = load_json(p)
            except (OSError, ValueError) as e:
                warnings.append("%s 解析失败: %s" % (role, e))
    sources = extract_sources(manifest)
    n_sources = len(sources)
    # source_id 映射：manifest 顺序 primary=第1篇, secondary=第2篇；否则用文件名兜底
    primary_sid = sources[0]["source_id"] if n_sources >= 1 else "primary"
    secondary_sid = sources[1]["source_id"] if n_sources >= 2 else "secondary"
    if n_sources == 1:
        # 只有一篇 manifest 时，secondary 用其自身可能的标识，兜底 secondary
        secondary_sid = "secondary"

    paragraphs = []
    seen = set()

    def load_material(path, default_sid, role_label):
        """按扩展名/内容把材料文件解析为段落列表（JSON→XML→纯文本）。"""
        out, warns = [], []
        ext = os.path.splitext(path)[1].lower()
        if ext == ".xml":
            ps, w = extract_xml_paragraphs(path)
            if w:
                warns.append(w)
            for p in ps:
                p["source_id"] = default_sid
            return ps, warns
        if ext in (".txt", ".md", ".text"):
            ps = extract_text_paragraphs(path)
            for p in ps:
                p["source_id"] = default_sid
            return ps, warns
        try:
            data = load_json(path)
        except (OSError, ValueError) as e:
            warns.append("%s JSON 解析失败，按纯文本切段: %s" % (role_label, e))
            ps = extract_text_paragraphs(path)
            for p in ps:
                p["source_id"] = default_sid
            return ps, warns
        walk(data, default_sid, out)
        if not out:
            warns.append("%s 未提取到带 id+text 的段落，需人工核对结构" % role_label)
        return out, warns

    for role, sid in (("primary", primary_sid), ("secondary", secondary_sid)):
        p = files.get(role)
        if not p:
            continue
        ps, ws = load_material(p, sid, role + "-material")
        warnings.extend(ws)
        paragraphs.extend(ps)

    # 与 material.json 汇总索引对账：索引中缺失的段落补齐（文本以索引为准需谨慎，仅补缺）
    idx_paras = load_combined_index(material)
    idx_by_key = {}
    for p in idx_paras:
        sid = p.get("source_id")
        pid = p.get("paragraph_id")
        if sid and pid:
            idx_by_key[(sid, pid)] = p
    for p in paragraphs:
        k = (p["source_id"], p["paragraph_id"])
        if k in idx_by_key:
            # 索引中已有，且索引文本非空时信任索引文本（避免两份文件不一致）
            itxt = idx_by_key[k].get("text")
            if itxt and norm_ws(itxt):
                p["text"] = itxt
            if idx_by_key[k].get("section"):
                p["section"] = idx_by_key[k].get("section")
    for k, p in idx_by_key.items():
        if not any((q["source_id"], q["paragraph_id"]) == k for q in paragraphs):
            paragraphs.append(dict(p))

    # 去重（source_id + paragraph_id 唯一）
    uniq, seen_keys = [], set()
    for p in paragraphs:
        k = (p["source_id"], p["paragraph_id"])
        if k in seen_keys:
            continue
        seen_keys.add(k)
        uniq.append(p)
    paragraphs = uniq

    if not paragraphs:
        log("错误: 未从语料中提取到任何段落（source_id+paragraph_id+text）")
        return 2

    # 若 sources 缺失，从段落反推来源占位（诚实标注）
    sids = sorted({p["source_id"] for p in paragraphs})
    known_sids = {s["source_id"] for s in sources}
    for sid in sids:
        if sid not in known_sids:
            sources.append({"source_id": sid, "type": "paper", "title": None,
                            "authors": [], "year": None, "doi": None,
                            "venue": None, "license": None, "sha256": None,
                            "identifier": None})
            warnings.append("来源 %s 无 corpus-manifest 元数据，已用占位补充" % sid)

    os.makedirs(outdir, exist_ok=True)
    corpus = {
        "sources": sources,
        "paragraphs": paragraphs,
        "files": {k: (os.path.basename(v) if v else None)
                  for k, v in files.items()},
        "warnings": warnings,
        "note": "paragraph_id 为组织方 JATS 段落 ID，不是 PDF 页码",
    }
    with open(os.path.join(outdir, "corpus.json"), "w", encoding="utf-8") as f:
        json.dump(corpus, f, ensure_ascii=False, indent=2)

    # 扁平文本，便于人工/grep 与 evidence_locate
    lines = []
    for p in paragraphs:
        lines.append("### %s::%s%s" % (
            p["source_id"], p["paragraph_id"],
            (" [%s]" % p["section"]) if p.get("section") else ""))
        lines.append(p["text"])
        lines.append("")
    with open(os.path.join(outdir, "corpus.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    log("来源 %d 篇; 段落 %d 条; 文件 %s" %
        (len(sources), len(paragraphs), ", ".join(files.values())))
    for w in warnings:
        log("警告: %s" % w)
    log("已写: %s/corpus.json, %s/corpus.txt" % (outdir, outdir))
    return 0 if not warnings else 1


if __name__ == "__main__":
    sys.exit(main())
