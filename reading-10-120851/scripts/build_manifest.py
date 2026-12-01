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

双栏处理: 对含宽空白沟的页, 按沟位把行拆成左右两列, 按"左列后右列"
的阅读顺序组织块并标注 [L]/[R]; 标题检测对列内行进行, 避免两栏内容
挤在同一行导致漏检。

无文本层 (扫描件): 自动判定文本层过薄 → pdftoppm 渲染每页 → 依次调用
ocr-tool (平台) / tesseract (兜底) 识别 → 重组成页文本。语言可用
SPN_OCR_LANG 覆盖 (默认 eng)。

退出码: 0 成功; 2 输入文件缺失或提取失败 (加密/损坏 PDF 给出明确原因)。
依赖: Python 标准库 + pdftotext (平台 pdf-text-tool); OCR 路径另需
pdftoppm (平台 pdf-render-tool) 与 ocr-tool/tesseract。
"""
import json
import os
import re
import subprocess
import sys

PAGE_SEP = "\f"
EVIDENCE_BUDGET = int(os.environ.get("SPN_EVIDENCE_BUDGET", "60000"))
CHUNK_CHARS = int(os.environ.get("SPN_CHUNK_CHARS", "14000"))
MAX_KEY_LINES = 400

MARKER_RE = re.compile(r"^\s*={3,}\s*PAGE[:：]?\s*(\d+)\s*={3,}\s*$", re.I)

KW_EN = (
    "Abstract|Introduction|Background|Related Work|Overview|Motivation|"
    "Method|Methods|Methodology|Approach|Implementation|"
    "Materials and Methods|Experimental|Experiments?|Experiment|Setup|"
    "Data|Datasets|Evaluation|Results|Results and Discussion|Discussion|"
    "Discussion and Conclusion|Conclusion|Conclusions|Summary|Limitations?|"
    "Future Work|Future Directions|Outlook|Acknowledg(e)?ments|References|"
    "Bibliography|Appendix|Supplementary|Abbreviations?|Nomenclature|"
    "Author Contributions|Data Availability|Code Availability|"
    "Conflict of Interest|Conflicts of Interest|Ethics|Declaration"
)
KW_RE = re.compile(r"^\s*(?:" + KW_EN + r")\s*\.?\s*:?\s*$", re.I)
CN_RE = re.compile(r"^\s*(\d{1,2}(?:[、.．]\d{1,2}){0,3})?[、.．]?\s*"
                   r"(摘要|引言|绪论|研究背景|相关工作|研究意义|创新点|"
                   r"算法设计|系统设计|实验装置|方法|材料与方法|实验|"
                   r"实验方法|实验设计|数据集?|结果|结果与讨论|结果分析|讨论|"
                   r"讨论与结论|结论|总结|性能评估|评估|局限|不足|展望|展望与不足|"
                   r"致谢|参考文献|附录|符号|缩略语|作者贡献|数据可用性|"
                   r"代码可用性|利益冲突|声明)\s*$")
NUM_RE = re.compile(
    r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(?=.*[A-Za-z\u4e00-\u9fff])"
    r"(\S[^\n]{2,80})$")
WIDE_GAP_RE = re.compile(r"\S {3,}\S")
STOPWORDS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of",
             "on", "or", "per", "the", "to", "via", "vs", "with"}
# OCR 模式下不采信 title-case 标题 (表格行列、识别噪声高), 只认编号/关键词标题
_ALLOW_TITLE_CASE = True


def title_case_ok(s):
    """无编号英文标题: 每个词首字母大写 (或为常见小写虚词), 且含一个
    正常单词 (首字母大写+后续小写、≥4 字符), 用于排除缩写/公式碎片。

    拒绝: 宽空白 (表格行列)、含数字/括号的词、纯缩写行、过短行。
    """
    if WIDE_GAP_RE.search(s):
        return False
    if len(s) < 8:
        return False
    words = [w for w in re.split(r"[ \-–—:/&,+']+", s) if w]
    if not (2 <= len(words) <= 12):
        return False
    if any(re.search(r"\d|\(|\)|\[|\]|\{|\}", w) for w in words):
        return False
    caps = 0
    for w in words:
        if w[:1].isupper() and (w[1:].islower() or w[1:] == ""):
            caps += 1
        elif w.islower() and w.lower() in STOPWORDS:
            continue
        else:
            return False
    if caps < 1:
        return False
    if not any(len(w) >= 4 and w[:1].isupper() and w[1:].islower()
               for w in words):
        return False
    return caps >= (len(words) + 1) // 2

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


def which(name):
    for d in os.environ.get("PATH", "").split(os.pathsep):
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return True
    return False


def _run(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def ocr_text(src, workdir):
    """无文本层 PDF → 渲染 + OCR, 返回页文本 (页间 \\f 分隔)。

    渲染用 pdftoppm (平台 pdf-render-tool); OCR 引擎按顺序找:
    ocr-tool (平台) → tesseract (本地/兜底)。找不到引擎时渲染好每页 PNG
    并抛出带人工接管指引的 RuntimeError。语言可由 SPN_OCR_LANG 覆盖。
    """
    if not which("pdftoppm"):
        raise RuntimeError(
            "扫描件且缺少 pdftoppm (平台 pdf-render-tool), 无法渲染页面")
    imgdir = os.path.join(workdir, "ocr_pages")
    os.makedirs(imgdir, exist_ok=True)
    prefix = os.path.join(imgdir, "page")
    dpi = os.environ.get("SPN_OCR_DPI", "200")
    r = _run(["pdftoppm", "-r", dpi, "-png", src, prefix])
    if r.returncode != 0:
        raise RuntimeError("页面渲染失败: %s" % (r.stderr.strip() or "未知"))
    pngs = sorted(f for f in os.listdir(imgdir) if f.endswith(".png"))
    if not pngs:
        raise RuntimeError("渲染未生成任何页面图像")
    engine = None
    if which("ocr-tool"):
        engine = "ocr-tool"
    elif which("tesseract"):
        engine = "tesseract"
    if engine is None:
        raise RuntimeError(
            "扫描件已渲染为 %d 页 PNG (目录 %s), 但环境中无 OCR 引擎; "
            "请用平台 ocr-tool 或视觉阅读逐页识别后写回 pages.txt" %
            (len(pngs), imgdir))
    lang = os.environ.get("SPN_OCR_LANG", "eng")
    pages = []
    for png in pngs:
        if engine == "tesseract":
            r = _run(["tesseract", os.path.join(imgdir, png), "stdout",
                      "-l", lang])
        else:  # ocr-tool: 平台接口, 输入图片输出文本到 stdout
            r = _run(["ocr-tool", os.path.join(imgdir, png)])
        if r.returncode != 0:
            pages.append("")  # 该页 OCR 失败, 留空并继续
        else:
            pages.append(r.stdout)
    return PAGE_SEP.join(pages)


def extract_text(src, workdir):
    """提取论文文本, 返回 (text, mode); mode ∈ pdftotext-layout | ocr。"""
    src = os.fspath(src)
    if src.lower().endswith(".txt"):
        with open(src, encoding="utf-8", errors="replace") as f:
            return f.read(), "txt"
    if not which("pdftotext"):
        raise RuntimeError(
            "未找到 pdftotext (平台 pdf-text-tool) 且输入不是 .txt")
    raw = os.path.join(workdir, "raw.txt")
    proc = _run(["pdftotext", "-layout", "-enc", "UTF-8", src, raw])
    if proc.returncode != 0:
        raise RuntimeError(
            "pdftotext 提取失败: %s" % (proc.stderr.strip() or "未知错误"))
    with open(raw, encoding="utf-8", errors="replace") as f:
        text = f.read()
    # 文本层过薄 → 判定扫描件, 走 OCR
    page_count = text.count(PAGE_SEP) + 1
    total_stripped = sum(len(p.strip()) for p in text.split(PAGE_SEP))
    if total_stripped < 60 * page_count:
        log("文本层过薄 (平均 %d 字符/页), 判定扫描件, 转入 OCR" %
            (total_stripped // max(1, page_count)))
        return ocr_text(src, workdir), "ocr"
    return text, "pdftotext-layout"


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
    # title-case 只在段首 (流首或空行后) 认定, 避免误抓句中行;
    # OCR 模式 (_ALLOW_TITLE_CASE=False) 下不采信 title-case
    if at_para_start and _ALLOW_TITLE_CASE and title_case_ok(s) and \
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
    mid_splits = 0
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
                split_ends.append(end)
            else:
                lefts.append(ln.rstrip())
                rights.append("")
        elif span >= 6:
            lefts.append(ln[:start].rstrip())
            rights.append(ln[end:].lstrip())
            split_ends.append(end)
            mid_splits += 1
        else:
            lefts.append(ln.rstrip())
            rights.append("")
        rows.append(ridx)
    two_col = False
    if split_ends and len(split_ends) >= 0.25 * len(nonempty):
        lhs, rhs = heading_xs(nonempty)
        two_col = lhs >= 1 and rhs >= 1
        if not two_col and lhs == 0 and rhs == 0 and len(split_ends) >= 4:
            # 无标题页兜底: 各拆分行右列起点 x 一致 (沟位一致) → 判双栏
            bins = {}
            for e in split_ends:
                b = (e // 6) * 6
                bins[b] = bins.get(b, 0) + 1
            consistent = max(bins.values()) / len(split_ends) >= 0.6
            two_col = consistent and mid_splits >= 0.15 * len(nonempty)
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
        text, extraction = extract_text(src, workdir)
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

    global _ALLOW_TITLE_CASE
    _ALLOW_TITLE_CASE = (extraction != "ocr")

    page_blocks, page_chars, col_pages = [], [], []
    for pi, page in enumerate(pages, start=1):
        page_chars.append(len(page))
        cols = split_columns(page.splitlines())
        if len(cols) > 1:
            col_pages.append(pi)
        blocks = []
        for label, lines, rows in cols:
            blocks.extend(blockify(lines, pi, label, rows))
        # 恢复阅读顺序: 双栏页按"左列自上而下 → 右列自上而下"组织,
        # 使同一节的正文块归到本节标题之下, 避免两栏按行交错导致错位。
        # 第 1 页正文标题 (编号/关键词) 之前的内容按行序作前置元信息。
        cut_row = 0
        if pi == 1:
            for b in blocks:
                if b["kind"] == "heading" and \
                        (KW_RE.match(b["line"]) or CN_RE.match(b["line"]) or
                         NUM_RE.match(b["line"])):
                    cut_row = b["row"]
                    break
        col_rank = {"L": 1, "R": 2}

        def sort_key(b):
            if pi == 1 and cut_row and b.get("row", 0) < cut_row:
                return (0, b.get("row", 0), 0)
            return (1, col_rank.get(b.get("col"), 1), b.get("row", 0))

        blocks.sort(key=sort_key)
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
    if meta_title is None and page_blocks:
        # 兜底: OCR 模式或标题未被判为 heading 时, 取首页首个非空段落首行
        for b in page_blocks[0]:
            if b["kind"] == "para" and b["lines"]:
                line = b["lines"][0].strip()
                if len(line) >= 6:
                    meta_title = line[:120]
                    break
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
           "来源: %s | 页数: %d | 总字符: %d | 分页方式: %s | 提取: %s" %
           (os.path.basename(src), len(pages), total_chars, marker,
            extraction), ""]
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
        "extraction": extraction,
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
