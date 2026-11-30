#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_translation.py — 译文机器核验 (完整性/占位符/术语/数字/文献编号).

用法:
  python3 verify_translation.py <bilingual_restored.json> <verification.json>
      --glossary <glossary.json>

对回填后的双语结果做机器可判定的检查:

  failed (必须修复):
    - missing_translation  计划内段目标为空 (漏段)
    - leftover_placeholder 译文里出现模型自造的 {vN} (未在映射中)
    - forbidden_variant    术语出现禁用译名
    - missing_citation     原文 [12]/[1,2] 类文献编号在译文中丢失
    - missing_number       原文数字在译文中缺失 (段状态为 uncertain 时降为 needs_review)

  needs_review (如实保留, 写入 uncertainty):
    - term_translation_not_found  锁定译名未出现在译文
    - term_partial_coverage       锁定译名出现次数少于原文术语次数
    - unit_missing / greek_missing / math_missing
    - negation_mismatch           否定词数量变化
    - uncertain_marker            译文含 〔待核〕标记

退出码: 0 无 failed; 1 存在 failed 项 (先修复再组装 result.json)。
仅依赖 Python 标准库。
"""
import argparse
import json
import re
import sys

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
CITE_BRACKET_RE = re.compile(r"\[\d+(?:\s*[,-\u2013]\s*\d+)*\]")
UNIT_RE = re.compile(
    r"(?<=\d)[ ]?(?:%|‰|°C|℃|°F|°|K\b|nm|µm|μm|mm|cm|m\b|km|kg|g\b|mg|μg|mol|mmol|"
    r"eV|keV|MeV|GeV|kJ|J\b|V\b|A\b|W\b|Hz|kHz|MHz|GHz|THz|s\b|ms|min|h\b|"
    r"GB|MB|TB|PB|bps|Mbps|Gbps|Pa|kPa|MPa|GPa|bar|L\b|mL|mM|μM|µM|M\b|N\b)")
GREEK_RE = re.compile(r"[αβγδεζηθλμνξπρστφχψωΓΔΘΛΞΠΣΦΨΩ]")
MATH_ALNUM_RE = re.compile(r"[\U0001D400-\U0001D7FF]+")

# 单位的中文等价表达: 英→中翻译把 m/s 等译成 米/秒 属正常, 不算缺失。
UNIT_ZH = {
    "nm": ("纳米",), "µm": ("μm", "微米"), "μm": ("µm", "微米"),
    "mm": ("毫米",), "cm": ("厘米",), "m": ("米",), "km": ("千米", "公里"),
    "kg": ("千克", "公斤"), "g": ("克",), "mg": ("毫克",),
    "mol": ("摩尔",), "mmol": ("毫摩尔",),
    "eV": ("电子伏", "电子伏特"), "keV": ("千电子伏", "千电子伏特"),
    "MeV": ("兆电子伏", "兆电子伏特"), "GeV": ("吉电子伏", "吉电子伏特"),
    "kJ": ("千焦", "千焦耳"), "J": ("焦", "焦耳"),
    "V": ("伏", "伏特"), "A": ("安", "安培"), "W": ("瓦", "瓦特"),
    "Hz": ("赫兹",), "kHz": ("千赫", "千赫兹"), "MHz": ("兆赫", "兆赫兹"),
    "GHz": ("吉赫", "吉赫兹"), "THz": ("太赫", "太赫兹"),
    "s": ("秒",), "ms": ("毫秒",), "min": ("分钟", "分"), "h": ("小时",),
    "GB": ("吉字节",), "MB": ("兆字节",), "TB": ("太字节",), "PB": ("拍字节",),
    "bps": ("比特每秒",), "Mbps": ("兆比特每秒",), "Gbps": ("吉比特每秒",),
    "Pa": ("帕", "帕斯卡"), "kPa": ("千帕",), "MPa": ("兆帕",), "GPa": ("吉帕",),
    "bar": ("巴",), "L": ("升",), "mL": ("毫升",),
    "mM": ("毫摩尔每升", "毫摩尔/升", "毫摩"),
    "μM": ("微摩尔每升", "微摩尔/升", "微摩"),
    "µM": ("微摩尔每升", "微摩尔/升", "微摩"),
    "M": ("摩尔每升", "摩尔/升", "摩"), "N": ("牛", "牛顿"),
    "K": ("开", "开尔文"), "°C": ("℃", "摄氏度", "度"),
    "℃": ("°C", "摄氏度", "度"), "°F": ("华氏度",), "°": ("度",),
}

NEG_EN = re.compile(
    r"\b(not|no\b(?!\.)|none|nothing|never|without|cannot|can not|neither|nor|"
    r"unless|except|exclude[sd]?|absent|absence|lack[s]?|fail(?:s|ed|ure)?|"
    r"prevent[s]?|prohibit[s]?|avoid|deny|denied|refute|contradict)\b", re.I)
NEG_ZH = re.compile(r"(不|未|无|非|没有|无法|不能|禁止|从不|从未|缺乏|缺失|失败|"
                    r"排除|避免|否认|反驳|拒绝|缺席)")

# 限定/让步/因果关系标记 (数量级提示, 不判定语义)
# 注意: 不收 "while" (时间义误报) 与 "if" (数学语境译作"当…时"不含"如果"),
# since 后接数字视为时间义 (since 2018) 不计数。
SCOPE_EN = re.compile(
    r"\b(?:only|except|unless|at least|at most|up to|no more than|"
    r"although|though|despite|however|therefore|thus|hence|because|"
    r"since(?!\s*\d)|whereas|instead|rather than|when|whenever)\b", re.I)
SCOPE_ZH = re.compile(r"(仅|只有|除非|若|如果|至少|至多|不超过|尽管|虽然|然而|因此|所以|"
                      r"由于|因为|而|相反|而非|而不是|则|当|同时)")


def norm_num(s):
    return re.sub(r"[\s,]", "", s)


def norm_cite(s):
    return re.sub(r"\s+", "", s)


def norm_text(s):
    return re.sub(r"[\s\u3000]+", "", s or "").lower()


ASCII_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def extract_checkable_numbers(text):
    """数字检查候选: 排除词内数字 (CO2/H2O/S4/ResNet-18 等标识符内数字
    翻译后字形可能变化, 不强制逐字保留; 独立数字仍必须一致)。"""
    out = []
    for m in NUMBER_RE.finditer(text or ""):
        s, e = m.span()
        if s > 0 and text[s - 1] in ASCII_LETTERS:
            continue
        if e < len(text) and text[e] in ASCII_LETTERS:
            continue
        out.append(m.group(0))
    return out


def letter_ratio(text):
    text = text or ""
    if not text:
        return 0.0
    return sum(1 for c in text if c.isalpha()) / len(text)


def math_heavy(src, threshold=0.55):
    """公式/符号/数字密集段 (字母占比低于阈值): 机器难以可靠判定
    '未翻译/译错语言/照抄', 豁免这些检查, 避免把正常技术译文标成问题。"""
    return letter_ratio(src) < threshold


def similarity(a, b):
    na, nb = norm_text(a), norm_text(b)
    if not na or not nb:
        return 0.0
    shorter = min(len(na), len(nb))
    if shorter == 0:
        return 0.0
    same = sum(1 for x, y in zip(na, nb) if x == y)
    return same / max(len(na), len(nb))


def han_fraction(text):
    text = text or ""
    if not text:
        return 0.0
    return sum(1 for c in text if "\u4e00" <= c <= "\u9fff") / len(text)


def term_source_count(term, text):
    if re.search(r"[\u4e00-\u9fff]", term):
        return text.count(term)
    return len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",
                          text, re.I))


def referent_source_count(anaphor, text):
    """指代项在原文中的出现次数。单词 (代词/单名词) 用词边界, 短语用子串。"""
    a = (anaphor or "").lower()
    if not a:
        return 0
    if re.fullmatch(r"[a-z]+", a):
        return len(re.findall(r"\b" + re.escape(a) + r"\b", text.lower()))
    return text.lower().count(a)


def verify(data, glossary, referent=None):
    segments = data.get("segments", [])
    skipped_ids = {x["id"] for x in data.get("skipped", [])}
    meta = data.get("meta", {})
    lang_in = (meta.get("lang_in") or "en").lower()
    lang_out = (meta.get("lang_out") or "zh").lower()
    issues, failed, review = [], [], []

    def add(kind, seg_id, page, severity, detail):
        it = {"type": kind, "segment": seg_id, "page": page, "detail": detail[:300]}
        issues.append(it)
        (failed if severity == "failed" else review).append(it)

    prev_targets = []
    for idx, seg in enumerate(segments):
        seg_id, page = seg.get("id"), seg.get("page")
        if seg.get("verbatim"):
            continue
        if seg_id in skipped_ids:
            continue
        src = seg.get("source", "") or ""
        tgt = seg.get("target", "") or ""
        status = seg.get("status", "")
        if not tgt.strip():
            add("missing_translation", seg_id, page, "failed",
                "计划内段无译文 (漏段)")
            continue
        # 模型自造占位符
        leftovers = seg.get("_restore_leftovers")
        if leftovers:
            add("leftover_placeholder", seg_id, page, "failed",
                "译文含未注册占位符: %s" % ", ".join(leftovers[:6]))
        # 未翻译/照抄原文 (只查正文/标题; 表行/图注天然大量保留数字与专名;
        # 公式数字密集段机器难判, 豁免)
        sim = similarity(src, tgt)
        if seg.get("kind") in ("para", "heading") and len(src) > 40 \
                and not math_heavy(src):
            if norm_text(src) == norm_text(tgt):
                add("not_translated", seg_id, page, "failed",
                    "译文与原文完全相同 (模型未翻译)")
            elif sim > 0.85:
                add("near_copy", seg_id, page, "needs_review",
                    "译文与原文相似度 %.2f, 疑似未完整翻译" % sim)
        # 目标语言检查 (公式密集段豁免: 数学符号多时汉字占比天然低)
        if not math_heavy(src):
            hf = han_fraction(tgt)
            if lang_out == "zh" and len(tgt) > 20 and hf < 0.2 and src and \
                    not re.search(r"[\u4e00-\u9fff]", src):
                add("wrong_language", seg_id, page, "needs_review",
                    "目标语言应为中文, 但译文中汉字占比 %.2f" % hf)
            if lang_out == "en" and len(tgt) > 20 and hf > 0.3:
                add("wrong_language", seg_id, page, "needs_review",
                    "目标语言应为英文, 但译文中汉字占比 %.2f" % hf)
        # 连续重复译文
        nt = norm_text(tgt)
        prev_targets.append(nt)
        if len(prev_targets) > 3 and nt and \
                len(set(prev_targets[-4:])) == 1:
            add("repeated_target", seg_id, page, "needs_review",
                "连续 4 段译文完全相同, 疑似模型停滞")
        # 限定/让步/因果标记
        if re.search(r"[\u4e00-\u9fff]", src):
            sn, tn = len(SCOPE_ZH.findall(src)), len(SCOPE_EN.findall(tgt))
        else:
            sn, tn = len(SCOPE_EN.findall(src)), len(SCOPE_ZH.findall(tgt))
        if sn > 0 and tn == 0:
            add("scope_marker_missing", seg_id, page, "needs_review",
                "原文含限定/让步/因果标记 (%d 处), 译文未见对应表达" % sn)
        # 数字 (词内数字如 CO2/H2O 不强制逐字保留)
        src_nums = set(extract_checkable_numbers(src))
        tgt_nums = {norm_num(n) for n in extract_checkable_numbers(tgt)}
        missing_nums = [n for n in src_nums if norm_num(n) not in tgt_nums]
        if missing_nums:
            sev = "needs_review" if status == "uncertain" else "failed"
            add("missing_number", seg_id, page, sev,
                "原文数字在译文中缺失: %s" % missing_nums[:12])
        # 文献编号
        for c in CITE_BRACKET_RE.findall(src):
            if norm_cite(c) not in {norm_cite(x) for x in CITE_BRACKET_RE.findall(tgt)}:
                add("missing_citation", seg_id, page, "failed",
                    "文献编号 %s 在译文中缺失" % c)
        # 单位 (含中文等价表达: m→米 不算缺失)
        for u in set(UNIT_RE.findall(src)):
            u = u.strip()
            if not u:
                continue
            if u in tgt or any(z in tgt for z in UNIT_ZH.get(u, ())):
                continue
            add("unit_missing", seg_id, page, "needs_review",
                "单位 %s 未在译文出现 (也未见其中文等价)" % u)
        # 希腊字母 / 数学字母
        for g in set(GREEK_RE.findall(src)):
            if tgt.count(g) < src.count(g):
                add("greek_missing", seg_id, page, "needs_review",
                    "希腊字母 %s 出现次数减少" % g)
        for m in set(MATH_ALNUM_RE.findall(src)):
            if m not in tgt:
                add("math_missing", seg_id, page, "needs_review",
                    "数学字母符号 %s 未在译文出现" % m)
        # 否定词 (语言相关, 仅提示)
        if re.search(r"[\u4e00-\u9fff]", src):
            sn, tn = len(NEG_ZH.findall(src)), len(NEG_EN.findall(tgt))
        else:
            sn, tn = len(NEG_EN.findall(src)), len(NEG_ZH.findall(tgt))
        if sn > 0 and tn == 0:
            add("negation_mismatch", seg_id, page, "needs_review",
                "原文含否定/限定表达 (%d 处), 译文未见对应表达" % sn)
        # 待核标记
        n_unc = len(re.findall(r"〔待核", tgt))
        if n_unc:
            add("uncertain_marker", seg_id, page, "needs_review",
                "译文含 %d 处 〔待核〕 标记" % n_unc)

    # 术语核验 (只在计划内段上统计)
    term_issues = []
    for t in (glossary or {}).get("terms", []):
        term, translation = t.get("term", ""), t.get("translation", "")
        if not term or not translation or t.get("status") != "locked":
            continue
        src_cnt = tgt_cnt = 0
        for seg in segments:
            if seg.get("verbatim") or seg["id"] in skipped_ids:
                continue
            if not (seg.get("target") or "").strip():
                continue
            src_cnt += term_source_count(term, seg.get("source", "") or "")
            tgt_cnt += (seg.get("target", "") or "").count(translation)
        if src_cnt > 0 and tgt_cnt == 0:
            term_issues.append({"term": term, "translation": translation,
                                "issue": "term_translation_not_found",
                                "source_count": src_cnt})
            add("term_translation_not_found", "glossary", None, "needs_review",
                "%s 出现 %d 次, 锁定译名「%s」在译文中 0 次" % (term, src_cnt, translation))
        elif src_cnt > tgt_cnt:
            add("term_partial_coverage", "glossary", None, "needs_review",
                "%s 出现 %d 次, 锁定译名「%s」出现 %d 次" % (term, src_cnt, translation, tgt_cnt))
        for fv in t.get("forbidden_variants", []) or []:
            if not fv:
                continue
            zh_fv = bool(re.search(r"[\u4e00-\u9fff]", fv))
            hits = 0
            for seg in segments:
                if seg.get("verbatim"):
                    continue
                tgt = seg.get("target", "") or ""
                # 先扣除所有锁定译名本身, 避免禁用译名是锁定译名子串的误报
                # (注意 ⊂ 注意力); 再按语种匹配。
                remainder = tgt
                for t2 in (glossary or {}).get("terms", []):
                    tr2 = t2.get("translation")
                    if tr2:
                        remainder = remainder.replace(tr2, "")
                if zh_fv:
                    if len(fv) < 2:
                        continue
                    hits += remainder.count(fv)
                else:
                    hits += len(re.findall(
                        r"(?<![A-Za-z0-9])" + re.escape(fv) + r"(?![A-Za-z0-9])",
                        remainder, re.I))
            if hits:
                # 英文禁用译名可词边界判定 → failed; 中文子串无词边界,
                # 机器置信度低 → 降级 needs_review 交人工复核, 不强制改写。
                sev = "needs_review" if zh_fv else "failed"
                add("forbidden_variant", "glossary", None, sev,
                    "术语 %s 出现禁用译名「%s」%d 次%s" % (
                        term, fv, hits,
                        " (中文子串匹配, 需人工复核)" if zh_fv else ""))

    # 指代核验 (只在计划内段上统计; 与术语核验同口径)
    for r in (referent or {}).get("refers", []):
        anaphor, translation = r.get("anaphor", ""), r.get("translation", "")
        if not anaphor or not translation or r.get("status") != "locked":
            continue
        src_cnt = tgt_cnt = 0
        for seg in segments:
            if seg.get("verbatim") or seg["id"] in skipped_ids:
                continue
            if not (seg.get("target") or "").strip():
                continue
            src_cnt += referent_source_count(anaphor, seg.get("source", "") or "")
            tgt_cnt += (seg.get("target", "") or "").count(translation)
        if src_cnt > 0 and tgt_cnt == 0:
            add("referent_not_found", "glossary", None, "needs_review",
                "指代项 %s 出现 %d 次, 锁定译名「%s」在译文中 0 次"
                % (anaphor, src_cnt, translation))
        elif src_cnt > tgt_cnt:
            add("referent_partial_coverage", "glossary", None, "needs_review",
                "指代项 %s 出现 %d 次, 锁定译名「%s」出现 %d 次"
                % (anaphor, src_cnt, translation, tgt_cnt))

    n_translated = sum(1 for s in segments
                       if not s.get("verbatim") and s["id"] not in skipped_ids
                       and (s.get("target") or "").strip())
    n_in_scope = sum(1 for s in segments
                     if not s.get("verbatim") and s["id"] not in skipped_ids)
    summary = {
        "segments_in_scope": n_in_scope,
        "segments_translated": n_translated,
        "segments_skipped": len(skipped_ids),
        "failed_count": len(failed),
        "needs_review_count": len(review),
        "uncertain_markers": sum(1 for x in review if x["type"] == "uncertain_marker"),
    }
    return {"summary": summary, "failed": failed, "needs_review": review,
            "issues": issues}, (1 if failed else 0)


def main(argv=None):
    ap = argparse.ArgumentParser(description="译文机器核验")
    ap.add_argument("bilingual")
    ap.add_argument("out")
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--referent", default=None)
    args = ap.parse_args(argv)

    with open(args.bilingual, encoding="utf-8") as f:
        data = json.load(f)
    glossary = None
    if args.glossary:
        with open(args.glossary, encoding="utf-8") as f:
            glossary = json.load(f)
    referent = None
    if args.referent:
        with open(args.referent, encoding="utf-8") as f:
            referent = json.load(f)
    report, code = verify(data, glossary, referent)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    s = report["summary"]
    print("verify: 计划内 %d 段, 已译 %d; failed=%d needs_review=%d -> %s"
          % (s["segments_in_scope"], s["segments_translated"],
             s["failed_count"], s["needs_review_count"], args.out))
    if report["failed"]:
        for x in report["failed"][:15]:
            print("  FAILED  %s %s: %s" % (x["segment"], x["type"], x["detail"]))
    return code


if __name__ == "__main__":
    sys.exit(main())
