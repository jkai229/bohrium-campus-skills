#!/usr/bin/env python3
"""
protect_formulas.py — Formula / special-symbol protection for translation.

Distilled from PDFMathTranslate's core method: before translating a paragraph,
wrap math formulas, inline math, Greek letters and protected symbols in
placeholder tokens ({v0}, {v1}, ...). The translation model sees the tokens and
translates around them; afterwards the tokens are replaced with the original
text. This guarantees formulas and special characters survive translation
verbatim ("关系准" / formula fidelity).

Two functions are exposed:
  protect(text)  -> (protected_text, mapping)
  restore(text, mapping) -> original-bearing text

Also provides a CLI to round-trip a bilingual.json (protect source, then restore
into the target after the harness model translates).

Usage
-----
    # protect the source text of every segment
    python3 protect_formulas.py protect bilingual.json protected.json
    # after translation, restore placeholders in the target
    python3 protect_formulas.py restore protected.json bilingual.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# ----------------------------------------------------------------------------
# Protection rules (adapted from PDFMathTranslate's defaults)
# ----------------------------------------------------------------------------
# LaTeX display / inline math
LATEX_DISPLAY_RE = re.compile(r"\$\$(.+?)\$\$|\$(.+?)\$|\\\[(.+?)\\\]", re.S)
# Standalone symbols (Greek, units, operators) — kept verbatim
SYMBOL_RE = re.compile(
    r"(?:[+*/=<>≤≥≠≈±×÷√∑∫∂∇∞°′″ÅÅµμΩ−⋅·"
    r"⊤⊥⊗⊕⊙∈∉⊆⊂⊇⊃→←↔⇒⇐⇔≡∼≈‖⟨⟩∅∩∪∀∃∝∧∨¬⊢⊨]|"
    r"(?<![A-Za-z0-9])-(?![A-Za-z0-9])|"   # ASCII hyphen as minus only (not intra-word)
    r"(?<=\d)[kMGTPE]?(?:eV|keV|MeV|GeV|mol|mmol|nm|µm|μm|mm|cm|kg|g|K|kJ|J|V|A|Hz|s|min|h)\b)"
)
GREEK_RE = re.compile(r"[αβγδεζηθλμνξπρστφχψωΓΔΘΛΞΠΣΦΨΩ]")
# Mathematical alphanumeric symbols (Unicode U+1D400–U+1D7FF): 𝑂, 𝑁, 𝑑, 𝑀, 𝑥 …
MATH_ALNUM_RE = re.compile(r"[\U0001D400-\U0001D7FF]+")
# Chemical formulas written with plain digits: CO2, H2O, Fe2O3, C6H12O6, Na2SO4 …
# Structure: one or more element symbols ([A-Z][a-z]?), at least one carrying a
# digit. The digit requirement keeps common words out (US/So/Of/No/AI/CI have
# no digit and stay translatable text); "CO2", "H2SO4" etc. are kept verbatim.
CHEM_FORMULA_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:[A-Z][a-z]?\d*)*[A-Z][a-z]?\d+(?:[A-Z][a-z]?\d*)*"
    r"(?![A-Za-z0-9])")

# Digit-free chemical formulas (NaCl, HCl, KOH, MgO …): protected only when the
# token parses as ≥2 real element symbols AND is not a common all-caps English
# word (US/IS/IF/CI/NO/…). Words on the blacklist are still protected in a
# chemical context (0.1 M NaCl, NaCl solution, A + B → C).
ELEMENTS = frozenset(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni "
    "Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I "
    "Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir "
    "Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md "
    "No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og".split())
ALLCAPS_WORDS = frozenset(
    "US IS IF CI IN ON NO UP BY OK OS HI PI ION IRON WIN SUN SIN CON SON BIN "
    "PIN INN CHINA BASIC AMERICA NEON XENON SILICON COPPER LION PINE NICE "
    "CASE NAME NOSE LINE SINE COIN PHONE PLANE CUBA PERU".split())
CHEM_NODIGIT_RE = re.compile(r"(?<![A-Za-z0-9])(?:[A-Z][a-z]?)+(?![A-Za-z0-9])")
CHEM_CTX_AFTER_RE = re.compile(
    r"^\s*(?:\d|[=+→↔·]|\b(?:M|mM|μM|µM|nM|mol|mmol|g|mg|kg|L|mL|%|‰|"
    r"solution|aqueous|aq\.|salt|ion|ions|electrolyte|catalyst|oxide|"
    r"hydroxide|chloride|sulfate|sulphate|concentration|gas|solid|liquid)\b)")
CHEM_CTX_BEFORE_RE = re.compile(
    r"(?:\d|\b(?:M|mM|μM|µM|nM|mol|mmol|g|mg|kg|L|mL|%|‰)\b|[=+→↔·])\s*$")


def _parse_elements(tok):
    """把 token 解析为元素符号序列; 无法完整解析返回 None。
    数字跟在元素符号后 (CO2 的 2), 被跳过。"""
    syms, i = [], 0
    n = len(tok)
    while i < n:
        if tok[i].isdigit():
            return None
        s = tok[i]
        if i + 1 < n and tok[i + 1].islower():
            s += tok[i + 1]
        syms.append(s)
        i += len(s)
        while i < n and tok[i].isdigit():
            i += 1
    return syms


def _is_chem_nodigit(tok, before, after):
    """无数字化学式判定: ≥2 个真实元素符号; 大写英文词需化学语境才保护。"""
    syms = _parse_elements(tok)
    if not syms or len(syms) < 2:
        return False
    if not all(s in ELEMENTS for s in syms):
        return False
    if tok.upper() in ALLCAPS_WORDS:
        return bool(CHEM_CTX_AFTER_RE.match(after)
                    or CHEM_CTX_BEFORE_RE.search(before))
    return True
# Unicode superscript / subscript characters (², ³, ⁿ, ᵢ, ₀, ₁, ⱼ ...).
UNI_SUPER = set("⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ⁺⁻ⁱᵈᵉᵏᵐᵖᵗᵘ")
UNI_SUB = set("₀₁₂₃₄₅₆₇₈₉₊₋ᵢⱼₖₗₘₙₚₛₜ")
UNI_SUBSUPER = UNI_SUPER | UNI_SUB


def _match_brace(text: str, start: int) -> int:
    """Return index just past the brace group that opens at text[start]=='{'.
    Handles nested braces; returns len(text) if unbalanced."""
    depth = 0
    i = start
    n = len(text)
    while i < n:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def _scan_math_spans(text: str):
    r"""Scan text and return [(start, end), ...] spans that must be protected.

    Two span kinds, both found by scanning (not regex) so nested LaTeX is kept
    intact instead of being split:
      1. LaTeX commands: \sqrt{...}, \frac{a}{b}, \sum_{i=1}^{n}, \alpha, ...
         A command plus every immediately-following brace group.
      2. Sub/superscripts: base^..., base_..., base^{...}, base_{...}
         The base (letters/digits) plus the ^ or _ plus its argument.
    """
    spans = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        # --- LaTeX command ---
        if c == "\\" and i + 1 < n and text[i + 1].isalpha():
            j = i + 1
            while j < n and text[j].isalpha():
                j += 1
            end = j
            # absorb following brace groups (e.g. \frac{a}{b}, \sqrt{d_k})
            while end < n and text[end] == "{":
                end = _match_brace(text, end)
            if end > j:
                spans.append((i, end))
                i = end
            else:
                # bare command like \alpha, \infty
                spans.append((i, j))
                i = j
        # --- sub/superscript ---
        elif c in "^_":
            # expand base backwards over letters/digits/closing brace
            b = i - 1
            if b >= 0 and (text[b].isalnum() or text[b] == "}"):
                base_start = b
                while base_start > 0 and text[base_start - 1].isalnum():
                    base_start -= 1
                # argument
                if i + 1 < n and text[i + 1] == "{":
                    end = _match_brace(text, i + 1)
                elif i + 1 < n and (text[i + 1].isalnum() or text[i + 1] in "+-"):
                    end = i + 2
                else:
                    end = i + 1
                spans.append((base_start, end))
                i = end
            elif i + 1 < n and (text[i + 1] == "{" or text[i + 1].isalnum()):
                # 无基底的上下标 (前导上标, 如 ^{14}C): 保护 ^/_ 及其参数,
                # 并向前吸收紧邻字母 (^{14}C 整体保护)
                if i + 1 < n and text[i + 1] == "{":
                    end = _match_brace(text, i + 1)
                else:
                    end = i + 2
                while end < n and text[end].isalpha():
                    end += 1
                spans.append((i, end))
                i = end
            else:
                i += 1
        # --- unicode sub/superscript (², ³, ᵢ, ⱼ, ₀ ...) ---
        elif c in UNI_SUBSUPER:
            base_start = i
            # include preceding base letters/digits (e.g. "n" in "n²")
            while base_start - 1 >= 0 and text[base_start - 1].isalnum():
                base_start -= 1
            end = i + 1
            while end < n and text[end] in UNI_SUBSUPER:
                end += 1
            spans.append((base_start, end))
            i = end
        else:
            i += 1
    return spans


def _merge_spans(spans):
    """Merge overlapping/adjacent spans, sorted by start."""
    if not spans:
        return []
    spans = sorted(spans)
    merged = [list(spans[0])]
    for s, e in spans[1:]:
        if s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


def protect(text, mapping=None, counter=None):
    """Replace protected spans with {vN} placeholders; return (text, mapping).

    Order: display math (regex) -> LaTeX commands & sub/superscripts (scan) ->
    standalone symbols (regex). Scanning keeps nested LaTeX intact.
    mapping/counter allow chaining with earlier protections (tokens keep
    numbering across calls).
    """
    if mapping is None:
        mapping = {}
    if counter is None:
        counter = [len(mapping)]

    def _token(original: str) -> str:
        tok = f"{{v{counter[0]}}}"
        mapping[tok] = original
        counter[0] += 1
        return tok

    out = text or ""

    # 1. display/inline math first (regex, whole environment).
    #    Pure sub/superscript inline math (H$_2$O, CO$_2$, y$_{t-1}$) extends
    #    over adjacent letters so the WHOLE formula is one opaque token;
    #    "where $x$" (space before $) is left as-is.
    for m in sorted(list(LATEX_DISPLAY_RE.finditer(out)), key=lambda x: -x.start()):
        s, e = m.span()
        inner = out[s:e].lstrip("$")
        if inner.startswith(("^", "_")):
            while s > 0 and out[s - 1].isalnum():
                s -= 1
            while e < len(out) and out[e].isalnum():
                e += 1
        out = out[:s] + _token(out[s:e]) + out[e:]

    # 2. LaTeX commands + sub/superscripts via scan (protects \sqrt{...}, QK^T, ...)
    spans = _merge_spans(_scan_math_spans(out))
    # apply right-to-left so earlier indices stay valid
    for start, end in sorted(spans, reverse=True):
        out = out[:start] + _token(out[start:end]) + out[end:]

    # 3. chemical formulas with plain digits (CO2, H2O, Fe2O3 …) — kept verbatim
    out = CHEM_FORMULA_RE.sub(lambda m: _token(m.group(0)), out)

    # 3b. digit-free chemical formulas (NaCl, HCl, KOH, MgO …) — element-grammar
    #     + English all-caps word blacklist, so US/IF/NO stay translatable text
    def _nodigit_cb(m):
        tok = m.group(0)
        before = m.string[max(0, m.start() - 30):m.start()]
        after = m.string[m.end():m.end() + 30]
        if _is_chem_nodigit(tok, before, after):
            return _token(tok)
        return tok

    out = CHEM_NODIGIT_RE.sub(_nodigit_cb, out)

    # 4. standalone symbols last (math alphanumerics, Greek, units, operators)
    out = MATH_ALNUM_RE.sub(lambda m: _token(m.group(0)), out)
    out = GREEK_RE.sub(lambda m: _token(m.group(0)), out)
    out = SYMBOL_RE.sub(lambda m: _token(m.group(0)), out)
    return out, mapping


# ----------------------------------------------------------------------------
# Extra protection: citation markers and number+unit clusters
# ----------------------------------------------------------------------------
# [12] / [1,2] / [1-3] / [1, 2] / [12,13,14] / [1-3,5]
CITE_BRACKET_RE = re.compile(r"\[\d+(?:\s*[,-\u2013]\s*\d+)*\]")
# (Smith et al., 2020) / (Smith and Jones, 2019) / (Smith, 2020a)
AUTHOR_YEAR_RE = re.compile(
    r"\(\s*[A-Z][A-Za-z\u00c0-\u017f'-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\u00c0-\u017f'-]+|\&))?\s*,\s*(?:19|20)\d{2}[a-z]?\s*\)")
# number immediately followed by a unit cluster: 3.5 nm, 10%, 25°C, 12 GB, 1.2×10^-3 ...
NUM_UNIT_RE = re.compile(
    r"-?\d+(?:[.,]\d+)*"
    r"\s*(?:%|‰|°C|℃|°F|°|K\b|nm|µm|μm|mm|cm|m\b|km|kg|g\b|mg|μg|mol|mmol|"
    r"eV|keV|MeV|GeV|kJ|J\b|V\b|A\b|W\b|Hz|kHz|MHz|GHz|THz|s\b|ms|min|h\b|"
    r"GB|MB|TB|PB|bps|Mbps|Gbps|Pa|kPa|MPa|GPa|bar|L\b|mL|mM|μM|µM|M\b|N\b)")


def protect_extra(text: str, mapping: dict, counter: list) -> str:
    """Protect citation markers and number+unit clusters (runs before/around
    protect(); keeps token numbering chained via mapping/counter)."""
    def _token(original: str) -> str:
        tok = f"{{v{counter[0]}}}"
        mapping[tok] = original
        counter[0] += 1
        return tok

    out = text or ""
    # number+unit clusters first (they would otherwise be split by symbol rules)
    out = NUM_UNIT_RE.sub(lambda m: _token(m.group(0)), out)
    # bracket citations
    out = CITE_BRACKET_RE.sub(lambda m: _token(m.group(0)), out)
    # author-year parentheticals
    out = AUTHOR_YEAR_RE.sub(lambda m: _token(m.group(0)), out)
    return out


def restore(text: str, mapping: dict, strict: bool = False):
    """Replace {vN} placeholders back with the original protected text.

    Returns (restored_text, leftovers). leftovers = placeholder tokens found in
    the text but absent from the mapping (model-invented tokens); under strict
    they must be empty or a ToolError is raised instead of silently dropping.
    """
    out = text or ""
    for token, original in mapping.items():
        out = out.replace(token, original)
    leftovers = sorted(set(re.findall(r"\{v\d+\}", out)))
    if strict and leftovers:
        raise RuntimeError(
            f"restore(strict): {len(leftovers)} unknown placeholder token(s) in target: "
            f"{leftovers[:8]}")
    out = re.sub(r"\{v\d+\}", "", out).strip()
    return out, leftovers


def placeholder_issues(seg: dict):
    """Return (missing, duplicated) tokens for one segment's target vs map.

    missing: expected {vN} tokens absent from target (formula would be lost).
    duplicated: expected {vN} tokens appearing more than once (broken 1:1 map).
    """
    mapping = seg.get("_formula_map", {}) or {}
    target = seg.get("target", "") or ""
    found = re.findall(r"\{v\d+\}", target)
    missing = sorted(set(mapping) - set(found))
    duplicated = sorted(t for t in set(mapping) if found.count(t) > 1)
    return missing, duplicated


# ----------------------------------------------------------------------------
# CLI: round-trip a bilingual.json
# ----------------------------------------------------------------------------
def _protect_bilingual(bilingual: dict) -> dict:
    for seg in bilingual.get("segments", []):
        if seg.get("verbatim"):
            # standalone equations are kept verbatim; nothing to protect/translate
            continue
        src = seg.get("source", "")
        protected, mapping = protect(src)
        seg["_protected_source"] = protected
        seg["_formula_map"] = mapping
    return bilingual


def _restore_bilingual(bilingual: dict, strict: bool = False) -> dict:
    for seg in bilingual.get("segments", []):
        if seg.get("verbatim"):
            continue
        target = seg.get("target", "") or ""
        mapping = seg.get("_formula_map", {})
        restored, leftovers = restore(target, mapping, strict=strict)
        seg["target"] = restored
        if leftovers:
            seg["_restore_leftovers"] = leftovers
        seg.pop("_protected_source", None)
        seg.pop("_formula_map", None)
    return bilingual


def main(argv=None):
    ap = argparse.ArgumentParser(description="Formula placeholder protection for translation")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("protect", help="protect source text in bilingual.json")
    p1.add_argument("input")
    p1.add_argument("output")
    p2 = sub.add_parser("restore", help="restore placeholders into target")
    p2.add_argument("input")
    p2.add_argument("output")
    p2.add_argument("--strict", action="store_true",
                    help="refuse to restore if any placeholder is missing or duplicated")
    args = ap.parse_args(argv)

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.cmd == "protect":
        data = _protect_bilingual(data)
        n = sum(len(s.get("_formula_map", {})) for s in data.get("segments", []))
    else:
        strict = getattr(args, "strict", False)
        if strict:
            problems = []
            for seg in data.get("segments", []):
                missing, duplicated = placeholder_issues(seg)
                if missing or duplicated:
                    problems.append((seg.get("id"), missing, duplicated))
            if problems:
                for pid, miss, dup in problems:
                    print(f"ERROR: segment {pid}: missing={miss} duplicated={dup}",
                          file=sys.stderr)
                print(f"ERROR: {len(problems)} segment(s) fail placeholder integrity; "
                      f"refusing to restore (use without --strict to force)",
                      file=sys.stderr)
                return 1
        try:
            data = _restore_bilingual(data, strict=strict)
        except RuntimeError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        n = len(data.get("segments", []))
    Path(args.output).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    print(f"{args.cmd}: {n} items -> {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
