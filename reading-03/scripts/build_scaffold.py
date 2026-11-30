#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_scaffold.py — 文献翻译脚手架: 提取/切段/保护/术语候选/批次提示词.

用法:
  python3 build_scaffold.py <paper.pdf | paper.txt | paper.md> <workdir>
      [--lang-in en] [--lang-out zh]
      [--only REGEX] [--max-batches N] [--batch-chars N]
      [--glossary glossary.json] [--title TITLE]

输出 (写入 workdir):
  pages.txt              页级文本 (\\f 分隔), 供核对原文
  scaffold.json          页数/段表(含受保护原文)/术语候选/批次计划/警告
  glossary_candidates.json  术语候选 (未提供 --glossary 时生成)
  summary.md             给 Agent 的一页摘要
  prompts/part_NN.md     各批次翻译提示词 (含锁定术语表, 提供 --glossary 时)

双栏处理: 对含宽空白沟的页, 按沟位把行拆成左右两列, 左列块在前、右列块在后;
列名带 [L]/[R]。仅依赖 Python 标准库; 文本提取调用系统 pdftotext。
退出码: 0 成功; 2 输入缺失或提取失败 (给出原因)。
"""
import argparse
import glob
import json
import os
import re
import statistics
import subprocess
import sys
from collections import Counter

PAGE_SEP = "\f"

WIDE_GAP_RE = re.compile(r"\S {3,}\S")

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
STOPWORDS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "of",
             "on", "or", "per", "the", "to", "via", "vs", "with", "is", "are",
             "was", "were", "be", "been", "we", "our", "this", "that", "these",
             "those", "their", "its", "it", "can", "may", "also", "using",
             "used", "use", "et", "al"}

CN_STOP = {"的是", "这个", "这些", "那些", "一种", "一个", "以及", "进行", "通过",
           "其中", "对于", "由于", "因此", "从而", "并且", "但是", "如果", "可以",
           "具有", "我们", "他们", "本文", "研究", "方法", "结果", "实验", "数据",
           "相关", "不同", "上述", "如下", "主要", "基于", "提出", "表明", "如图",
           "所示", "用于", "从而", "随着", "需要", "能够", "实现", "分析"}

TABLE_FIG_RE = re.compile(
    r"^\s*(?:Table|Figure|Fig\.|Scheme|Algorithm)\s*\d+", re.I)
TABLE_FIG_CN_RE = re.compile(r"^\s*(?:表|图|算法|方案)\s*\d+")
EQ_RE = re.compile(r"^\s*\(?\d{1,3}\)?\s*$")
REF_LINE_RE = re.compile(r"^\s*\[\d+\]\s*\S")
ROW_WIDE_RE = re.compile(r"\S.*? {3,}\S.*? {3,}\S")
NUMTOK_RE = re.compile(r"\d+(?:[.,]\d+)*")

MATHISH = set("=<>≤≥≠≈±×÷√∑∫∂∇∞°′″αβγδεζηθλμνξπρστφχψωΓΔΘΛΞΠΣΦΨΩ"
              "→←↔⇒⇐⇔≡∼‖⟨⟩∅∩∪∀∃∝∧∨¬∈∉⊆⊂⊇⊃⊗⊕⊙·×∙^_[]{}()")

MAX_PARA_CHARS = 900
DEFAULT_BATCH_CHARS = 3200
DEFAULT_MAX_BATCHES = 40


def log(msg):
    print(msg, file=sys.stderr)


def which(name):
    for d in os.environ.get("PATH", "").split(os.pathsep):
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return True
    return False


def extract_text(src, workdir, ocr=False):
    src = os.fspath(src)
    if not os.path.exists(src):
        raise RuntimeError("材料不存在: %s" % src)
    low = src.lower()
    if low.endswith((".txt", ".md", ".markdown")):
        with open(src, encoding="utf-8", errors="replace") as f:
            return f.read()
    if ocr:
        return extract_text_ocr(src, workdir)
    if not which("pdftotext"):
        raise RuntimeError("未找到 pdftotext (平台 pdf-text-tool) 且输入不是 .txt/.md")
    raw = os.path.join(workdir, "raw.txt")
    proc = subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", src, raw],
        capture_output=True, text=True, timeout=240)
    if proc.returncode != 0:
        raise RuntimeError("pdftotext 提取失败: %s" % (proc.stderr.strip() or "未知错误"))
    with open(raw, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if not text.strip():
        raise RuntimeError("pdftotext 输出为空: 可能是扫描件 (无文本层), 走 OCR 路径 (加 --ocr)")
    return text


def extract_text_ocr(src, workdir):
    """OCR 路径 (平台 pdf-render-tool + ocr-tool): pdftoppm 出图 + tesseract 逐页识别。

    输出页间以 \\f 分隔, 版面信息只有页级; 识别质量差处由 Agent 标 uncertain。
    """
    if not which("pdftoppm"):
        raise RuntimeError("OCR 需要 pdftoppm (平台 pdf-render-tool), 未找到")
    if not which("tesseract"):
        raise RuntimeError("OCR 需要 tesseract (平台 ocr-tool), 未找到")
    img_dir = os.path.join(workdir, "ocr_pages")
    os.makedirs(img_dir, exist_ok=True)
    prefix = os.path.join(img_dir, "page")
    proc = subprocess.run(
        ["pdftoppm", "-r", "200", "-gray", "-png", src, prefix],
        capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError("pdftoppm 出图失败: %s" % (proc.stderr.strip() or "未知错误"))
    imgs = sorted(glob.glob(prefix + "*.png"))
    if not imgs:
        raise RuntimeError("pdftoppm 未生成页面图片")
    langs = "eng"
    try:
        avail = subprocess.run(["tesseract", "--list-langs"],
                               capture_output=True, text=True, timeout=60).stdout
        if "chi_sim" in avail:
            langs = "eng+chi_sim"
    except Exception:
        pass
    pages = []
    for img in imgs:
        out = img[:-4] + "_txt"
        proc = subprocess.run(
            ["tesseract", img, out, "-l", langs, "--psm", "1"],
            capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            log("WARNING: OCR 失败 %s: %s" % (img, proc.stderr.strip()[:200]))
            continue
        with open(out + ".txt", encoding="utf-8", errors="replace") as f:
            pages.append(f.read())
    if not pages:
        raise RuntimeError("OCR 未产出任何页文本")
    return PAGE_SEP.join(pages)


def split_pages(text):
    if PAGE_SEP in text:
        pages = [p for p in text.split(PAGE_SEP) if p.strip()]
        if len(pages) > 1:
            return pages
    return [text]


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
    if at_para_start and title_case_ok(s) and \
            not s.endswith((".", ":", ";", "。", "，")):
        return s
    return None


def title_case_ok(s):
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


def heading_xs(lines):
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


def detect_column_split(lines):
    """检测双栏拆列位 (字符索引), 返回 int 或 None。

    候选位置: (A) 同行拆列的大间隙聚集位 (按 4 字符分箱, 覆盖 ≥ max(6,25%) 非空行);
    (B) 前导空白 ≥12 的行 (右列独占行) 的前导空白中位。
    任一候选按固定位置试拆全页, 通过门槛才认定双栏:

    模式 A (同行拆列):
      - 两侧非空行各 ≥ 30% / ≥ 20%, 内容中位宽 8~65;
      - 无宽间隙行 (纯左栏短行) 中位长 ≤ 80 (排除单栏整行正文);
      - 多间隙行占比 < 30% (排除整页表格: 表行有 ≥2 个宽空白).
    模式 B (分列独占行):
      - 左侧非空行 ≥ 45% 且右侧非空行 ≥ 25% (右列是连贯一栏);
      - 左侧内容中位宽 15~60, 右侧 25~65, 且右列 ≥60% 为文字
        (≥2 字母/汉字; 排除坐标轴刻度、公式碎片、算法注释)。
    """
    nonempty = [ln for ln in lines if ln.strip()]
    n = len(nonempty)
    if n < 10:
        return None
    gap_rows = 0
    multi_gap_rows = 0
    counts = Counter()
    no_gap_lens = []
    for ln in nonempty:
        runs = [(m.start(), m.end()) for m in re.finditer(r" {2,}", ln)]
        valid = [(s, e) for s, e in runs
                 if e - s >= 6 and s > 0 and e < len(ln) and s <= 0.6 * len(ln)
                 and ln[:s].strip() and ln[e:].strip()]
        if valid:
            gap_rows += 1
            if len(valid) >= 2:
                multi_gap_rows += 1
            for s, _ in valid:
                counts[(s + 2) // 4 * 4] += 1
        else:
            no_gap_lens.append(len(ln.strip()))
    lead = [len(l) - len(l.lstrip()) for l in nonempty]

    def try_pos(pos):
        lp, rp, rw = [], [], 0
        for ln in nonempty:
            left = ln[:pos].rstrip()
            right = ln[pos:].lstrip()
            if left:
                lp.append(len(left))
            if right:
                rp.append(len(right))
                if len(re.findall(r"[A-Za-z\u4e00-\u9fff]", right)) >= 2:
                    rw += 1
        if not lp or not rp:
            return False
        if len(lp) < 0.35 * n or len(rp) < 0.25 * n:
            return False
        med_l = statistics.median(lp)
        med_r = statistics.median(rp)
        if not (8 <= med_l <= 65 and 8 <= med_r <= 65):
            return False
        if no_gap_lens and statistics.median(no_gap_lens) > 75:
            return False
        # 整页表格判别: 多间隙行占比过高
        if gap_rows and multi_gap_rows / gap_rows >= 0.3:
            return False
        return True

    def try_pos_b(pos):
        """分列独占行模式: 更严的连贯性门槛, 防单栏页的缩进行/公式/算法误拆。"""
        lp, rp, rw, rm = [], [], 0, 0
        for ln in nonempty:
            left = ln[:pos].rstrip()
            right = ln[pos:].lstrip()
            if left:
                lp.append(len(left))
            if right:
                rp.append(len(right))
                if len(re.findall(r"[A-Za-z\u4e00-\u9fff]", right)) >= 2:
                    rw += 1
                if re.search(r"[=+\-±×÷≤≥≈∈∉∑∫√→←\u2200-\u22ff"
                             r"\U0001D400-\U0001D7FFα-ωΓ-Ω]", right):
                    rm += 1
        if len(lp) < 0.5 * n or len(rp) < 0.3 * n:
            return False
        med_l = statistics.median(lp)
        med_r = statistics.median(rp)
        if not (15 <= med_l <= 60 and 25 <= med_r <= 65):
            return False
        if rp and rw / len(rp) < 0.7:
            return False
        # 右列以公式为主 (数学符号占比高) → 是居中公式/算法行, 不是文字栏
        if rp and rm / len(rp) >= 0.4:
            return False
        return True

    # 模式 A 候选 (支持行占比提高, 降低误拆)
    if counts:
        pos, cnt = counts.most_common(1)[0]
        if cnt >= max(8, 0.30 * n) and try_pos(pos):
            return pos
    # 模式 B 候选
    right_only = [i for i, ld in enumerate(lead) if ld >= 12]
    left_only = [i for i, ld in enumerate(lead) if ld < 12]
    if len(right_only) >= max(8, 0.22 * n) and len(left_only) >= max(8, 0.22 * n):
        pos_b = int(statistics.median(lead[i] for i in right_only))
        if try_pos_b(pos_b):
            return pos_b
    return None


def split_columns(lines):
    """双栏识别与拆列: 返回 [(label, lines, rows)]。

    兼容两种版面: 同行拆列 (间隙在拆列位附近 → 左右各取) 与分列独占行
    (前导空白 ≥12 → 右列; 顶格行 → 左列, 且左行内容不越过拆列位)。
    """
    nonempty = [ln for ln in lines if ln.strip()]
    if len(nonempty) < 10:
        return [(None, lines, list(range(len(lines))))]
    pos = detect_column_split(lines)
    if pos is None:
        return [(None, lines, list(range(len(lines))))]
    lhs, rhs = heading_xs(nonempty)
    lefts, rights, rows = [], [], []
    for ridx, ln in enumerate(lines):
        if not ln.strip():
            lefts.append("")
            rights.append("")
            rows.append(ridx)
            continue
        lead = len(ln) - len(ln.lstrip())
        if lead >= 12 and lead >= pos - 4:
            lefts.append("")
            rights.append(ln.lstrip())
        else:
            # 找拆列位附近 (±6) 的最宽间隙; 无则整行归左
            runs = [(m.start(), m.end()) for m in re.finditer(r" {2,}", ln)]
            near = [(s, e) for s, e in runs
                    if e - s >= 6 and abs(s - pos) <= 6 and ln[e:].strip()]
            if near:
                s, e = near[0]
                lefts.append(ln[:s].rstrip())
                rights.append(ln[e:].lstrip())
            else:
                lefts.append(ln.rstrip())
                rights.append("")
        rows.append(ridx)
    # 右列几乎全空 = 误检, 回退单栏
    if sum(1 for r in rights if r.strip()) < 0.2 * len(nonempty):
        return [(None, lines, list(range(len(lines))))]
    # 左列碎片化 (中位行长过短) = 误拆正文, 回退单栏
    left_lens = [len(x.strip()) for x in lefts if x.strip()]
    if left_lens and statistics.median(left_lens) < 12:
        return [(None, lines, list(range(len(lines))))]
    return [("L", lefts, rows), ("R", rights, rows)]


def blockify(lines, page_no, col_label, rows=None):
    """行流 -> 块列表: {kind, line, lines, col, row}。"""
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
            blocks.append({"kind": "caption", "line": s[:200], "lines": [line],
                           "col": col_label, "row": rows[idx]})
            continue
        if EQ_RE.match(s) and len(s) <= 5 and idx != first_i and idx != last_i:
            flush()
            blocks.append({"kind": "eq", "line": s, "lines": [line],
                           "col": col_label, "row": rows[idx]})
            continue
        # 三线表行: 一行含 ≥2 个宽空白沟 (≥3 列), 单元格以 " | " 分隔保留边界
        if ROW_WIDE_RE.search(s) and not any(
                ch in s for ch in ("=", "→", "←", "≤", "≥")):
            flush()
            cells = " | ".join(c.strip() for c in re.split(r"\s{2,}", s) if c.strip())
            blocks.append({"kind": "table_row", "line": cells,
                           "lines": [line], "col": col_label, "row": rows[idx]})
            continue
        if buf_row is None:
            buf_row = rows[idx]
        buf.append(line)
    flush()
    return blocks


def clean_ctl(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text or "")


def join_lines(lines):
    out, prev = [], None
    for ln in lines:
        s = clean_ctl(ln).strip()
        if not s:
            continue
        if prev is None:
            out.append(s)
        elif prev.endswith("-"):
            out[-1] = out[-1][:-1] + s
        else:
            out.append(s)
        prev = s
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def math_density(text):
    if not text:
        return 0.0
    n = sum(1 for c in text if c in MATHISH)
    return n / max(1, len(text))


def split_long_para(text):
    """把长段落按句界切成 ≤MAX_PARA_CHARS 的小段, 保持顺序。"""
    if len(text) <= MAX_PARA_CHARS:
        return [(text, False)]
    parts, buf = [], []
    for sent in re.split(r"(?<=[.!?。！？;；])\s+", text):
        if buf and sum(len(x) for x in buf) + len(sent) + 1 > MAX_PARA_CHARS:
            parts.append(" ".join(buf))
            buf = [sent]
        else:
            buf.append(sent)
        if len(sent) > MAX_PARA_CHARS * 2:
            # 极端长句按词边界硬切
            while len(sent) > MAX_PARA_CHARS:
                cut = sent[:MAX_PARA_CHARS]
                at = max(cut.rfind(" "), cut.rfind(","), cut.rfind(";"))
                at = at if at > MAX_PARA_CHARS // 2 else MAX_PARA_CHARS
                parts.append(sent[:at].strip())
                sent = sent[at:].strip()
            buf = [sent] if sent else []
    if buf:
        parts.append(" ".join(buf))
    parts = [p for p in parts if p.strip()]
    return [(p, i > 0) for i, p in enumerate(parts)]


def priority_for(zone, kind):
    z = (zone or "").lower()
    if kind == "heading":
        return 1
    if kind == "eq":
        return 0
    if kind == "caption":
        return 2
    if kind == "table_row":
        return 3
    if kind == "reference":
        return 9
    if re.search(r"abstract|摘要", z):
        return 1
    if re.search(r"introduction|intro|引言|绪论|background|背景", z):
        return 2
    if re.search(r"conclusion|summary|outlook|future|结论|展望|总结", z):
        return 2
    return 3


def build_segments(pages, lang_in):
    segments = []
    col_warnings = []
    seq_by_page = {}
    for pno, page in enumerate(pages, start=1):
        lines = page.splitlines()
        last_table = {}
        for col_label, col_lines, rows in split_columns(lines):
            for blk in blockify(col_lines, pno, col_label, rows):
                text = join_lines(blk["lines"]) if blk["kind"] == "para" \
                    else clean_ctl(blk["line"]).strip()
                if not text:
                    continue
                kind = blk["kind"]
                col_key = col_label or ""
                # 记录最近的表号, 供后续 table_row 段关联 (表注→表头/表体可回查)
                if kind == "caption":
                    m = re.match(r"^\s*(?:Table|表)\s*([0-9IVXLC]+)\b",
                                 blk.get("line", ""), re.I)
                    if m:
                        last_table[col_key] = m.group(1)
                if kind == "para" and REF_LINE_RE.match(text) and \
                        re.match(r"^\s*\[\d+\]", text):
                    kind = "reference"
                pieces = split_long_para(text) if kind == "para" else [(text, False)]
                for piece, is_cont in pieces:
                    seq = seq_by_page.get(pno, 0) + 1
                    seq_by_page[pno] = seq
                    col = "" if col_label is None else col_label
                    verbatim = kind == "eq"
                    skip_reason = None
                    # 页眉/装饰噪声: arXiv 号、投稿状态、纯数字碎片
                    if kind == "para":
                        if re.match(r"^\s*(arXiv:|Under review|Submitted to|Accepted)",
                                    piece, re.I):
                            skip_reason = "页眉噪声"
                        elif not re.search(r"[A-Za-z\u4e00-\u9fff]{2,}", piece):
                            verbatim = True  # 纯数字/符号碎片 (坐标轴刻度等), 原样保留
                    segments.append({
                        "id": "S%02d-%03d" % (pno, seq),
                        "page": pno,
                        "col": col,
                        "kind": kind,
                        "source": piece,
                        "zone": None,
                        "priority": priority_for(None, kind),
                        "verbatim": verbatim,
                        "skip_reason": skip_reason,
                        "cont": is_cont,
                        "table_ref": last_table.get(col_key)
                                     if kind == "table_row" else None,
                    })
    # 双栏警告
    for pno, page in enumerate(pages, start=1):
        n = len([ln for ln in page.splitlines() if ln.strip()])
        if n >= 10:
            cols = split_columns(page.splitlines())
            if len(cols) == 2:
                col_warnings.append(pno)
    return segments, col_warnings


def assign_zones(segments):
    cur = {"L": None, "R": None}
    for seg in segments:
        key = seg["col"] or "L"
        if seg["kind"] == "heading":
            cur[key] = seg["source"]
        seg["zone"] = cur[key]
    return segments


def build_glossary_candidates(segments, limit=40):
    from collections import Counter
    acro = Counter()
    phrases = Counter()
    words = Counter()
    han_grams = Counter()
    for seg in segments:
        if seg["kind"] in ("heading", "reference", "table_row", "eq"):
            continue
        t = seg["source"]
        for m in re.findall(r"\b[A-Z]{2,8}\b", t):
            acro[m] += 1
        for m in re.findall(r"\b[A-Z][a-z]+(?:[- ][A-Z][a-z]+){1,4}\b", t):
            phrases[m] += 1
        for w in re.findall(r"[A-Za-z]{6,}", t):
            wl = w.lower()
            if wl not in STOPWORDS and not w.isupper():
                words[wl] += 1
        # 中文 2~4 字词候选 (过滤常见虚词)
        for m in re.findall(r"[\u4e00-\u9fff]{2,4}", t):
            if m not in CN_STOP:
                han_grams[m] += 1
    cands = []
    for term, c in acro.items():
        if c >= 2:
            cands.append({"term": term, "count": c, "kind": "acronym"})
    # 全称-缩写配对: "recurrent neural networks (RNN)" → 全称与缩写都要锁
    defs = Counter()
    pairs = {}
    for seg in segments:
        if seg["kind"] in ("heading", "reference", "table_row", "eq"):
            continue
        for m in re.finditer(
                r"\b([A-Z][a-z-]*(?:\s+[A-Za-z][a-z-]*){0,5})\s+\(([A-Z]{2,8})\)",
                seg["source"]):
            full, acr = m.group(1).strip(), m.group(2)
            if len(full) > 60 or len(full.split()) > 6:
                continue
            defs[full] += 1
            pairs.setdefault(acr, full)
    for term, c in defs.items():
        if c >= 1 and len(term.split()) >= 2:
            cands.append({"term": term, "count": c, "kind": "definition"})
    for term, c in phrases.items():
        if c >= 2 and len(term) <= 60:
            cands.append({"term": term, "count": c, "kind": "phrase"})
    for term, c in words.most_common(25):
        if c >= 5 and not any(term == x["term"].lower() for x in cands):
            cands.append({"term": term, "count": c, "kind": "word"})
    for term, c in han_grams.most_common(25):
        if c >= 3 and len(term) >= 2:
            cands.append({"term": term, "count": c, "kind": "zh_gram"})
    for cand in cands:
        if cand["kind"] == "acronym" and cand["term"] in pairs:
            cand["pair"] = pairs[cand["term"]]
    cands.sort(key=lambda x: -x["count"])
    return cands[:limit]


def load_glossary(path):
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("terms", data if isinstance(data, list) else [])
    out = []
    for it in items:
        if isinstance(it, str):
            out.append({"term": it, "translation": "", "status": "needs_review"})
        else:
            out.append(it)
    return {"source": data.get("source", path), "terms": out}


DEF_NP_RE = re.compile(
    r"\b(this|that|these|those|the|our|their|its)\s+"
    r"([A-Z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){0,3})\b")
PRON_RE = re.compile(r"\b(it|they|them|their|its)\b", re.I)
FORMER_LATTER_RE = re.compile(r"\b(the former|the latter|the above|the proposed|"
                              r"the aforementioned)\b", re.I)


def build_referent_candidates(segments, limit=20):
    """从正文抽取指代候选: 定指/指示名词短语、代词、the former/latter 等。

    候选是启发式的; 具体先行词由 Agent 在阶段 2 解析后写入 referent_map.json。
    """
    defnp = Counter()
    pronouns = Counter()
    fl = Counter()
    for seg in segments:
        if seg["kind"] in ("heading", "reference", "table_row", "eq"):
            continue
        t = seg["source"]
        for m in DEF_NP_RE.finditer(t):
            head = m.group(2).strip()
            if head.lower() in STOPWORDS or len(head) < 3:
                continue
            defnp[m.group(0)] += 1
        for m in PRON_RE.finditer(t):
            pronouns[m.group(1).lower()] += 1
        for m in FORMER_LATTER_RE.finditer(t):
            fl[m.group(1).lower()] += 1
    cands = []
    for term, c in defnp.items():
        if c >= 2:
            cands.append({"anaphor": term, "count": c, "kind": "def_np"})
    for term, c in pronouns.items():
        if c >= 3:
            cands.append({"anaphor": term, "count": c, "kind": "pronoun"})
    for term, c in fl.items():
        cands.append({"anaphor": term, "count": c, "kind": "former_latter"})
    cands.sort(key=lambda x: -x["count"])
    return cands[:limit]


def load_referent_map(path):
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("refers", data if isinstance(data, list) else [])
    out = []
    for it in items:
        if isinstance(it, str):
            out.append({"anaphor": it, "antecedent": "", "translation": "",
                        "status": "needs_review"})
        else:
            out.append(it)
    return {"source": data.get("source", path), "refers": out}


def filter_segments(segments, only_re, max_batches, batch_chars, priority_first=False):
    """返回 (included, skipped)。included = 计划内要翻译的段 (不含 verbatim 段)。

    默认按阅读顺序 (页/段号) 打包, 保持逐段翻译的上下文连续性;
    --priority-first 仅在预算受限的全文档翻译下启用, 把摘要/引言/结论/标题提前。
    """
    included, skipped, verbatim = [], [], []
    first_heading = None
    for seg in segments:
        if seg.get("verbatim"):
            verbatim.append(seg)
            continue
        if seg.get("skip_reason"):
            skipped.append(seg)
            continue
        if seg["kind"] == "reference" and not (only_re and only_re.search("reference")):
            seg["skip_reason"] = "参考文献默认不译 (任务要求时用 --only 或改 scope)"
            skipped.append(seg)
            continue
        if only_re:
            zone = (seg.get("zone") or "") or ""
            is_first_title = (seg["kind"] == "heading" and first_heading is None
                              and seg["page"] == 1)
            if seg["kind"] == "heading":
                first_heading = seg["id"]
            if not (only_re.search(zone) or only_re.search(seg["kind"]) or is_first_title):
                seg["skip_reason"] = "范围过滤 (--only %s)" % only_re.pattern
                skipped.append(seg)
                continue
        included.append(seg)
    if priority_first:
        included.sort(key=lambda s: (s["priority"], s["page"], s["id"]))
    else:
        included.sort(key=lambda s: (s["page"], s["id"]))
    # 打包批次
    batches, cur, cur_chars = [], [], 0
    for seg in included:
        chars = len(seg.get("_protected_source", "") or "")
        if cur and (cur_chars + chars > batch_chars or len(cur) >= 20):
            batches.append(cur)
            cur, cur_chars = [], 0
        if max_batches and len(batches) >= max_batches:
            seg["skip_reason"] = "批次上限 --max-batches %d" % max_batches
            skipped.append(seg)
            continue
        cur.append(seg)
        cur_chars += chars
    if cur:
        batches.append(cur)
    if max_batches and len(batches) > max_batches:
        for seg in batches[max_batches:]:
            seg["skip_reason"] = "批次上限 --max-batches %d" % max_batches
            skipped.extend(seg)
        batches = batches[:max_batches]
    return included, skipped, verbatim, batches


def protect_segment(seg):
    """对 source 做占位符保护, 写入 _protected_source 与 _formula_map。"""
    import protect_formulas as pf
    mapping, counter = {}, [0]
    out = pf.protect_extra(seg["source"], mapping, counter)
    out, mapping = pf.protect(out, mapping, counter)
    seg["_protected_source"] = out
    seg["_formula_map"] = mapping
    return seg


def write_prompts(workdir, batches, glossary, referent, lang_in, lang_out, title):
    pdir = os.path.join(workdir, "prompts")
    os.makedirs(pdir, exist_ok=True)
    total = len(batches)
    for i, batch in enumerate(batches, start=1):
        lines = []
        lines.append(f"# 翻译批次 {i:02d} / 共 {total:02d}")
        lines.append("")
        lines.append(f"- 材料: 《{title}》 (页码: p{min(s['page'] for s in batch)}–p{max(s['page'] for s in batch)})")
        lines.append(f"- 方向: {lang_in} → {lang_out}")
        lines.append("")
        lines.append("## 翻译规则 (必须全部遵守)")
        lines.append("")
        lines.append("1. 逐段翻译, 段号与原文一一对应, 一段不漏、不加。")
        lines.append("2. `{vN}` 是受保护占位符 (公式/符号/数字单位/文献编号), 必须**原样保留**: 不增、不减、不改。")
        lines.append("3. 术语一律使用下方「锁定术语表」译名; 表中未收录的术语按学科惯例翻译, 同一术语全篇同一译名。")
        lines.append("4. 否定、限定 (only/except/unless/不超过/至少等)、因果与让步关系不得丢失或反转。")
        lines.append("5. 数字与原文一致, 不做单位换算。")
        lines.append("6. 指代项按下方「指代关系表」统一译名, 保持指代对象不变; 表格行中 ` | ` 为单元格分隔符, 必须原样保留。")
        lines.append("7. 译不准处标 `〔待核:原因〕`, 不要猜测掩盖。")
        lines.append("8. 输出**严格 JSON 对象** `{\"<seg_id>\": \"<译文>\", ...}`, 只含本批段;")
        lines.append(f"   保存到 `/app/work/translations/batch_{i:02d}.json`。")
        lines.append("")
        lines.append("## 锁定术语表")
        lines.append("")
        if glossary:
            locked = [t for t in glossary["terms"]
                      if t.get("status") == "locked" and t.get("translation")]
            # 只列出本批原文实际出现的术语 (省 token, 少干扰; 全表在 glossary.json)
            batch_src = " ".join((s.get("_protected_source") or "") for s in batch)
            relevant = []
            for t in locked:
                term = t.get("term") or ""
                if not term:
                    continue
                if re.search(r"[\u4e00-\u9fff]", term):
                    hit = term in batch_src
                else:
                    hit = bool(re.search(
                        r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",
                        batch_src, re.I))
                if hit:
                    relevant.append(t)
            if relevant:
                lines.append("(仅本批出现的术语; 全表在 /app/work/glossary.json)")
                lines.append("")
                for t in relevant:
                    forb = ""
                    if t.get("forbidden_variants"):
                        forb = "  (禁用: %s)" % ", ".join(t["forbidden_variants"])
                    ctx = ""
                    if t.get("context"):
                        ctx = "  (语境: %s)" % str(t["context"])[:80]
                    rat = ""
                    if t.get("note") or t.get("rationale"):
                        rat = "  (依据: %s)" % str(t.get("note") or t.get("rationale"))[:80]
                    lines.append("- %s → %s%s%s%s" % (t["term"], t["translation"], forb, ctx, rat))
            else:
                lines.append("(本批未出现锁定术语; 未收录术语按学科惯例, 与全文保持一致)")
        else:
            lines.append("(空: 本任务未锁定术语, 按学科惯例保持全文一致)")
        lines.append("")
        lines.append("## 指代关系表")
        lines.append("")
        if referent:
            locked_ref = [r for r in referent["refers"]
                          if r.get("status") == "locked" and r.get("translation")]
            if locked_ref:
                for r in locked_ref:
                    lines.append(f"- {r['anaphor']} (→ {r.get('antecedent') or '?'}) → {r['translation']}")
            else:
                lines.append("(空: 本任务未锁定指代关系)")
        else:
            lines.append("(空: 本任务未锁定指代关系, 指代项按上下文统一译名)")
        lines.append("")
        lines.append("## 原文段")
        lines.append("")
        for seg in batch:
            coltxt = {"L": "左栏", "R": "右栏", "": ""}.get(seg["col"], seg["col"])
            kindtxt = {"para": "正文", "heading": "标题", "caption": "图注/表注",
                       "table_row": "表行", "eq": "公式"}.get(seg["kind"], seg["kind"])
            extra = []
            if seg.get("zone"):
                extra.append("章节: %s" % seg["zone"][:60])
            if seg.get("cont"):
                extra.append("接上段")
            if seg.get("table_ref"):
                extra.append("表 %s" % seg["table_ref"])
            head = "### %s (p%02d %s %s%s)" % (
                seg["id"], seg["page"], coltxt, kindtxt,
                " | " + " | ".join(extra) if extra else "")
            lines.append(head)
            lines.append("")
            lines.append(seg["_protected_source"])
            lines.append("")
        with open(os.path.join(pdir, f"part_{i:02d}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    return total


def write_summary(workdir, title, pages, segments, included, skipped, verbatim,
                  batches, glossary_candidates, col_warnings, lang_in, lang_out):
    n_protected = sum(len(s.get("_formula_map", {})) for s in segments)
    lines = []
    lines.append("# 脚手架摘要 (翻译前必读)")
    lines.append("")
    lines.append(f"- 材料: 《{title}》 | 页数 {len(pages)} | 方向 {lang_in} → {lang_out}")
    lines.append(f"- 段总数 {len(segments)} = 计划翻译 {len(included)} + 原样保留(公式等) {len(verbatim)} + 跳过 {len(skipped)}")
    lines.append(f"- 批次 {len(batches)} 个 (prompts/part_NN.md); 受保护跨度 {n_protected} 个")
    if len(batches) > 38:
        lines.append(f"- ⚠ 批次 {len(batches)} 超过翻译预算 (38 次请求): 建议重跑加 "
                     f"--max-batches 38 或 --batch-chars 3200 加大每批容量; 超出批次列入 skipped")
    if glossary_candidates:
        lines.append(f"- 术语候选 {len(glossary_candidates)} 个 (glossary_candidates.json)")
    if col_warnings:
        lines.append(f"- 双栏页: {col_warnings} (已按列切分, 核对原文时注意列序)")
    lines.append("")
    lines.append("## 下一步 (按 SKILL.md 阶段 2–3 执行)")
    lines.append("")
    lines.append("1. 读 glossary_candidates.json → 写 glossary.json 锁定译名, 然后用 --glossary 重跑本脚本;")
    lines.append("   关键/易混术语在 glossary.json 里补 `note` (译法依据) 与可选 `context` (原文语境句),")
    lines.append("   两者会随该术语一起写进对应批次提示词, 并汇总进 result.json 的 translation_notes。")
    lines.append("2. 逐批读 prompts/part_NN.md, 下一轮回复输出译文 JSON 存到 translations/batch_NN.json;")
    lines.append("   保存本批的同一轮顺手读 part_NN+1.md 省往返。")
    lines.append("3. 预算将尽 (<8 次请求或 <120 秒): 停译, 直接进入合并/回填/核验。")
    lines.append("")
    if skipped:
        lines.append("## 跳过段 (翻译时不用管, result.json 中如实列出)")
        lines.append("")
        reasons = {}
        for s in skipped:
            reasons.setdefault(s.get("skip_reason", "未说明"), []).append(s["id"])
        for reason, ids in reasons.items():
            lines.append(f"- {reason}: {len(ids)} 段 (如 {ids[:3]}{'…' if len(ids) > 3 else ''})")
        lines.append("")
    with open(os.path.join(workdir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description="文献翻译脚手架")
    ap.add_argument("material")
    ap.add_argument("workdir")
    ap.add_argument("--lang-in", default="en")
    ap.add_argument("--lang-out", default="zh")
    ap.add_argument("--only", default=None, help="范围正则: 匹配段所属章节 (zone) 或 kind")
    ap.add_argument("--max-batches", type=int, default=None)
    ap.add_argument("--batch-chars", type=int, default=DEFAULT_BATCH_CHARS)
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--title", default=None)
    ap.add_argument("--ocr", action="store_true",
                    help="扫描件路径: pdftoppm + tesseract 逐页 OCR (平台 pdf-render-tool + ocr-tool)")
    ap.add_argument("--referent", default=None,
                    help="指代关系表 referent_map.json (Agent 在阶段 2 锁定, 嵌入批次提示词)")
    ap.add_argument("--priority-first", action="store_true",
                    help="预算受限时按优先级(标题/摘要/结论/图注优先)而非阅读顺序打包批次")
    ap.add_argument("--out-prefix", default="")
    args = ap.parse_args(argv)

    workdir = os.path.abspath(args.workdir)
    os.makedirs(workdir, exist_ok=True)
    try:
        text = extract_text(args.material, workdir, ocr=args.ocr)
    except RuntimeError as e:
        log("ERROR: %s" % e)
        return 2
    pages = split_pages(text)
    title = args.title or os.path.splitext(os.path.basename(args.material))[0]

    only_re = re.compile(args.only, re.I) if args.only else None
    glossary = load_glossary(args.glossary) if args.glossary else None
    referent = load_referent_map(args.referent) if args.referent else None

    segments, col_warnings = build_segments(pages, args.lang_in)
    assign_zones(segments)
    for seg in segments:
        if not seg["verbatim"]:
            protect_segment(seg)
    included, skipped, verbatim, batches = filter_segments(
        segments, only_re, args.max_batches, args.batch_chars,
        priority_first=args.priority_first)

    with open(os.path.join(workdir, "pages.txt"), "w", encoding="utf-8") as f:
        f.write(PAGE_SEP.join(pages))

    glossary_candidates = None
    if not glossary:
        glossary_candidates = build_glossary_candidates(segments)
        with open(os.path.join(workdir, "glossary_candidates.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"candidates": glossary_candidates,
                       "hint": "为每个候选词给出一个译名, 写入 glossary.json (见 assets/glossary_template.json)"},
                      f, ensure_ascii=False, indent=2)
        referent_candidates = build_referent_candidates(segments)
        with open(os.path.join(workdir, "referent_candidates.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"candidates": referent_candidates,
                       "hint": "为每个指代项解析先行词并锁定译名, 写入 referent_map.json "
                               "(格式: {\"refers\":[{\"anaphor\":…,\"antecedent\":…,"
                               "\"translation\":…,\"status\":\"locked|needs_review\",\"note\":…}]})"},
                      f, ensure_ascii=False, indent=2)

    scaffold = {
        "title": title,
        "material": os.path.abspath(args.material),
        "pages": len(pages),
        "lang_in": args.lang_in,
        "lang_out": args.lang_out,
        "extraction": "ocr" if args.ocr else
                      ("text" if not str(args.material).lower().endswith(".pdf")
                       else "pdftotext"),
        "scope": args.only,
        "column_warning_pages": col_warnings,
        "segments": segments,
        "included_ids": [s["id"] for s in included],
        "skipped": [{"id": s["id"], "page": s["page"], "kind": s["kind"],
                     "reason": s.get("skip_reason", "未说明")} for s in skipped],
        "verbatim_ids": [s["id"] for s in verbatim],
        "batches": [{"index": i + 1, "segments": [s["id"] for s in b],
                     "chars": sum(len(s["_protected_source"] or "") for s in b)}
                    for i, b in enumerate(batches)],
        "glossary": glossary,
        "referent": referent,
    }
    with open(os.path.join(workdir, "scaffold.json"), "w", encoding="utf-8") as f:
        json.dump(scaffold, f, ensure_ascii=False, indent=2)

    n = write_prompts(workdir, batches, glossary, referent,
                      args.lang_in, args.lang_out, title)
    write_summary(workdir, title, pages, segments, included, skipped, verbatim,
                  batches, glossary_candidates, col_warnings, args.lang_in, args.lang_out)

    print("scaffold: %d 页 / %d 段 (计划 %d, 保留 %d, 跳过 %d) / %d 批 / %s"
          % (len(pages), len(segments), len(included), len(verbatim),
             len(skipped), n, os.path.join(workdir, "summary.md")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
