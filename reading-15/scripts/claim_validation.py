"""Conservative numeric field support checks; not general scientific entailment.

Bindings identify an exact source context and complete numeric literal. Values,
units and numeric conditions are checked together. Unsupported interpretations
remain unverified rather than being silently inferred. Python 3.9+ stdlib.
"""
from decimal import Decimal, DecimalException, InvalidOperation
import math
import re
import unicodedata

VERSION = "1.2.0"
WORDS = {word: Decimal(i) for i, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
BASE = r"[+\-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
NUMBER = BASE + r"(?:[eE][+\-]?\d+|\s*[×x*]\s*10\s*(?:\^|\*\*)?\s*[+\-]?\d+)?"
NUMBER_RE = re.compile(NUMBER)
DIMENSIONLESS = {"count", "ordinal_score", "dimensionless", "ratio", "fraction", "probability"}
NON_QUANTITY_KEYS = {"id", "ids", "source_id", "paragraph_id", "doi", "version", "dataset_version", "figure",
                     "figure_id", "table", "table_id", "basis_set", "sample_id", "instance", "run_id", "code", "name", "label"}
PHYSICAL_KEYS = {"temperature_C": "°C", "temperature_K": "K", "potential_V": "V", "potential_mV": "mV",
                 "voltage_V": "V", "voltage_mV": "mV", "current_A": "A", "current_mA": "mA",
                 "concentration_M": "mol/L", "concentration_mM": "mM", "duration_s": "s", "duration_min": "min"}
METRICS = {"MAE": ["MAE", "mean absolute error"], "RMSE": ["RMSE", "root mean square error", "root-mean-square error"],
           "MSE": ["MSE", "mean squared error", "mean square error"]}
UNIT_GROUPS = {
    "molecules": ["molecule", "molecules", "unique molecules", "core molecules"],
    "compounds": ["compound", "compounds", "unique compounds"],
    "reactant-product pairs": ["reactant-product pair", "reactant-product pairs", "redox reactions", "redox reaction"],
    "datasets": ["dataset", "datasets", "source datasets", "open source datasets"],
    "observations": ["observation", "observations", "values", "measurements"],
    "LogS": ["LogS", "LogS units", "logS", "log S"],
    "dimensionless": ["dimensionless", "unitless"],
    "°C": ["°C", "℃", "degrees C", "degree C", "degrees Celsius", "Celsius"],
    "K": ["K", "kelvin", "Kelvin"], "V": ["V", "volt", "volts"], "mV": ["mV", "millivolts"],
    "A": ["A", "ampere", "amperes"], "mA": ["mA", "milliamperes"],
    "s": ["s", "second", "seconds"], "min": ["min", "minute", "minutes"], "h": ["h", "hour", "hours"],
    "mol/L": ["mol/L", "mol L−1", "mol L-1", "mol L⁻¹", "M"], "mM": ["mM", "mmol/L", "mmol L−1", "mmol L-1"],
    "g": ["g", "gram", "grams"], "kg": ["kg", "kilogram", "kilograms"], "mg": ["mg", "milligram", "milligrams"],
    "cm2/s": ["cm²/s", "cm^2/s", "cm2/s", "cm² s−1", "cm2 s-1", "cm^2 s^-1"],
    "m2/s": ["m²/s", "m^2/s", "m2/s", "m² s−1", "m2 s-1", "m^2 s^-1"],
    "%": ["%", "percent", "per cent"], "eV": ["eV"], "Hartree": ["Hartree", "hartree", "Eh"],
}
CONVERSIONS = {("°C", "K"): ("1", "273.15"), ("K", "°C"): ("1", "-273.15"),
    ("mV", "V"): ("0.001", "0"), ("V", "mV"): ("1000", "0"),
    ("mA", "A"): ("0.001", "0"), ("A", "mA"): ("1000", "0"),
    ("cm2/s", "m2/s"): ("0.0001", "0"), ("m2/s", "cm2/s"): ("10000", "0"),
    ("g", "kg"): ("0.001", "0"), ("kg", "g"): ("1000", "0"),
    ("mg", "g"): ("0.001", "0"), ("g", "mg"): ("1000", "0"),
    ("mM", "mol/L"): ("0.001", "0"), ("mol/L", "mM"): ("1000", "0"),
    ("min", "s"): ("60", "0"), ("h", "s"): ("3600", "0")}
SI_BASES = {"m", "s", "g", "mol", "L", "l", "A", "V", "W", "J", "K", "C", "F", "S", "H",
            "N", "Pa", "Hz", "Bq", "Gy", "Sv", "kat", "Ah", "Wh", "eV", "M", "Ω", "Å"}
SI_PREFIXES = {"Y", "Z", "E", "P", "T", "G", "M", "k", "h", "da", "d", "c", "m", "u", "µ", "μ", "n", "p", "f", "a", "z", "y"}


class ClaimError(ValueError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def normalized_number(text):
    text = unicodedata.normalize("NFC", str(text)).replace("−", "-").replace("﹣", "-").strip()
    text = re.sub(r"10([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)", lambda m: "10^" + m.group(1).translate(SUPERSCRIPTS), text)
    return text


def number(text):
    if isinstance(text, bool) or text is None:
        raise ClaimError("unsupported_number", "Boolean/null values are not numeric quantities.")
    if isinstance(text, float) and not math.isfinite(text):
        raise ClaimError("unsupported_number", "Non-finite quantities are unsupported.")
    value = normalized_number(text)
    if len(value) > 160:
        raise ClaimError("unsupported_number", "Numeric literal is too long for this bounded verifier.")
    if value.lower() in WORDS:
        return WORDS[value.lower()]
    power = re.fullmatch(r"10\s*(?:\^|\*\*)\s*([+\-]?\d+)", value)
    if power:
        if abs(int(power.group(1))) > 10000:
            raise ClaimError("unsupported_number", "Exponent exceeds the supported scientific range.")
        return Decimal(10) ** int(power.group(1))
    if not re.fullmatch(NUMBER, value):
        raise ClaimError("unsupported_number", "Use one complete numeric literal, not a partial number, formula or prose.")
    parts = re.fullmatch(r"(" + BASE + r")\s*[×x*]\s*10\s*(?:\^|\*\*)?\s*([+\-]?\d+)", value)
    try:
        if parts:
            return Decimal(parts.group(1).replace(",", "")) * (Decimal(10) ** int(parts.group(2)))
        return Decimal(value.replace(",", ""))
    except (DecimalException, OverflowError, ValueError):
        raise ClaimError("unsupported_number", "Numeric literal cannot be represented safely.")


def is_number(value):
    try:
        number(value)
        return True
    except (ClaimError, TypeError):
        return False


def normalize_unit(value):
    if not isinstance(value, str):
        return None
    key = " ".join(unicodedata.normalize("NFC", value).replace("−", "-").replace("μ", "µ").split())
    for canonical, aliases in UNIT_GROUPS.items():
        if any(key == " ".join(unicodedata.normalize("NFC", alias).replace("−", "-").split()) for alias in aliases):
            return canonical
    return None


def verbatim_unit(value):
    """An exact short unit phrase, never an arbitrary sentence or formula."""
    if not isinstance(value, str):
        return None
    text = " ".join(unicodedata.normalize("NFC", value).split())
    if not text or len(text) > 60 or re.search(r"[;!?\n=<>]", text):
        return None
    words = re.findall(r"[^\W\d_]+", text, re.UNICODE)
    if not words or len(words) > 5 or any(w.lower() in {"the", "a", "an", "and", "is", "are", "was", "were", "has", "have", "using", "measured", "exercise", "when", "which"} for w in words):
        return None
    if re.search(r"[^\w\sµμ°ΩÅ%/·⋅×*^+\-−⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻().]", text):
        return None
    return text


def unit_match(actual, literal):
    target, source = normalize_unit(actual), normalize_unit(literal)
    if target and source:
        return target == source, "normalized"
    a, b = verbatim_unit(actual), verbatim_unit(literal)
    return bool(a and a == b), "verbatim_unit_only"


def pointer(path):
    return "/" + "/".join(str(k).replace("~", "~0").replace("/", "~1") for k in path)


def at_pointer(item, field):
    if not isinstance(field, str) or not field.startswith("/"):
        raise ClaimError("field_pointer", "field must be an RFC6901-style pointer into this graph record.")
    current = item
    try:
        for key in field[1:].split("/"):
            key = key.replace("~1", "/").replace("~0", "~")
            current = current[int(key)] if isinstance(current, list) else current[key]
    except (KeyError, TypeError, IndexError, ValueError):
        raise ClaimError("unknown_field", "Bound field does not exist on this graph record: " + field)
    return current


def quantity(value):
    return isinstance(value, dict) and value.get("operator") in {"range", "plus_minus", "approx", "<", "<=", ">", ">=", "="}


def expected_fields(item):
    required, descriptive = {}, []
    quantitative_value = "value" in item and item["value"] is not None and item.get("value_kind") != "qualitative" and item.get("quantity_kind") != "qualitative"
    if quantitative_value and (not isinstance(item["value"], (list, dict)) or quantity(item["value"])):
        required["/value"] = "number"
    if quantitative_value:
        if item.get("unit") is not None:
            required["/unit"] = "unit"
        if "reported_value" in item:
            required["/reported_value"] = "number"
    def walk(value, path):
        key = str(path[-1]) if path else ""
        if key in NON_QUANTITY_KEYS or key.endswith("_id") or key.endswith("_ids"):
            return
        if key in PHYSICAL_KEYS and value is not None:
            required[pointer(path)] = "number"
        elif quantity(value) or is_number(value):
            required[pointer(path)] = "number"
        elif isinstance(value, dict):
            for child, val in value.items():
                walk(val, path + [child])
        elif isinstance(value, list):
            for index, val in enumerate(value):
                walk(val, path + [index])
        elif isinstance(value, str) and value.strip():
            descriptive.append({"field": pointer(path), "value": value,
                                "reason": "Descriptive conditions require semantic review; no automatic entailment is claimed."})
    if isinstance(item.get("conditions"), dict):
        walk(item["conditions"], ["conditions"])
    for container in ("stoichiometry", "parameters", "measurements"):
        if isinstance(item.get(container), (dict, list)):
            walk(item[container], [container])
    if isinstance(item.get("value"), (dict, list)) and not quantity(item["value"]):
        walk(item["value"], ["value"])
        if quantitative_value and not any(p.startswith("/value/") for p in required):
            required["/value"] = "number"
    return required, descriptive


def occurrences(text, part):
    if not isinstance(text, str) or not isinstance(part, str) or not part:
        return []
    return [m.start() for m in re.finditer(re.escape(part), text)]


def selected_occurrence(text, part, entry, key, code):
    found = occurrences(text, part)
    if not found:
        raise ClaimError(code, part + " is not an exact substring at the declared source context.")
    chosen = entry.get(key)
    if chosen is None:
        if len(found) != 1:
            raise ClaimError("ambiguous_occurrence", "Repeated text needs an explicit zero-based " + key + ".")
        return found[0]
    if type(chosen) is not int or not 0 <= chosen < len(found):
        raise ClaimError("invalid_occurrence", key + " does not select an actual occurrence.")
    return found[chosen]


def source_context(entry, paragraphs):
    ev = entry.get("evidence")
    if not isinstance(ev, dict) or not all(isinstance(ev.get(k), str) and ev[k] for k in ("source_id", "paragraph_id", "quote")):
        raise ClaimError("field_evidence_shape", "Each field binding needs a source_id/paragraph_id/exact quote object.")
    texts = paragraphs.get((ev["source_id"], ev["paragraph_id"]), [])
    distinct = set(texts)
    if not distinct:
        raise ClaimError("unknown_field_source", "No paragraph exists at the cited source/paragraph pair.")
    if len(distinct) != 1:
        raise ClaimError("ambiguous_paragraph_version", "Conflicting text versions at this locator need disambiguation before quantity validation.")
    text = next(iter(distinct))
    quote_start = selected_occurrence(text, ev["quote"], entry, "quote_occurrence", "field_quote_not_found")
    context = entry.get("context")
    if not isinstance(context, str) or not context:
        raise ClaimError("missing_quantity_context", "Bind an exact, short source context containing the quantity and unit.")
    context_start = selected_occurrence(ev["quote"], context, entry, "context_occurrence", "field_context_not_found")
    literal = entry.get("literal")
    if not isinstance(literal, str) or not literal:
        raise ClaimError("field_literal", "literal must be an exact source string, not a rewritten numeric value.")
    start = selected_occurrence(context, literal, entry, "occurrence", "field_literal_not_found")
    source_start = quote_start + context_start + start
    return (ev, context, literal, (start, start + len(literal)),
            text, (source_start, source_start + len(literal)))


def parse_literal(literal, entry):
    text = normalized_number(literal)
    qualifier = entry.get("operator", "=")
    if qualifier not in {"=", "magnitude", "range", "plus_minus", "approx", "<", "<=", ">", ">="}:
        raise ClaimError("unsupported_operator", "Use an explicit supported numeric operator.")
    match = re.fullmatch(r"(?:approximately|about|approx\.?|~|≈)\s*(.+)", text, re.I)
    if match:
        if qualifier != "approx":
            raise ClaimError("missing_approximation", "An approximate source value requires operator='approx'.")
        return {"operator": "approx", "value": number(match.group(1))}
    match = re.fullmatch(r"(<=|>=|<|>|≤|≥)\s*(.+)", text)
    if match:
        op = {"≤": "<=", "≥": ">="}.get(match.group(1), match.group(1))
        if qualifier != op:
            raise ClaimError("operator_mismatch", "Source comparator and declared operator differ.")
        return {"operator": op, "value": number(match.group(2))}
    match = re.fullmatch(r"(" + NUMBER + r")\s*±\s*(" + NUMBER + r")", text)
    if match:
        if qualifier != "plus_minus":
            raise ClaimError("missing_plus_minus_operator", "Retain source ± notation explicitly; do not silently turn it into an exact scalar.")
        spread = number(match.group(2))
        if spread < 0:
            raise ClaimError("invalid_spread", "A stated ± spread cannot be negative.")
        return {"operator": "plus_minus", "value": number(match.group(1)), "spread": spread}
    match = re.fullmatch(r"(" + NUMBER + r")\s*(?:–|—|-|\bto\b)\s*(" + NUMBER + r")", text)
    if match:
        if qualifier != "range":
            raise ClaimError("missing_range_operator", "A source range requires operator='range'.")
        lo, hi = number(match.group(1)), number(match.group(2))
        if lo > hi:
            raise ClaimError("invalid_range", "Range lower bound exceeds upper bound.")
        return {"operator": "range", "lower": lo, "upper": hi}
    value = number(text)
    if qualifier in {"range", "plus_minus", "approx", "<", "<=", ">", ">="}:
        raise ClaimError("missing_source_operator", "The exact literal must retain its stated range/comparator/approximation.")
    return {"operator": qualifier, "value": value}


def complete_literal(context, literal, span, parsed):
    before, after = context[:span[0]], context[span[1]:]
    if ((before and (before[-1].isdigit() or before[-1] in ".⁰¹²³⁴⁵⁶⁷⁸⁹"))
        or (before and literal[0].isalpha() and before[-1].isalpha())
        or (after and literal[-1].isalpha() and after[0].isalpha())
        or re.search(r"\d[.,]$", before)
        or re.search(r"[+\-−﹣]\s*$", before)
        or re.search(r"\d[eE]\s*$", before)
        or (after and after[0].isdigit()) or re.match(r"[.,]\d", after)):
        raise ClaimError("partial_numeric_literal", "Numeric binding selects part of a larger number.")
    if re.match(r"\s*(?:[eE][+\-−﹣]?\d|[×x*]\s*10)|[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]", after):
        raise ClaimError("partial_numeric_literal", "Binding drops the source's exponent or multiplier.")
    if parsed["operator"] != "magnitude" and (re.search(r"(?:≈|~|\babout|\bapproximately|\bapprox\.?|[<>]=?|[≤≥])\s*$", before, re.I)
        or re.match(r"\s*(?:–|—|-|±|\bto\b)\s*[+\-]?\d", after)
        or re.search(r"\d\s*(?:–|—|-|±|\bto\b)\s*$", before)):
        raise ClaimError("omitted_numeric_qualifier", "Source qualification/range was dropped; retain it explicitly or state magnitude-only extraction.")


def same_clause(context, a, b):
    begin, end = min(a[1], b[1]), max(a[0], b[0])
    between = context[begin:end] if end >= begin else ""
    if re.search(r"[;!?\n]|(?<!\d)\.(?!\d)", between):
        return False
    # A second intervening quantity may own that unit; do not guess a shared unit.
    if NUMBER_RE.search(normalized_number(between)):
        return False
    words = re.findall(r"[A-Za-z]+", between)
    if len(words) > 4 or any(w.lower() in {"and", "but", "whereas", "while", "versus", "vs", "with", "at"} for w in words):
        return False
    return True


def unit_component(token):
    """Recognize dimensional continuations, including units not in conversion tables."""
    token = token.strip("()[]")
    match = re.fullmatch(r"([A-Za-zµμΩÅ°%]+)(?:\^?[+\-−]?\d+|[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)?", token)
    if not match:
        return False
    head = match.group(1)
    if normalize_unit(token) or normalize_unit(head) or head in SI_BASES or head in {"°C", "%"}:
        return True
    return any(head.startswith(p) and head[len(p):] in SI_BASES for p in SI_PREFIXES)


def complete_unit_literal(context, span):
    """A unit binding cannot discard its SI prefix or a compound dimension."""
    before, after = context[:span[0]], context[span[1]:]
    if before and (before[-1].isalpha() or before[-1].isdigit() and span[0] > 1 and context[span[0]-2].isalpha()
                   or before[-1] in "µμΩÅ°/^*·⋅×⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻−"):
        raise ClaimError("incomplete_unit_literal", "Unit literal drops a source prefix or preceding compound dimension.")
    if after and (after[0].isalpha() or after[0].isdigit() or after[0] in "µμΩÅ°/^*·⋅×⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻−"):
        raise ClaimError("incomplete_unit_literal", "Unit literal is a prefix of a longer source unit or dimension.")
    # Whitespace does not end a compound unit (e.g. g cm−2, mol L−1).
    suffix_text = after.lstrip(")]}" )
    prefix_text = before.rstrip()
    while prefix_text and prefix_text[-1] in "([{":
        prefix_text = prefix_text[:-1].rstrip()
    suffix = re.match(r"^(?:\s+|(?=[(\[]))(\S+)", suffix_text)
    prefix = re.search(r"(\S+)$", prefix_text)
    if suffix_text and suffix_text[0] in "/·⋅×*":
        raise ClaimError("incomplete_unit_literal", "Unit literal omits a dimension after a parenthesized source unit.")
    if suffix:
        token = suffix.group(1).rstrip(".,;:!?")
        if token in {"/", "·", "⋅", "×", "*", "per"} or unit_component(token):
            raise ClaimError("incomplete_unit_literal", "Unit literal omits a following source compound dimension.")
    if prefix:
        token = prefix.group(1).lstrip(",;:!?")
        if token in {"/", "·", "⋅", "×", "*", "per"} or unit_component(token):
            raise ClaimError("incomplete_unit_literal", "Unit literal omits a preceding source compound dimension.")
    # A multiplication period inside units differs from a sentence-ending period.
    if re.match(r"^\.\s*[^\s]+", after):
        token = re.match(r"^\.\s*([^\s]+)", after).group(1).rstrip(".,;:!?")
        if unit_component(token):
            raise ClaimError("incomplete_unit_literal", "Unit literal omits a dot-multiplied source dimension.")


def metric_context(item, context, span):
    """Bind a few explicitly named benchmark metrics to their own source clause."""
    def names(text):
        return {name for name, aliases in METRICS.items() if any(re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", text, re.I) for a in aliases)}
    targets = set()
    for key in ("metric_kind", "metric", "measurement_kind", "label"):
        if isinstance(item.get(key), str):
            targets.update(names(item[key]))
    if not targets:
        return
    boundaries = [(m.start(), m.end()) for m in re.finditer(r"[;!?\n]|(?<!\d)\.(?!\d)", context)]
    left = max([end for _, end in boundaries if end <= span[0]] or [0])
    right = min([start for start, _ in boundaries if start >= span[1]] or [len(context)])
    source = names(context[left:right])
    if len(targets) != 1 or source != targets:
        raise ClaimError("metric_context_mismatch", "Named metric is absent, ambiguous or different in this quantity's source clause; use a narrower correct context.")


def unit_in_context(context, unit_literal, numeric_span, occurrence=None):
    if not isinstance(unit_literal, str) or not unit_literal:
        raise ClaimError("missing_source_unit", "A declared/inferred physical unit needs its exact source unit literal.")
    positions = occurrences(context, unit_literal)
    if not positions:
        raise ClaimError("source_unit_not_found", "Unit literal is absent from the same quantity context.")
    valid, partial = [], []
    for p in positions:
        candidate = (p, p + len(unit_literal))
        try:
            complete_unit_literal(context, candidate)
        except ClaimError:
            partial.append(candidate)
            continue
        if same_clause(context, numeric_span, candidate):
            valid.append(candidate)
    if occurrence is not None:
        if type(occurrence) is not int or not 0 <= occurrence < len(positions):
            raise ClaimError("invalid_occurrence", "unit_occurrence does not identify a source occurrence.")
        candidate = (positions[occurrence], positions[occurrence] + len(unit_literal))
        if candidate in partial:
            raise ClaimError("incomplete_unit_literal", "Selected unit occurrence is a truncated source unit.")
        if candidate not in valid:
            raise ClaimError("quantity_unit_context", "Unit is separated from the value by a clause or another quantity.")
        return candidate
    if len(valid) != 1:
        if not valid and partial:
            raise ClaimError("incomplete_unit_literal", "Unit matches only as a substring of a larger source unit.")
        raise ClaimError("quantity_unit_context", "Quantity/unit pairing is absent or ambiguous; supply an explicit occurrence or narrower context.")
    return valid[0]


def convert(parsed, entry, context, span, inferred_unit, stats, source_text, source_span):
    def check_source_unit():
        unit_span = unit_in_context(context, entry.get("unit_literal"), span, entry.get("unit_occurrence"))
        offset = source_span[0] - span[0]
        complete_unit_literal(source_text, (offset + unit_span[0], offset + unit_span[1]))

    conversion = entry.get("conversion")
    if conversion is None:
        expected_unit = inferred_unit
        if expected_unit:
            literal = entry.get("unit_literal")
            check_source_unit()
            if normalize_unit(literal) != normalize_unit(expected_unit):
                raise ClaimError("condition_unit_mismatch", "Condition field's physical unit does not match the source unit.")
        return parsed
    if not isinstance(conversion, dict) or set(conversion) != {"from_unit", "to_unit", "original_value", "original_unit"}:
        raise ClaimError("conversion_shape", "Conversion requires original_value/original_unit/from_unit/to_unit only; factors are fixed by code.")
    source_unit, target_unit = normalize_unit(conversion["from_unit"]), normalize_unit(conversion["to_unit"])
    if not source_unit or not target_unit or (source_unit, target_unit) not in CONVERSIONS:
        raise ClaimError("unsupported_conversion", "No allowlisted deterministic conversion exists for these units.")
    if normalize_unit(conversion["original_unit"]) != source_unit or normalize_unit(entry.get("unit_literal")) != source_unit:
        raise ClaimError("conversion_original_unit", "Original/source unit does not match conversion from_unit.")
    check_source_unit()
    if parsed["operator"] in {"range", "plus_minus"}:
        raise ClaimError("unsupported_conversion", "Range/± conversions are not supported; retain the original qualified quantity.")
    if number(conversion["original_value"]) != parsed["value"]:
        raise ClaimError("conversion_original_value", "Conversion's original value differs from the source literal.")
    if inferred_unit and normalize_unit(inferred_unit) != target_unit:
        raise ClaimError("conversion_target_unit", "Converted unit does not match this condition field.")
    factor, offset = [Decimal(v) for v in CONVERSIONS[(source_unit, target_unit)]]
    output = dict(parsed)
    output["value"] = parsed["value"] * factor + offset
    stats["conversions_checked"] += 1
    return output


def compare_value(actual, parsed, item, field):
    op = parsed["operator"]
    if field == "/reported_value" and isinstance(actual, str) and op not in {"=", "magnitude"}:
        reparsed = parse_literal(actual, {"operator": op})
        if reparsed != parsed:
            raise ClaimError("numeric_value_mismatch", "reported_value does not preserve the original qualified numeric value.")
        return
    if op == "range":
        if not isinstance(actual, dict) or actual.get("operator") != "range" or set(actual) - {"operator", "lower", "upper"}:
            raise ClaimError("range_shape", "Represent source ranges as {operator:'range',lower:...,upper:...}.")
        if number(actual.get("lower")) != parsed["lower"] or number(actual.get("upper")) != parsed["upper"]:
            raise ClaimError("numeric_value_mismatch", "Range bounds differ from the exact source literal.")
    elif op == "plus_minus":
        if not isinstance(actual, dict) or actual.get("operator") != "plus_minus" or set(actual) - {"operator", "value", "spread"}:
            raise ClaimError("plus_minus_shape", "Represent ± source notation as {operator:'plus_minus',value:...,spread:...} without inventing statistical meaning.")
        if number(actual.get("value")) != parsed["value"] or number(actual.get("spread")) != parsed["spread"]:
            raise ClaimError("numeric_value_mismatch", "Center/spread differs from the stated source ± notation.")
    elif op not in {"=", "magnitude"}:
        if not isinstance(actual, dict) or actual.get("operator") != op or set(actual) - {"operator", "value"}:
            raise ClaimError("qualified_value_shape", "Approximate/comparator quantities must retain operator and value in the graph field.")
        if number(actual.get("value")) != parsed["value"]:
            raise ClaimError("numeric_value_mismatch", "Qualified numeric value differs from the source literal.")
    else:
        actual_value = actual.get("value") if isinstance(actual, dict) and actual.get("operator") == "=" else actual
        if number(actual_value) != parsed["value"]:
            raise ClaimError("numeric_value_mismatch", "Graph value differs from the complete source numeric literal.")


def audit_claims(corpus, graph, strict=True):
    """Return mechanical field-support errors; strict=False only relaxes missing bindings."""
    errors, warnings, unverified, semantic = [], [], [], []
    stats = {"required_fields": 0, "verified_fields": 0, "bindings_checked": 0, "numeric_fields": 0,
             "unit_fields": 0, "normalized_unit_fields": 0, "verbatim_unit_fields": 0, "conversions_checked": 0}
    def issue(code, item, detail, missing=False):
        record = {"code": code, "item": item, "detail": detail}
        (warnings if missing and not strict else errors).append(record)
    if not isinstance(corpus, dict) or not isinstance(graph, dict):
        issue("claim_input_shape", "graph/corpus", "Numeric support checking needs corpus and graph objects.")
        return {"errors": errors, "warnings": warnings, "stats": stats, "coverage": {"complete": False}}
    paragraphs = {}
    for p in corpus.get("paragraphs", []):
        if isinstance(p, dict) and all(isinstance(p.get(k), str) for k in ("source_id", "paragraph_id", "text")):
            paragraphs.setdefault((p["source_id"], p["paragraph_id"]), []).append(p["text"])
    for kind in ("nodes", "edges"):
        records = graph.get(kind, [])
        if not isinstance(records, list):
            continue
        for index, item in enumerate(records):
            if not isinstance(item, dict):
                continue
            name = kind + "[" + str(item.get("id", index)) + "]"
            required, descriptive = expected_fields(item)
            semantic.extend(dict(row, item=name) for row in descriptive)
            stats["required_fields"] += len(required)
            bindings = item.get("field_evidence", [])
            if not isinstance(bindings, list):
                issue("field_evidence_shape", name, "field_evidence must be a list.")
                bindings = []
            by_field = {}
            for binding in bindings:
                if not isinstance(binding, dict):
                    issue("field_evidence_shape", name, "Field binding must be an object.")
                    continue
                field = binding.get("field")
                if not isinstance(field, str):
                    issue("field_pointer", name, "Binding needs a string field pointer.")
                    continue
                by_field.setdefault(field, []).append(binding)
            valid_numeric, supported, unit_modes = {}, set(), {}
            for field, entries in by_field.items():
                for entry in entries:
                    loc = name + field
                    stats["bindings_checked"] += 1
                    try:
                        actual = at_pointer(item, field)
                        typ = entry.get("kind", required.get(field))
                        if typ not in {"number", "unit"}:
                            raise ClaimError("unsupported_binding_kind", "Use number or unit field bindings only.")
                        if typ == "unit":
                            continue
                        if field not in required and not (is_number(actual) or quantity(actual)):
                            raise ClaimError("non_numeric_binding", "Numeric binding targets a nonnumeric field.")
                        ev, context, literal, span, source_text, source_span = source_context(entry, paragraphs)
                        if field == "/reported_value":
                            if not isinstance(actual, str):
                                raise ClaimError("reported_value_shape", "reported_value preserves the source's printed numeric literal as text.")
                            if " ".join(unicodedata.normalize("NFC", actual).split()) != " ".join(unicodedata.normalize("NFC", literal).split()):
                                raise ClaimError("reported_value_transcription", "reported_value changes the source's original notation or printed precision.")
                        parsed = parse_literal(literal, entry)
                        # A short quote/context cannot hide the original token's
                        # sign, digits, exponent, comparator or range endpoint.
                        complete_literal(source_text, literal, source_span, parsed)
                        metric_context(item, context, span)
                        key = field.rsplit("/", 1)[-1].replace("~1", "/")
                        parsed = convert(parsed, entry, context, span, PHYSICAL_KEYS.get(key), stats, source_text, source_span)
                        compare_value(actual, parsed, item, field)
                        valid_numeric.setdefault(field, []).append((entry, ev, context, span))
                        supported.add(field)
                    except (ClaimError, TypeError, KeyError) as exc:
                        issue(getattr(exc, "code", "numeric_binding_shape"), loc, str(exc))
            for field, entries in by_field.items():
                for entry in entries:
                    if entry.get("kind", required.get(field)) != "unit":
                        continue
                    loc = name + field
                    try:
                        actual = at_pointer(item, field)
                        ev, context, literal, unit_span, source_text, source_span = source_context(entry, paragraphs)
                        complete_unit_literal(source_text, source_span)
                        source_unit, target_unit = normalize_unit(literal), normalize_unit(actual)
                        matches_unit, mode = unit_match(actual, literal)
                        quantity_field = entry.get("quantity_field", "/value")
                        matches = [row for row in valid_numeric.get(quantity_field, []) if row[1] == ev and row[2] == context]
                        if not matches:
                            raise ClaimError("unit_without_quantity", "Unit must be tied to a valid numeric binding in the SAME exact source context.")
                        paired = False
                        for number_entry, _, _, number_span in matches:
                            if not same_clause(context, number_span, unit_span):
                                continue
                            conversion = number_entry.get("conversion")
                            if conversion:
                                paired = normalize_unit(conversion["from_unit"]) == source_unit and normalize_unit(conversion["to_unit"]) == target_unit
                            else:
                                paired = matches_unit
                            if paired:
                                break
                        if not paired:
                            raise ClaimError("quantity_unit_mismatch", "Declared unit differs from the source quantity's unit, or belongs to another clause/number.")
                        supported.add(field)
                        unit_modes[field] = "normalized" if conversion else mode
                    except (ClaimError, TypeError, KeyError) as exc:
                        issue(getattr(exc, "code", "unit_binding_shape"), loc, str(exc))
            for field, typ in required.items():
                if field not in by_field:
                    issue("missing_field_evidence", name + field, "Numeric/unit field needs an explicit exact-source binding.", missing=True)
                if field not in supported:
                    unverified.append({"item": name, "field": field, "reason": "missing or invalid exact-source support"})
                else:
                    stats["verified_fields"] += 1
                    stats["numeric_fields" if typ == "number" else "unit_fields"] += 1
                    if typ == "unit":
                        stats["normalized_unit_fields" if unit_modes.get(field) == "normalized" else "verbatim_unit_fields"] += 1
            if "/value" in required and item.get("unit") is None:
                if item.get("quantity_kind") not in DIMENSIONLESS:
                    issue("missing_quantity_unit", name, "Declare the quantity's unit or an explicit count/ordinal/dimensionless quantity_kind.", missing=True)
                else:
                    warnings.append({"code": "dimensionless_scope_requires_review", "item": name,
                                     "detail": "Numeric support is checked; the claimed count/ordinal scale still requires semantic review."})
    return {"errors": errors, "warnings": warnings, "stats": stats,
            "coverage": {"complete": not unverified and not errors,
                         "unverified_fields": unverified, "semantically_unverified_conditions": semantic},
            "verified_scope": "Exact field values, source clauses, supported units and allowlisted conversions only; no general relation entailment or scientific identity proof."}
