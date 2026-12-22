"""Deterministic value parsers.

Every parser takes the raw cell text exactly as it appears in the PDF and returns a
`Parsed` result or raises `ParseError`. Parsers never guess: if the text does not match
the expected shape, the value is rejected and surfaced as a parse error in the quality
review instead of being coerced.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DASHES = "\\-\u2013\u2014\u2212"  # hyphen (escaped for use in a character class), en dash, em dash, minus
_NUM = r"[-−]?\d[\d,]*(?:\.\d+)?|[-−]?\.\d+"


class ParseError(ValueError):
    pass


@dataclass
class Parsed:
    value: object
    unit: str | None = None
    qualifiers: list[str] = field(default_factory=list)


def clean(text: str) -> str:
    """Collapse cell line-wraps and repeated whitespace. Does not alter characters."""
    return re.sub(r"\s+", " ", (text or "").replace("\n", " ")).strip()


def to_number(token: str) -> float | int:
    if "," in token and not re.fullmatch(r"[-−]?\d{1,3}(,\d{3})+(\.\d+)?", token):
        raise ParseError(f"ambiguous comma grouping: {token!r}")
    t = token.replace("−", "-").replace(",", "").strip()
    if not re.fullmatch(r"-?\d*\.?\d+", t):
        raise ParseError(f"not a number: {token!r}")
    v = float(t)
    return int(v) if v.is_integer() and "." not in t else v


# Comparison operators that change the meaning of a value. They are kept as qualifiers,
# never dropped, and the value is marked for review.
_OPERATORS = {
    "≥": "at least (≥)",
    ">=": "at least (≥)",
    "≤": "at most (≤)",
    "<=": "at most (≤)",
    "±": "tolerance (±)",
    "+/-": "tolerance (±)",
    "up to": "maximum ('up to')",
    ">": "greater than (>)",
    "<": "less than (<)",
    "~": "approximate (~)",
}


def _strip_operator(text: str) -> tuple[str, list[str]]:
    quals = []
    t = text.strip()
    for op, meaning in sorted(_OPERATORS.items(), key=lambda kv: -len(kv[0])):
        if t.lower().startswith(op):
            quals.append(f"operator: {meaning}")
            t = t[len(op) :].strip()
            break
    return t, quals


UNIT_ALIASES = {
    "w": "W",
    "v": "V",
    "vdc": "V",
    "gb": "GB",
    "tb": "TB",
    "mb": "MB",
    "g": "g",
    "kg": "kg",
    "°c": "°C",
    "c": "°C",
    "℃": "°C",
    "tops": "TOPS",
    "tflops": "TFLOPS",
    "gflops": "GFLOPS",
    "gb/s": "GB/s",
    "mm": "mm",
}
# Conversions into the canonical unit of each family.
CONVERT = {
    ("TB", "GB"): 1000,
    ("MB", "GB"): 0.001,
    ("kg", "g"): 1000,
    ("GFLOPS", "TFLOPS"): 0.001,
}


def _canon_unit(u: str | None) -> str | None:
    if u is None:
        return None
    if re.search(r"[kKmMgGtT]b", u):
        raise ParseError(f"bit and byte units cannot be interchanged: {u!r}")
    key = u.strip().lower().replace(" ", "")
    return UNIT_ALIASES.get(key, u.strip())


def _convert(value, unit_from, unit_to):
    if unit_from == unit_to or unit_from is None:
        return value
    f = CONVERT.get((unit_from, unit_to))
    if f is None:
        raise ParseError(f"unit {unit_from!r} cannot be converted to {unit_to!r}")
    out = value * f
    return round(out, 6)


def parse_quantity(text: str, unit: str, *, unit_optional: bool = False) -> Parsed:
    """'15 W', '1,792', '204.8', '-20 °C', '2,070 TFLOPS'."""
    t, quals = _strip_operator(clean(text))
    m = re.fullmatch(rf"({_NUM})\s*([A-Za-z°℃/]+)?", t)
    if not m:
        raise ParseError(f"expected a single {unit} quantity, got {text!r}")
    num = to_number(m.group(1))
    u = _canon_unit(m.group(2))
    if u is None and not unit_optional:
        quals.append(f"unit not printed in value; taken from label as {unit}")
    num = _convert(num, u or unit, unit)
    return Parsed(num, unit, quals)


def parse_integer(text: str) -> Parsed:
    t, quals = _strip_operator(clean(text))
    if not re.fullmatch(r"\d[\d,]*", t):
        raise ParseError(f"expected an integer count, got {text!r}")
    return Parsed(to_number(t), None, quals)


def parse_range(text: str, unit: str) -> tuple[Parsed, Parsed]:
    """'15–40 W', '12–24 V', '8~35V', '-25 to 80 °C'. Returns (min, max)."""
    t = clean(text)
    m = re.fullmatch(rf"({_NUM})\s*([A-Za-z°℃]+)?\s*(?:[{DASHES}~]|to)\s*({_NUM})\s*([A-Za-z°℃]+)?", t)
    if not m:
        raise ParseError(f"expected a {unit} range, got {text!r}")
    lo, hi = to_number(m.group(1)), to_number(m.group(3))
    left, right = _canon_unit(m.group(2)), _canon_unit(m.group(4))
    lo = _convert(lo, left or right or unit, unit)
    hi = _convert(hi, right or left or unit, unit)
    if lo > hi:
        raise ParseError(f"range minimum exceeds maximum in {text!r}")
    return Parsed(lo, unit), Parsed(hi, unit)


def parse_flag(text: str) -> Parsed:
    """'Yes' -> True, 'No' -> False. Anything else is rejected rather than guessed."""
    t = clean(text).lower()
    if t in {"yes", "y", "true", "supported"}:
        return Parsed(True)
    if t in {"no", "n", "false", "not supported", "none"}:
        return Parsed(False)
    raise ParseError(f"expected Yes/No, got {text!r}")


def parse_text(text: str) -> Parsed:
    t = clean(text)
    if not t:
        raise ParseError("empty value")
    return Parsed(t)


def parse_list(text: str) -> Parsed:
    t = clean(text)
    items = [i.strip() for i in t.split(",") if i.strip()]
    if not items:
        raise ParseError("empty list")
    return Parsed("; ".join(items))


def parse_dimensions(text: str) -> tuple[Parsed, Parsed, Parsed]:
    """'155 × 159 × 57 mm' -> three values in the order printed (axis order is not standardised)."""
    t = clean(text)
    m = re.fullmatch(rf"({_NUM})\s*[×xX*]\s*({_NUM})\s*[×xX*]\s*({_NUM})\s*(mm|cm)?", t)
    if not m:
        raise ParseError(f"expected 'a × b × c mm', got {text!r}")
    factor = 10 if (m.group(4) or "mm") == "cm" else 1
    return tuple(Parsed(to_number(m.group(i)) * factor, "mm") for i in (1, 2, 3))  # type: ignore[return-value]


def parse_ethernet_speed(text: str) -> Parsed:
    """'1GbE' -> 1 (Gbps), '25GbE' -> 25, '100 Mbps' -> 0.1, '2.5GbE' -> 2.5."""
    t = clean(text)
    m = re.fullmatch(rf"({_NUM})\s*(GbE|Gbps|Gb/s|G|MbE|Mbps|Mb/s)", t, flags=re.I)
    if not m:
        raise ParseError(f"expected an Ethernet speed, got {text!r}")
    v = to_number(m.group(1))
    if m.group(2).lower().startswith("m"):
        v = v / 1000
    return Parsed(v, "Gbps")


def parse_pcie_gen(text: str) -> Parsed:
    t = clean(text)
    m = re.fullmatch(r"(?:Gen\s*)?(\d)", t, flags=re.I)
    if not m:
        raise ParseError(f"expected a PCIe generation, got {text!r}")
    return Parsed(int(m.group(1)), "gen")


def parse_basis(text: str) -> Parsed:
    """'INT8 TOPS (sparse, Base)' -> 'INT8; sparse' with mode hint kept as qualifier."""
    t = clean(text)
    m = re.fullmatch(r"(INT4|INT8|FP4|FP8|FP16|FP32|BF16)\s+(TOPS|TFLOPS)\s*(?:\((.*)\))?", t, flags=re.I)
    if not m:
        raise ParseError(f"unrecognised AI performance basis {text!r}")
    precision = m.group(1).upper()
    extras = [e.strip().lower() for e in (m.group(3) or "").split(",") if e.strip()]
    sparsity = next((e for e in extras if e in {"sparse", "dense"}), "sparsity not stated")
    quals = [f"applies to: {e}" for e in extras if e not in {"sparse", "dense"}]
    return Parsed(f"{precision}; {sparsity}", None, quals)
