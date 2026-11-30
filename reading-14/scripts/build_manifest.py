#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_manifest.py — 从论文 PDF/文本构建阅读清单与证据包.

用法:
  python3 build_manifest.py <paper.pdf | paper.txt> <workdir>

输出 (写入 workdir):
  pages.txt          规范化页级文本, 页之间以单个换页符 (\\f) 分隔
  manifest.json      页数、每页字符数、章节/图表/公式索引、版式警告、证据预算
  evidence.md        供模型分块阅读的证据包, 超过阈值自动切分为
                     evidence.part01.md, evidence.part02.md, ...

双栏处理: 对含宽空白沟的页, 按沟位把行拆成左右两列, 左列块在前、右列块在后,
块号带 [L]/[R] 标注; 标题检测对列内行进行, 避免两栏内容挤在同一行导致漏检。

退出码: 0 成功; 2 输入文件缺失或提取失败 (加密/损坏 PDF 给出明确原因)。
仅依赖 Python 标准库; PDF 请先用平台 pdf-text-tool (或 bohr pdf parse) 提取文字
存为 .txt (页间用 \\f 分隔) 后作为输入, 本脚本不再调用 pdftotext。
"""
import json
import os
import re
import sys

PAGE_SEP = "\f"
EVIDENCE_BUDGET = int(os.environ.get("SPN_EVIDENCE_BUDGET", "60000"))
CHUNK_CHARS = int(os.environ.get("SPN_CHUNK_CHARS", "14000"))
MAX_KEY_LINES = 400

MARKER_RE = re.compile(r"^\s*={3,}\s*PAGE[:：]?\s*(\d+)\s*={3,}\s*$", re.I)

KW_EN = (
    "Abstract|Introduction|Background|Related Work|Method|Methods|Methodology|"
    "Materials and Methods|Experimental|Experiment|Setup|Data|Datasets|Results|"
    "Results and Discussion|Discussion|Conclusion|Conclusions|Limitations?|"
    "Future Work|Outlook|Acknowledg(e)?ments|References|Bibliography|Appendix|"
    "Supplementary|Abbreviations?|Nomenclature"
)
KW_RE = re.compile(r"^\s*(?:" + KW_EN + r")\s*\.?\s*:?\s*$", re.I)
CN_RE = re.compile(r"^\s*(\d{1,2}(?:[、.．]\d{1,2}){0,3})?[、.．]?\s*"
                   r"(摘要|引言|绪论|研究背景|相关工作|方法|材料与方法|实验|"
                   r"实验方法|数据集?|结果|结果与讨论|讨论|结论|局限|不足|"
                   r"展望|致谢|参考文献|附录|符号|缩略语)\s*$")
NUM_RE = re.compile(
    r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(?=.*[A-Za-z\u4e00-\u9fff])"
    r"(\S[^\n]{2,80})$")
WIDE_GAP_RE = re.compile(r"\S {3,}\S")
STOPWORDS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of",
             "on", "or", "per", "the", "to", "via", "vs", "with"}


def title_case_ok(s):
    """无编号英文标题: 每个词首字母大写, 或为常见小写虚词。

    拒绝宽空白 (表格行列)、含数字的词、过短的行 (公式/表格碎片)。
    """
    if WIDE_GAP_RE.search(s):
        return False
    if len(s) < 10:
        return False
    words = [w for w in re.split(r"[ \-–—:/&,+']+", s) if w]
    if len(words) < 2:
        return False
    if any(re.search(r"\d", w) for w in words):
        return False
    caps = 0
    for w in words:
        if w[:1].isupper():
            caps += 1
        elif w.islower() and w.lower() in STOPWORDS:
            continue
        else:
            return False
    if len(words) == 2 and len(s) < 14:
        return False
    return caps >= 1 and caps >= (len(words) + 1) // 2
WIDE_GAP_RE = re.compile(r"\S {3,}\S")

TABLE_FIG_RE = re.compile(
    r"^\s*(?:Table|Figure|Fig\.|Scheme|Algorithm)\s*\d+", re.I)
TABLE_FIG_CN_RE = re.compile(r"^\s*(?:表|图|算法|方案)\s*\d+")
EQ_RE = re.compile(r"^\s*\(?\d{1,3}\)?\s*$")

KEY_LINE_RE = re.compile(
    r"(\d[\d,\.\-–±×eE+]*\s*(?:%|nm|mm|µm|μm|cm|m\b|kg|g\b|s\b|ms|min|h\b|"
    r"K\b|°C|eV|meV|GPa|MPa|bar|V\b|A\b|W\b|Hz|mol|M\b|kcal|kJ))|"
    r"(?:±\s*\d)|(?:p\s*[<>=]\s*0?\.\d)|(?:\b\d+\s*%)\b")


def log(msg):
    print(msg, file=sys.stderr)


def extract_text(src, workdir):
    src = os.fspath(src)
    if src.lower().endswith((".txt", ".md")):
        with open(src, encoding="utf-8", errors="replace") as f:
            return f.read()
    # PDF 输入: 本脚本不再调用 pdftotext。请先用平台 pdf-text-tool 提取文字保存为
    # .txt (页间用 \f 或 "=== PAGE:n ===" 分隔), 再以该 .txt 作为输入重跑。
    raise RuntimeError(
        "输入为 PDF。请先用平台 pdf-text-tool 提取文字保存为 .txt "
        "(页间用 \\f 分隔) 后重跑 build_manifest.py")


def split_pages(text):
    if PAGE_SEP in text:
        pages = [p for p in text.split(PAGE_SEP)]
        if len(pages) > 1:
            return pages, "formfeed"
    parts, cur = [], []
    for line in text.splitlines():
        if MARKER_RE.match(line):
            if cur:
                parts.append("\n".join(cur))
                cur = []
            continue
        cur.append(line)
    if cur:
        parts.append("\n".join(cur))
    if len(parts) > 1:
        return parts, "page-marker"
    return [text], "single"


def heading_match(line, at_para_start=True):
    s = line.strip()
    if not s or len(s) > 90:
        return None
    if KW_RE.match(s) or CN_RE.match(s):
        return s
    m = NUM_RE.match(s)
    if m and not s.endswith((".", ":", ";", ",", "。", "，")) and \
            len(m.group(2)) <= 80 and \
            len(re.findall(r"\d+[.,]?\d*", m.group(2))) <= 1:
        return s
    # title-case 只在段首 (流首或空行后) 认定, 避免误抓句中行
    if at_para_start and title_case_ok(s) and \
            not s.endswith((".", ":", ";", "。", "，")):
        return s
    return None


def heading_xs(lines):
    """统计行首/行尾标题的 x 位置: 返回 (left_has_heading, right_has_heading)。

    按行内最长空白拆出前缀与右侧片段; 前缀标题记为左列证据,
    右侧片段只认编号/关键词标题 (title-case 噪声大, 不采信),
    用于判定该页是否为双栏 (两列各有标题)。
    """
    lhs = rhs = 0
    for ln in lines:
        if not ln.strip():
            continue
        runs = [(m.start(), m.end()) for m in re.finditer(r" {2,}", ln)]
        if not runs:
            if heading_match(ln):
                lhs += 1
            continue
        start, end = max(runs, key=lambda r: r[1] - r[0])
        if end - start < 6:
            if heading_match(ln):
                lhs += 1
            continue
        prefix, suffix = ln[:start], ln[end:]
        if heading_match(prefix):
            lhs += 1
        if heading_match(suffix):
            h = heading_match(suffix)
            if KW_RE.match(h) or CN_RE.match(h) or NUM_RE.match(h):
                rhs += 1
    return lhs, rhs


def split_columns(lines):
    """双栏识别: 行内宽空白拆分 + 双列标题证据, 返回 [(label, lines, rows)]。

    单栏论文的表格行也会出现宽空白, 但只有真正的双栏页会在左右
    两列都出现章节标题。以 heading_xs 的双列标题证据为主判定,
    避免把含表格/公式的单栏页误判为双栏。
    """
    nonempty = [ln for ln in lines if ln.strip()]
    if len(nonempty) < 10:
        return [(None, lines, list(range(len(lines))))]
    lefts, rights, rows = [], [], []
    split_ends = []
    split_count = 0
    for ridx, ln in enumerate(lines):
        if not ln.strip():
            lefts.append("")
            rights.append("")
            rows.append(ridx)
            continue
        runs = [(m.start(), m.end()) for m in re.finditer(r" {2,}", ln)]
        if not runs:
            lefts.append(ln.rstrip())
            rights.append("")
            rows.append(ridx)
            continue
        start, end = max(runs, key=lambda r: r[1] - r[0])
        span = end - start
        if start == 0:
            if span >= 20:
                lefts.append("")
                rights.append(ln[end:].lstrip())
                split_count += 1
                split_ends.append(end)
            else:
                lefts.append(ln.rstrip())
                rights.append("")
        elif span >= 6:
            lefts.append(ln[:start].rstrip())
            rights.append(ln[end:].lstrip())
            split_count += 1
            split_ends.append(end)
        else:
            lefts.append(ln.rstrip())
            rights.append("")
        rows.append(ridx)
    two_col = False
    if split_ends and len(split_ends) >= 0.25 * len(nonempty):
        lhs, rhs = heading_xs(nonempty)
        two_col = lhs >= 1 and rhs >= 1
    if not two_col:
        return [(None, lines, list(range(len(lines))))]
    return [("L", lefts, rows), ("R", rights, rows)]


def blockify(lines, page_no, col_label, rows=None):
    """行流 → 块列表. 块: {kind, lines, id, col, row}。

    row 为该块首行在原页中的行号, 用于恢复物理阅读顺序。
    """
    if rows is None:
        rows = list(range(len(lines)))
    blocks, buf, buf_row = [], [], None

    def flush():
        nonlocal buf, buf_row
        if buf:
            blocks.append({"kind": "para", "lines": buf, "col": col_label,
                           "row": buf_row})
            buf, buf_row = [], None

    first_i = last_i = None
    for i, ln in enumerate(lines):
        if ln.strip():
            first_i = i
            break
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip():
            last_i = i
            break
    for idx, line in enumerate(lines):
        s = line.strip()
        if not s:
            flush()
            continue
        h = heading_match(line, at_para_start=(len(buf) == 0))
        if h:
            flush()
            blocks.append({"kind": "heading", "line": h, "lines": [line],
                           "col": col_label, "row": rows[idx]})
            continue
        if TABLE_FIG_RE.match(s) or TABLE_FIG_CN_RE.match(s):
            flush()
            blocks.append({"kind": "caption", "line": s[:120], "lines": [line],
                           "col": col_label, "row": rows[idx]})
            continue
        if EQ_RE.match(s) and len(s) <= 5 and idx != first_i and idx != last_i:
            flush()
            blocks.append({"kind": "eq", "line": s, "lines": [line],
                           "col": col_label, "row": rows[idx]})
            continue
        if buf_row is None:
            buf_row = rows[idx]
        buf.append(line)
    flush()
    return blocks


def first_sentence(text, limit=300):
    text = re.sub(r"\s+", " ", text).strip()
    m = re.search(r"[。．!?](?:\s|$)", text)
    if m:
        text = text[:m.end()]
    return text[:limit]


def key_lines(lines):
    hits = []
    for ln in lines:
        s = ln.strip()
        if not s or len(s) > 300:
            continue
        if KEY_LINE_RE.search(s):
            hits.append(s)
    return hits


def main():
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, workdir = sys.argv[1], sys.argv[2]
    if not os.path.isfile(src):
        log("错误: 输入文件不存在: %s" % src)
        return 2
    os.makedirs(workdir, exist_ok=True)
    try:
        text = extract_text(src, workdir)
    except RuntimeError as e:
        log("错误: %s" % e)
        return 2
    pages, marker = split_pages(text)
    pages = [p for p in pages if p.strip()]
    if not pages:
        log("错误: 未提取到任何文本 (可能为扫描件或加密 PDF)")
        return 2
    total_chars = sum(len(p) for p in pages)
    log("页数=%d 总字符=%d 分页方式=%s" % (len(pages), total_chars, marker))

    page_blocks, page_chars, col_pages = [], [], []
    for pi, page in enumerate(pages, start=1):
        page_chars.append(len(page))
        cols = split_columns(page.splitlines())
        if len(cols) > 1:
            col_pages.append(pi)
        blocks = []
        for label, lines, rows in cols:
            blocks.extend(blockify(lines, pi, label, rows))
        blocks.sort(key=lambda b: (b.get("row", 0), b.get("col") or ""))
        for i, b in enumerate(blocks):
            b["id"] = "b%d" % i
        page_blocks.append(blocks)

    # 章节索引: heading 块; 第 1 页 Abstract 之前的 title-case 块取第一个作题名
    sections, meta_title = [], None
    abstract_seen = False
    for pi, blocks in enumerate(page_blocks, start=1):
        for b in blocks:
            if b["kind"] != "heading":
                continue
            h = b["line"]
            is_abstract = bool(re.match(r"^\s*(Abstract|摘要)", h, re.I))
            if pi == 1 and not abstract_seen and not is_abstract:
                if NUM_RE.match(h) is None and meta_title is None:
                    meta_title = h
                continue
            if is_abstract:
                abstract_seen = True
            sections.append({"heading": h, "page": pi, "block": b["id"]})
    for i, s in enumerate(sections):
        end_page = sections[i + 1]["page"] if i + 1 < len(sections) \
            else len(pages)
        s["page_range"] = [s["page"], end_page]
        s["id"] = "s%d" % (i + 1)

    tables, figures, equations = [], [], []
    for pi, blocks in enumerate(page_blocks, start=1):
        for b in blocks:
            s = b.get("line", "")
            if b["kind"] == "caption":
                if re.match(r"\s*(?:Table|表)", s):
                    tables.append({"page": pi, "line": s})
                else:
                    figures.append({"page": pi, "line": s})
            elif b["kind"] == "eq":
                equations.append({"page": pi, "line": s})

    if not sections:
        log("警告: 未检出章节标题, 证据包将按页组织")

    # 证据包
    out = ["# 证据包 (evidence pack)", "",
           "来源: %s | 页数: %d | 总字符: %d | 分页方式: %s" %
           (os.path.basename(src), len(pages), total_chars, marker), ""]
    if meta_title:
        out.append("论文题名 (检出): %s" % meta_title)
        out.append("")
    if col_pages:
        out.append("**版式警告**: 疑似双栏页: %s "
                   "(块号带 [L]/[R] 表示左/右列, 按左列后右列组织)。" %
                   ",".join(map(str, col_pages[:20])))
        out.append("")
    out.append("## 章节索引")
    for s in sections:
        out.append("- [%s] p%d-%d %s" %
                   (s["id"], s["page_range"][0], s["page_range"][1],
                    s["heading"]))
    out.append("")

    # 摘要全文
    ab_idx = next((i for i, s in enumerate(sections)
                   if re.match(r"^\s*(Abstract|摘要)", s["heading"], re.I)),
                  None)
    if ab_idx is not None:
        ab = sections[ab_idx]
        end_pos = None
        if ab_idx + 1 < len(sections):
            nxt = sections[ab_idx + 1]
            end_pos = (nxt["page"], nxt["block"])
        out.append("## 摘要全文 (p%d-%d)" %
                   (ab["page_range"][0], ab["page_range"][1]))
        started, done = False, False
        for pi, blocks in enumerate(page_blocks, start=1):
            for b in blocks:
                if pi == ab["page"] and b["id"] == ab["block"]:
                    started = True
                    continue
                if not started:
                    continue
                if end_pos and (pi, b["id"]) == end_pos:
                    done = True
                    break
                if b["kind"] == "heading":
                    continue
                txt = re.sub(r"\s+", " ", " ".join(b["lines"])).strip()
                if txt:
                    out.append("> " + txt[:600])
            if done:
                break
        out.append("")

    # 各章内容 (每块首句; 参考文献区仅记范围)
    ref_heads = re.compile(r"^(References|Bibliography|参考文献)$", re.I)
    cur_sec = None
    out.append("## 章节内容")
    for pi, blocks in enumerate(page_blocks, start=1):
        for b in blocks:
            if b["kind"] == "heading":
                match = [x for x in sections
                         if x["page"] == pi and x["block"] == b["id"]]
                if not match:
                    cur_sec = None
                    continue
                s = match[0]
                cur_sec = s
                if ref_heads.match(s["heading"]):
                    out.append("\n### [%s] p%d-%d %s (参考文献区, 仅记范围)" %
                               (s["id"], s["page_range"][0],
                                s["page_range"][1], s["heading"]))
                else:
                    out.append("\n### [%s] p%d-%d %s" %
                               (s["id"], s["page_range"][0],
                                s["page_range"][1], s["heading"]))
                continue
            if cur_sec and ref_heads.match(cur_sec["heading"]):
                continue
            txt = re.sub(r"\s+", " ", " ".join(b["lines"])).strip()
            if not txt:
                continue
            if b["kind"] == "para" and re.match(r"^[\d\s]{1,6}$", txt):
                continue  # 孤立的页码/日期行
            label = {"para": "段", "caption": "图/表注",
                     "eq": "公式"}.get(b["kind"], "块")
            col = "[%s]" % b["col"] if b.get("col") else ""
            out.append("- p%d-%s%s[%s] %s" %
                       (pi, b["id"], col, label, first_sentence(txt, 220)))

    kl = []
    for pi, page in enumerate(pages, start=1):
        for ln in key_lines(page.splitlines())[:MAX_KEY_LINES]:
            kl.append((pi, ln))
    if kl:
        out.append("\n## 关键数值行 (按页码)")
        for pi, ln in kl:
            out.append("- p%d %s" % (pi, ln[:200]))
    evidence = "\n".join(out)

    skipped_path = None
    if len(evidence) > EVIDENCE_BUDGET:
        lines, kept, skipped = evidence.splitlines(), [], []
        budget = EVIDENCE_BUDGET // 2
        for ln in lines:
            if budget > 0:
                kept.append(ln)
                budget -= len(ln)
            else:
                skipped.append(ln)
        kept.append("")
        kept.append("## SKIPPED (预算外, 按需精读)")
        for ln in skipped[:120]:
            if ln.startswith("###"):
                kept.append(ln)
        skipped_path = os.path.join(workdir, "evidence.skipped.md")
        with open(skipped_path, "w", encoding="utf-8") as f:
            f.write("# 预算外内容 (按需精读)\n\n" + "\n".join(skipped))
        evidence = "\n".join(kept)
        log("预算截断: 超出部分写入 evidence.skipped.md (%d 字符)" %
            len("\n".join(skipped)))

    with open(os.path.join(workdir, "pages.txt"), "w", encoding="utf-8") as f:
        f.write(PAGE_SEP.join(pages))
    manifest = {
        "source": os.path.basename(src),
        "meta_title": meta_title,
        "pages": len(pages),
        "total_chars": total_chars,
        "page_chars": page_chars,
        "split_marker": marker,
        "sections": sections,
        "tables": tables,
        "figures": figures,
        "equations": equations,
        "column_warning_pages": col_pages,
        "evidence_chars": len(evidence),
        "skipped_file": skipped_path,
    }
    with open(os.path.join(workdir, "manifest.json"), "w",
              encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    parts = [evidence[i:i + CHUNK_CHARS]
             for i in range(0, len(evidence), CHUNK_CHARS)]
    for i, part in enumerate(parts, start=1):
        name = "evidence.md" if len(parts) == 1 else "evidence.part%02d.md" % i
        with open(os.path.join(workdir, name), "w", encoding="utf-8") as f:
            f.write(part)
    log("证据包分块数=%d, 输出目录=%s" % (len(parts), workdir))
    print(json.dumps({
        "pages": len(pages), "total_chars": total_chars,
        "sections": len(sections),
        "column_warning_pages": col_pages[:10],
        "evidence_chars": len(evidence), "parts": len(parts),
        "outdir": workdir}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
