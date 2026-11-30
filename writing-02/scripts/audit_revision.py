#!/usr/bin/env python3
"""Read an aligned revision from a UTF-8 JSON file or stdin; emit review flags as JSON."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import json
import re
import sys
import unicodedata


MATH = re.compile(r"\\\[(?s:.*?)\\\]|\\\((?s:.*?)\\\)|\$\$(?s:.*?)\$\$|(?<![\\$])\$(?!\$)(?:\\.|[^$\n])+?(?<!\\)\$(?!\$)")
CITE = re.compile(
    r"\\(?:cite[a-zA-Z]*|[Cc]ref|eqref|ref|label)\*?(?:\[[^\]\n]*\])*\{[^{}\n]+\}"
    r"|\[(?:\s*\d+\s*(?:[,;，、–—-]\s*\d+\s*)*|[^\]\n]*@[\w:.-]+[^\]\n]*)\]"
)
FIGURE = re.compile(
    r"(?P<kind>\b(?:fig(?:ure)?s?|tables?|eq(?:uation)?s?)\.?|图|表|公式|方程(?:式)?)"
    r"\s*[（(]?\s*(?P<id>[Ss]?\d+(?:[.\-]\d+)*(?:[a-zA-Z](?![a-zA-Z])|\([a-zA-Z]\))?)\s*[)）]?",
    re.IGNORECASE | re.ASCII,
)
TERM_CHECKS = {
    "hedge": r"\b(?:may|might|could|perhaps|possibly|possible|probably|likely|suggest(?:s|ed)?|appear(?:s|ed)?)\b|可能|或许|也许|提示|推测|似乎",
    "negation": r"\b(?:no|not(?!\s+only\b)|never|neither|without|lack(?:s|ed)?)\b|n['’]t\b|未(?:见|能|发现|观察到|检测到|显示|达到|证明)|并非|没有|不存在|不(?:能|可|足以|是|支持|具有|显著)",
    "restriction": r"\b(?:only|unless|except|provided that|if|under these conditions)\b|仅(?:在|限于|当)?|除非|除了|如果|在此条件下",
    "association": r"\b(?:associat(?:ed|ion)|correlat(?:es?|ed|ion))\b|相关(?:性)?|关联",
    "causation": r"\b(?:caus(?:e[sd]?|al|ation)|leads? to|led to|results? in|resulted in)\b|导致|引起|造成|因果",
}
TERMS = {k: re.compile(v, re.IGNORECASE | re.ASCII) for k, v in TERM_CHECKS.items()}
# In metrology the two concepts differ in measurement conditions. Chinese
# "可重复性" is used for either in practice, so do not classify it without context.
METROLOGY = {
    "repeatability": re.compile(r"\brepeat(?:able|ability)\b|(?<!可)重复性", re.IGNORECASE | re.ASCII),
    "reproducibility": re.compile(r"\breproducib(?:le|ility)\b|复现性|再现性", re.IGNORECASE | re.ASCII),
}
UNIT_ALIASES = {
    "%": ("%", "percent", "per cent", "百分比"), "°C": ("°C", "℃", "摄氏度"),
    "mg": ("mg", "milligrams", "milligram", "毫克"), "g": ("g", "grams", "gram", "克"),
    "kg": ("kg", "kilograms", "kilogram", "千克"), "μg": ("μg", "ug", "微克"),
    "mL": ("mL", "ml", "milliliters", "millilitres", "milliliter", "millilitre", "毫升"),
    "L": ("L", "liters", "litres", "liter", "litre", "升"), "μL": ("μL", "uL", "微升"),
    "s": ("s", "sec", "seconds", "second", "秒"), "min": ("min", "minutes", "minute", "分钟"),
    "h": ("h", "hr", "hours", "hour", "小时"), "nm": ("nm", "纳米"), "μm": ("μm", "um", "微米"),
    "mm": ("mm", "毫米"), "cm": ("cm", "厘米"), "m": ("m", "meters", "metres", "米"),
}
for symbol in ("M", "mM", "nM", "μM", "mol", "mmol", "μmol", "A", "mA", "μA",
               "V", "mV", "K", "Pa", "kPa", "MPa", "Hz", "kHz", "MHz", "J", "kJ",
               "N", "W", "mW", "Ah", "mAh", "C", "F", "rpm", "ppm", "wt%", "vol%"):
    UNIT_ALIASES.setdefault(symbol, (symbol,))
UNIT_ALIASES.update({
    "S": ("S", "siemens", "西门子"),
    "mS": ("mS", "millisiemens", "毫西门子"),
    "μS": ("μS", "uS", "microsiemens", "微西门子"),
    "nS": ("nS", "nanosiemens", "纳西门子"),
    "pS": ("pS", "picosiemens"), "kS": ("kS", "kilosiemens"), "MS": ("MS", "megasiemens"),
    "ms": ("ms", "milliseconds", "millisecond", "毫秒"),
    "μs": ("μs", "us", "microseconds", "microsecond", "微秒"),
    "Ω": ("Ω", "ohm", "ohms", "欧姆"), "mΩ": ("mΩ", "milliohm", "milliohms"),
    "kΩ": ("kΩ", "kilohm", "kilohms"), "MΩ": ("MΩ", "megohm", "megohms"),
    "mag": ("mag", "magnitude", "magnitudes", "星等"),
    "mmag": ("mmag", "millimagnitude", "millimagnitudes", "毫星等"),
    "arcsec": ("arcsec", "arcsecond", "arcseconds", "arc second", "arc seconds", "角秒"),
    "mas": ("mas", "milliarcsecond", "milliarcseconds", "毫角秒"),
})
ALIAS = {alias: unit for unit, aliases in UNIT_ALIASES.items() for alias in aliases}
# Only apply exact powers of ten within the same family. Offset and nonlinear
# units, and named units outside these families, are compared as distinct symbols.
PREFIXED = {
    "S": {"pS": -12, "nS": -9, "μS": -6, "mS": -3, "kS": 3, "MS": 6},
    "m": {"nm": -9, "μm": -6, "mm": -3, "cm": -2},
    "g": {"kg": 3, "mg": -3, "μg": -6}, "L": {"mL": -3, "μL": -6},
    "s": {"ms": -3, "μs": -6}, "A": {"mA": -3, "μA": -6},
    "V": {"mV": -3}, "M": {"mM": -3, "μM": -6, "nM": -9},
    "mol": {"mmol": -3, "μmol": -6}, "Pa": {"kPa": 3, "MPa": 6},
    "Hz": {"kHz": 3, "MHz": 6}, "J": {"kJ": 3}, "W": {"mW": -3}, "Ah": {"mAh": -3},
    "Ω": {"mΩ": -3, "kΩ": 3, "MΩ": 6},
    "mag": {"mmag": -3}, "arcsec": {"mas": -3},
}
BASE_UNIT = {u: (family, power) for family, forms in PREFIXED.items() for u, power in forms.items()}
SYMBOL_ALTERNATIVES = "|".join(re.escape(x) for x in sorted(ALIAS, key=len, reverse=True))
UNIT_POWER = r"(?:\^\{(?P<braced>[+-]?[1-9])\}|\^?(?P<exponent>[+-]?[1-9])(?!\d|\.\d))?"
UNIT_ATOM = re.compile(r"(?P<symbol>" + SYMBOL_ALTERNATIVES + r")(?![A-Za-zμΩ])" + UNIT_POWER)
UNIT_SEPARATOR = re.compile(r"[ \t]*[/·⋅*][ \t]*|[ \t]+")
# In "six magnitude estimates", the number counts estimates.
COUNTED_NOUN = re.compile(r"[ \t]+(?:estimates?|measurements?|bins?|values?|columns?|readings?)\b",
                          re.IGNORECASE | re.ASCII)
# Avoid interpreting ordinary words after counts ("12 samples") as unit symbols.
# Unknown symbol-like tokens are retained literally for review, never converted.
UNKNOWN = re.compile(r"(?P<symbol>a\.[ \t]*u\.|arb\.[ \t]*units?|"
                     r"[A-Za-zμΩ]{0,3}[A-ZΩ][A-Za-zμΩ]{0,4}|[a-zμ]{1,3}(?=[/^·⋅]))"
                     r"(?![A-Za-zμΩ])" + UNIT_POWER)
UNKNOWN_AFTER_OPERATOR = re.compile(r"(?P<symbol>[A-Za-zμΩ]{1,12})(?![A-Za-zμΩ])" + UNIT_POWER)
HSPACE = re.compile(r"[ \t]*")
NUMBER = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
)
ENDPOINT = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
ASTRO_NAMES = [name for unit in ("mag", "mmag", "arcsec", "mas") for name in UNIT_ALIASES[unit]]
ASTRO_PAIR = re.compile(
    r"(?<![A-Za-z0-9_.,])(?P<bracket>\[[ \t]*)?"
    rf"(?P<first>{ENDPOINT})[ \t]*(?(bracket),|(?:\band\b|\bto\b|[–—±至到和]))[ \t]*"
    rf"(?P<second>{ENDPOINT})(?(bracket)[ \t]*\])[ \t]*"
    r"(?P<unit>" + "|".join(re.escape(name) for name in sorted(ASTRO_NAMES, key=len, reverse=True))
    + r")(?![A-Za-zμΩ])"
)
TEN_POWER = re.compile(r"[ \t]*[×x][ \t]*10(?:\^\{([+-]?\d{1,3})\}|\^([+-]?\d{1,3})|([+-]\d{1,3}))(?!\d)")
BOUND = re.compile(r"(<=|>=|≤|≥|<|>|=)\s*$")
BOUND_SYMBOL = {"≤": "<=", "≥": ">="}
GROUP_VALUE = re.compile(
    r"\b(?P<group>(?i:cell|group|arm|sample|condition|cohort))\s+(?P<label>[A-Z]\d*|\d+)\b"
    r"(?:\s+(?i:was|were|had|delivered|yielded|showed|averaged|measured|of|at)|[\s:=])*\s*$",
    re.ASCII,
)
SYMBOLS = str.maketrans({"−": "-", "µ": "μ", "﹪": "%", "％": "%", "\u00a0": " "})


def rendered(text):
    # Keep contents and case intact; normalize typographic equivalents for matching.
    text = re.sub(r"(?<=[×x])([ \t]*10)([⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)",
                  lambda m: m[1] + "^" + unicodedata.normalize("NFKC", m[2]), text)
    return unicodedata.normalize("NFKC", text).translate(SYMBOLS)


def citation_key(value):
    s = re.sub(r"\s+", "", value)
    return s.translate(str.maketrans({"–": "-", "—": "-", "，": ",", "、": ","}))


def figure_key(match):
    kind = match.group("kind").lower()
    family = "figure" if kind.startswith("fig") or kind == "图" else (
        "table" if kind.startswith("tab") or kind == "表" else "equation")
    return family + ":" + match.group("id").lower().replace("(", "").replace(")", "")


def collect(pattern, text, key):
    pairs = []
    def mask(match):
        pairs.append((key(match), match.group().strip()))
        return " " * len(match.group())
    remaining = pattern.sub(mask, text)
    return pairs, remaining


def unit_at(text, start):
    """Parse plain products/quotients, retaining unknown symbol-like units as opaque."""
    pos = start
    forms, dimensions = Counter(), Counter()
    scale = 0
    unknown = []
    sign = 1
    unknown_pattern = UNKNOWN
    end = start
    while pos < len(text):
        atom = UNIT_ATOM.match(text, pos)
        if atom:
            unit = ALIAS[atom["symbol"]]
            if atom["symbol"] in ("magnitude", "millimagnitude") and COUNTED_NOUN.match(text, atom.end()):
                break
            family, unit_scale = BASE_UNIT.get(unit, (unit, 0))
        else:
            atom = unknown_pattern.match(text, pos) if unknown_pattern else None
            if not atom:
                break
            unit = family = atom["symbol"]
            unit_scale = 0
            unknown.append(unit)
        power = sign * int(atom["braced"] or atom["exponent"] or 1)
        scale += unit_scale * power
        forms[unit] += power
        dimensions[family] += power
        end = atom.end()
        separator = UNIT_SEPARATOR.match(text, end)
        if not separator:
            break
        sep = separator.group().strip()
        pos = separator.end()
        sign = -1 if sep == "/" else 1
        unknown_pattern = UNKNOWN_AFTER_OPERATOR if sep else None
    def signature(values):
        return tuple(sorted((symbol, exponent) for symbol, exponent in values.items() if exponent))
    # Surface brightness in magnitudes per square angle has a logarithmic
    # reference area. Changing that area is not a power-of-ten rescaling.
    if dimensions["mag"] == 1 and dimensions["arcsec"] == -2:
        unknown.append("magnitude surface brightness")
    return end, signature(forms), signature(dimensions), scale, tuple(unknown)


def shifted(value, power):
    # Tuple construction is exact even for mantissas longer than the default
    # Decimal arithmetic context. There is no tolerance or floating-point equality.
    sign, digits, exponent = value.as_tuple()
    return Decimal((sign, digits, exponent + power))


def shared_astronomy_units(text):
    """Identify two adjacent endpoints sharing one explicitly written astronomy unit."""
    shared = {}
    def mark(match):
        # A power or denominator would make this a different unit.
        end, _, _, _, _ = unit_at(text, match.start("unit"))
        if end != match.end():
            return match.group()
        unit = match["unit"]
        shared[match.start("first")] = (unit, match.end("first"))
        if match["bracket"]:
            shared[match.start("second")] = (unit, match.end())
            # Preserve positions while preventing a citation or thousands match.
            return " " + match.group()[1:].replace(",", ";", 1)
        return match.group()
    return ASTRO_PAIR.sub(mark, text), shared


def measured_quantities(text, shared=None):
    """Measurements in normalized plain text; text/start/end refer to rendered(text)."""
    rest = rendered(text)
    result = []
    occupied_until = 0
    for m in NUMBER.finditer(rest):
        if m.start() < occupied_until:
            continue
        number_end = m.end()
        number_text = m.group().replace(",", "")
        value = Decimal(number_text)
        scientific = TEN_POWER.match(rest, number_end)
        if scientific:
            value = shifted(value, int(next(v for v in scientific.groups() if v is not None)))
            number_end = scientific.end()
        unit_start = HSPACE.match(rest, number_end).end()
        unit_end, forms, dimensions, scale, unknown = unit_at(rest, unit_start)
        end = unit_end if unit_end > unit_start else number_end
        unit_text = rest[unit_start:unit_end]
        if not unit_text and shared and m.start() in shared:
            unit_text, end = shared[m.start()]
            _, forms, dimensions, scale, unknown = unit_at(unit_text, 0)
        occupied_until = end
        scaled = shifted(value, scale)
        place = scaled.as_tuple().exponent
        # Plain 4200 may represent two, three or four significant figures.
        # In 4.200e3 the reported last place is explicit.
        ambiguous_zeros = 0
        if scientific is None and re.fullmatch(r"[+-]?[1-9]\d*0", number_text):
            ambiguous_zeros = len(number_text) - len(number_text.rstrip("0"))
        result.append({"start": m.start(), "end": end, "text": rest[m.start():end],
                       "unit_text": unit_text, "unit_form": forms, "dimension": dimensions,
                       "scaled_value": scaled, "last_place": (place, place + ambiguous_zeros),
                       "unknown": unknown})
    return result


def evidence(text):
    math, rest = collect(MATH, text, lambda m: m.group())
    rest, shared = shared_astronomy_units(rendered(rest))
    citations, rest = collect(CITE, rest, lambda m: citation_key(m.group()))
    figures, rest = collect(FIGURE, rest, figure_key)
    quantities = measured_quantities(rest, shared)
    group_values = []
    bounds = []
    for q in quantities:
        key = (q["scaled_value"], q["dimension"])
        prefix = rest[:q["start"]]
        bound = BOUND.search(prefix)
        if bound:
            bounds.append(((BOUND_SYMBOL.get(bound[1], bound[1]), key), rest[bound.start():q["end"]]))
        # Only bind direct, explicit arm/label -> value patterns. Complex clauses
        # are left for editorial review. A relocated clause may be equivalent.
        group = GROUP_VALUE.search(prefix)
        if group and q["unit_text"]:
            group_values.append(((group["group"].lower(), group["label"], key), rest[group.start():q["end"]]))
    cues = {k: p.findall(rest) for k, p in TERMS.items()}
    cues.update({k: p.findall(rest) for k, p in METROLOGY.items()})
    return {"math": math, "citations": citations, "figure_table_equation": figures,
            "numeric_bound": bounds, "group_quantity": group_values}, cues, quantities


def precision_groups(quantities):
    groups = defaultdict(list)
    for q in quantities:
        key = (q["dimension"], q["scaled_value"])
        groups[key].append(q["last_place"])
    return groups


def precision_changed(left, right):
    # The caller has already verified that both sides contain the same values.
    # For repeated values, match compatible precision intervals independent of order.
    revised = precision_groups(right)
    for key, intervals in precision_groups(left).items():
        by_last = lambda interval: interval[1]
        remaining = sorted(revised[key], key=by_last)
        if sorted(intervals, key=by_last) == remaining:
            continue
        for low, high in sorted(intervals, key=by_last):
            for i, (other_low, other_high) in enumerate(remaining):
                if low <= other_high and other_low <= high:
                    remaining.pop(i)
                    break
            else:
                return True
    return False


def quantity_findings(left, right):
    # Multi-value segments are compared as multisets first, then in order. An
    # equivalent unit rewrite is explicitly recorded separately from a scale error.
    def physical(q):
        return q["scaled_value"], q["dimension"]
    def flag(check):
        return {"check": check, "original_evidence": [q["text"] for q in left],
                "revised_evidence": [q["text"] for q in right]}
    old, new = [physical(q) for q in left], [physical(q) for q in right]
    unknown_l = Counter((physical(q), q["unit_form"]) for q in left if q["unknown"])
    unknown_r = Counter((physical(q), q["unit_form"]) for q in right if q["unknown"])
    if unknown_l != unknown_r:
        item = flag("unrecognized_unit")
        item["instruction"] = "An unsupported symbol changed. Verify the source spelling and definition."
        findings = [item]
        known_l = Counter(physical(q) for q in left if not q["unknown"])
        known_r = Counter(physical(q) for q in right if not q["unknown"])
        if known_l - known_r and known_r - known_l:
            findings.append(flag("quantity_unit"))
        return findings
    if Counter(old) != Counter(new):
        return [flag("quantity_unit")]
    findings = []
    if old != new:
        findings.append(flag("quantity_order"))
    if Counter((physical(q), q["unit_form"]) for q in left) != Counter((physical(q), q["unit_form"]) for q in right):
        item = flag("equivalent_unit_conversion")
        item["instruction"] = "The recognized units give the same physical value. Keep the source unit unless the change is justified."
        findings.append(item)
    if precision_changed(left, right):
        findings.append(flag("reported_precision_change"))
    return findings


def script(text):
    zh = len(re.findall(r"[\u3400-\u9fff]", text))
    en = len(re.findall(r"[A-Za-z]", text))
    if zh and zh * 2 >= en:
        return "zh"
    if en >= 4:
        return "en"
    return "und"


def audit(segment):
    old, new = segment["original"], segment["revised"]
    left, lcue, lquant = evidence(old)
    right, rcue, rquant = evidence(new)
    findings = quantity_findings(lquant, rquant)
    for kind, pairs in left.items():
        a, b = [k for k, _ in pairs], [k for k, _ in right[kind]]
        def display(rows):
            return [s for _, s in rows]
        if Counter(a) != Counter(b):
            findings.append({"check": kind, "original_evidence": display(pairs),
                             "revised_evidence": display(right[kind])})
    for family in TERMS:
        if len(lcue[family]) != len(rcue[family]):
            findings.append({"check": family, "original_evidence": lcue[family],
                             "revised_evidence": rcue[family]})
    delta_repeat = len(rcue["repeatability"]) - len(lcue["repeatability"])
    delta_reproduce = len(rcue["reproducibility"]) - len(lcue["reproducibility"])
    if delta_repeat * delta_reproduce < 0:
        findings.append({
            "check": "metrology_term_substitution",
            "original_evidence": {k: lcue[k] for k in METROLOGY},
            "revised_evidence": {k: rcue[k] for k in METROLOGY},
            "instruction": "Verify repeatability versus reproducibility against the source's measurement conditions and glossary.",
        })
    if {script(old), script(new)} == {"zh", "en"}:
        findings.append({"check": "bilingual_scope",
                         "instruction": "Review aligned clauses for scope, actor, condition and claim strength across languages."})
    if old != new and not (str(segment.get("reason") or "").strip() and str(segment.get("type") or "").strip()):
        findings.append({"check": "incomplete_change_record",
                         "instruction": "Record a specific rationale and edit type."})
    return {"id": segment["id"], "findings": findings}


def validate(data):
    if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
        raise ValueError("Expected an object with a segments array")
    ids = set()
    for index, segment in enumerate(data["segments"]):
        if not isinstance(segment, dict):
            raise ValueError("Segment %d must be an object" % (index + 1))
        sid = segment.get("id")
        if isinstance(sid, bool) or not isinstance(sid, (str, int)) or not str(sid).strip() or str(sid) in ids:
            raise ValueError("Segment %d has a missing, invalid or duplicate id" % (index + 1))
        ids.add(str(sid))
        for key in ("original", "revised"):
            if not isinstance(segment.get(key), str) or not segment[key].strip():
                raise ValueError("Segment %s requires nonempty text in %s" % (sid, key))
        for key in ("reason", "type"):
            if key in segment and not isinstance(segment[key], str):
                raise ValueError("Segment %s requires text in optional field %s" % (sid, key))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", help="UTF-8 JSON path, or - for stdin")
    args = parser.parse_args()
    try:
        if args.input in (None, "-"):
            data = json.load(sys.stdin)
        else:
            with open(args.input, encoding="utf-8-sig") as stream:
                data = json.load(stream)
        validate(data)
        segments = [audit(s) for s in data["segments"]]
    except (ValueError, OSError, UnicodeError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    flagged = sum(bool(r["findings"]) for r in segments)
    print(json.dumps({"status": "review_needed" if flagged else "no_flags", "segments_checked": len(segments),
          "flagged_segments": flagged, "interpretation": "Flags request human or agent review. No flags do not establish semantic equivalence.",
          "segments": segments}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
