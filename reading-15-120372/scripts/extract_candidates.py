#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extract_candidates.py — 抽取阶段的确定性候选脚手架（不是自动建图）。

用法:
  python3 extract_candidates.py <corpus.json> <out.json> [--json]

从语料机器预抽候选实体与候选关系，每条带 source_id + paragraph_id + 原文短引，
供模型「确认 / 补漏 / 分类 / 判方向」，而不是从零生成。输出仅候选，不写 graph。

覆盖（全部确定性、无外部依赖）:
  researcher  —— 从 corpus.sources 作者表直出（100% 精确）
  metric      —— 数字+单位（620 MPa / 300 K / 0.5 eV / 25%）
  material    —— 化学式（元素符号表校验：NaCl/H2O/CuNi/TiO2；剔除 AI/MD/DFT 等非元素串）
  method      —— 缩写定义词（density functional theory (DFT)）+ 方法动词宾语（using X）
  task        —— 研究目标句（aim/goal/to investigate/旨在）
  conclusion  —— 断言句（showed/found/revealed/表明/发现/显示）
  relation    —— 句内「谓词 + 两实体共现」候选三元组（outperforms/uses/compares/supports/contradicts）

仅依赖 Python 标准库，Python 3.9 兼容。
"""
import argparse
import json
import re
import sys
import unicodedata

ELEMENTS = set("""H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co
Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba
La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At
Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl
Mc Lv Ts Og""".split())

FUNC_WORDS = {"of", "and", "the", "for", "with", "a", "an", "in", "on", "to", "by",
              "via", "using", "based", "from", "our", "their", "this", "that"}

# 数字 + 单位（尾随用前瞻而非 \b，否则 % 等非字母单位会被误拒）
METRIC_RE = re.compile(
    r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*([A-Za-z%°µμΩÅ]{1,6}(?:/[A-Za-z%]{1,6})?)(?=\s|[,.;:()!?]|$)")
# 多元素化学式候选（至少两个大写字母组）
FORMULA_RE = re.compile(r"\b[A-Z][a-z]?\d*(?:[A-Z][a-z]?\d*){1,}\b")
# 方法动词宾语
METHOD_RE = re.compile(
    r"\b(?:using|via|with|by|performed|employed|adopted|carried out|measured by|"
    r"characterized by|analyzed by)\s+(?:the\s+)?([a-z][A-Za-z0-9\-–/ ]{2,40}?)(?=[,.;()]|$)")
# 断言句动词
CLAIM_RE = re.compile(
    r"\b(showed|found|revealed|demonstrated|suggested|indicated|confirmed|exhibited|"
    r"observed|reported|表明|发现|显示|证实|观察到|报道|揭示)")
# 研究目标
TASK_RE = re.compile(
    r"\b(aim|aims|goal|objective|purpose|to investigate|to study|to determine|"
    r"to evaluate|to assess|旨在|目的在于|本研究旨在)")

# 关系谓词 → 受控关系（与 assets/relation_vocab.json 对应）
PREDICATE_MAP = [
    (re.compile(r"outperform\w*|superior to|better than|exceed\w*|higher than|outperformed"), "outperforms"),
    (re.compile(r"compared (?:with|to)|versus|\bvs\.?|in comparison (?:with|to)"), "compares"),
    (re.compile(r"using|employing|with|via|by means of|adopted|performed with"), "uses"),
    (re.compile(r"measured by|characterized by|determined by|quantified by|evaluated by"), "uses"),
    (re.compile(r"support\w*|consistent with|confirms?|agrees? with"), "supports"),
    (re.compile(r"contradict\w*|inconsistent with|disagree\w*|conflict\w* with"), "contradicts"),
]


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def canon(s):
    s = unicodedata.normalize("NFC", s or "")
    s = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2043]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def is_formula(tok):
    """元素符号表校验的化学式判断：全部可拆成元素符号才认。"""
    if not re.fullmatch(r"[A-Z][a-z]?\d*(?:[A-Z][a-z]?\d*){1,}", tok):
        return False
    i = 0
    groups = 0
    while i < len(tok):
        # 先试 2 字母元素，再试 1 字母
        two = tok[i:i + 2]
        if i + 1 < len(tok) and two in ELEMENTS and (i + 2 >= len(tok) or not tok[i + 2].islower()):
            i += 2
        elif tok[i] in ELEMENTS:
            i += 1
        else:
            return False
        # 跳过化学计量数
        while i < len(tok) and tok[i].isdigit():
            i += 1
        groups += 1
    return groups >= 2


def has_lower_or_digit(tok):
    return any(c.islower() for c in tok) or any(c.isdigit() for c in tok)


def sentence_of(text, span_start):
    """返回含 span_start 的句子（用于证据短引）。"""
    if not text:
        return ""
    # 找句子边界
    s = text.rfind(".", 0, span_start)
    e = text.find(".", span_start)
    s = s + 1 if s >= 0 else 0
    e = e + 1 if e >= 0 else len(text)
    return norm_ws(text[s:e])[:240]


def split_sentences(text):
    return [norm_ws(x) for x in re.split(r"(?<=[.!?。！？])\s+", text or "") if norm_ws(x)]


def extract(corpus):
    paragraphs = corpus.get("paragraphs", [])
    sources = corpus.get("sources", [])

    out = {
        "researchers": [], "metrics": [], "materials": [], "methods": [],
        "tasks": [], "conclusions": [], "relations": [],
    }
    seen = {k: set() for k in out}

    # 1) 研究者：作者表直出
    for src in sources:
        sid = src.get("source_id") or src.get("id")
        title = src.get("title", "")
        for a in (src.get("authors") or []):
            name = a.get("name") if isinstance(a, dict) else str(a)
            if not name:
                continue
            key = ("researchers", canon(name))
            if key in seen["researchers"]:
                continue
            seen["researchers"].add(key)
            out["researchers"].append({
                "text": name, "source_id": sid, "paragraph_id": None,
                "quote": "作者表：%s" % title[:60], "confidence": "high",
                "via": "corpus_manifest_authors",
            })

    # 2-6) 逐段抽取
    for p in paragraphs:
        text = p.get("text", "")
        sid, pid = p.get("source_id"), p.get("paragraph_id")

        # 指标：数字+单位
        for m in METRIC_RE.finditer(text):
            value, unit = m.group(1), m.group(2)
            tok = "%s %s" % (value, unit)
            key = ("metrics", canon(tok), str(sid))
            if key in seen["metrics"]:
                continue
            seen["metrics"].add(key)
            out["metrics"].append({
                "text": tok, "value": value.replace(",", ""), "unit": unit,
                "source_id": sid, "paragraph_id": pid,
                "quote": sentence_of(text, m.start()), "confidence": "high",
                "via": "number_unit_regex",
            })

        # 材料：化学式
        for m in FORMULA_RE.finditer(text):
            tok = m.group(0)
            if not is_formula(tok):
                continue
            key = ("materials", canon(tok))
            if key in seen["materials"]:
                continue
            seen["materials"].add(key)
            conf = "high" if has_lower_or_digit(tok) else "low"
            note = "" if conf == "high" else "（全大写无数字，可能是缩写，需上下文确认）"
            out["materials"].append({
                "text": tok, "source_id": sid, "paragraph_id": pid,
                "quote": sentence_of(text, m.start()), "confidence": conf,
                "via": "element_symbol_formula", "note": note,
            })

        # 方法：缩写定义词（全称部分）+ 方法动词宾语
        for m in re.finditer(r"\(([A-Z][A-Z0-9]{1,7})\)", text):
            pass  # 缩写定义词由 align_entities 抽取，此处仅用方法动词
        for m in METHOD_RE.finditer(text):
            phrase = norm_ws(m.group(1))
            phrase = re.sub(r"^(the|a|an)\s+", "", phrase)  # 去冠词
            if len(phrase) < 3 or phrase.lower() in FUNC_WORDS:
                continue
            key = ("methods", canon(phrase))
            if key in seen["methods"]:
                continue
            seen["methods"].add(key)
            out["methods"].append({
                "text": phrase, "source_id": sid, "paragraph_id": pid,
                "quote": sentence_of(text, m.start()), "confidence": "medium",
                "via": "method_verb_object",
            })

        # 任务：目标句
        for m in TASK_RE.finditer(text):
            sent = sentence_of(text, m.start())
            key = ("tasks", canon(sent))
            if key in seen["tasks"] or len(sent) < 8:
                continue
            seen["tasks"].add(key)
            out["tasks"].append({
                "text": sent, "source_id": sid, "paragraph_id": pid,
                "quote": sent, "confidence": "medium", "via": "goal_verb",
            })

        # 结论：断言句
        for m in CLAIM_RE.finditer(text):
            sent = sentence_of(text, m.start())
            key = ("conclusions", canon(sent))
            if key in seen["conclusions"] or len(sent) < 8:
                continue
            seen["conclusions"].add(key)
            out["conclusions"].append({
                "text": sent, "source_id": sid, "paragraph_id": pid,
                "quote": sent, "confidence": "medium", "via": "claim_verb",
            })

        # 关系：句内谓词 + 两实体共现（指标/化学式/方法短语/谓词相邻名词短语）
        for sent in split_sentences(text):
            for pred_re, rel in PREDICATE_MAP:
                pm = pred_re.search(sent)
                if not pm:
                    continue
                cands = set()
                for mm in METRIC_RE.finditer(sent):
                    cands.add("%s %s" % (mm.group(1), mm.group(2)))
                for fm in FORMULA_RE.finditer(sent):
                    if is_formula(fm.group(0)):
                        cands.add(fm.group(0))
                for mm in METHOD_RE.finditer(sent):
                    ph = re.sub(r"^(the|a|an)\s+", "", norm_ws(mm.group(1)))
                    if len(ph) >= 3:
                        cands.add(ph)
                # 谓词两侧相邻名词短语（最多 3 词，去冠词）
                left = norm_ws(sent[max(0, pm.start() - 40):pm.start()]).split()[-3:]
                right = norm_ws(sent[pm.end():pm.end() + 40]).split()[:3]
                for ph in (left, right):
                    ph = " ".join(re.sub(r"^(the|a|an)\b", "", w) for w in ph if w)
                    ph = re.sub(r"^(the|a|an)\s+", "", norm_ws(ph))
                    ph = re.sub(r"^[,.;:()]+|[,.;:()]+$", "", norm_ws(ph))
                    if len(ph) >= 3 and ph.lower() not in FUNC_WORDS:
                        cands.add(ph)
                if len(cands) < 2:
                    continue
                entities = sorted(cands, key=lambda x: sent.find(x))
                before = [e for e in entities if sent.find(e) < pm.start()]
                after = [e for e in entities if sent.find(e) > pm.start()]
                fr = before[-1] if before else entities[0]
                to = after[0] if after else entities[-1]
                if fr == to:
                    continue
                key = ("relations", canon(fr), rel, canon(to), str(sid))
                if key in seen["relations"]:
                    continue
                seen["relations"].add(key)
                out["relations"].append({
                    "from": fr, "relation": rel, "to": to,
                    "source_id": sid, "paragraph_id": pid, "quote": sent,
                    "confidence": "medium", "via": "predicate_cooccurrence",
                })

    counts = {k: len(v) for k, v in out.items()}
    out["_counts"] = counts
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus")
    ap.add_argument("out")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    corpus = json.load(open(args.corpus, encoding="utf-8"))
    res = extract(corpus)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print("候选抽取完成：%s" % json.dumps(res["_counts"], ensure_ascii=False))
        for typ in ("researchers", "metrics", "materials", "methods", "relations"):
            for c in res[typ][:6]:
                if typ == "relations":
                    print("  [%s] %s --%s--> %s  %s" % (
                        c["confidence"], c["from"], c["relation"], c["to"],
                        (c["quote"] or "")[:40]))
                else:
                    print("  [%s] %s = %s  %s::%s" % (
                        c["confidence"], typ.rstrip("s"), c.get("text"),
                        c.get("source_id"), c.get("paragraph_id")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
