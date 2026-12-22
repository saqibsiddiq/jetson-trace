"""Deterministic regular-expression rules over the free-text summary paragraph.

The summary is marketing-style prose, so it is treated as lower-trust than the spec
table. Rules here only:
  * attach qualifiers (precision, sparsity, 'optional') to table values,
  * capture a few facts that only exist in prose (FP16 figure, base module, P/N), always
    flagged needs_review,
  * raise review warnings (price text, figures with no table counterpart).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import to_number

PRECISIONS = "INT4|INT8|FP4|FP8|FP16|FP32|BF16"


@dataclass
class PerfMention:
    value: float
    unit: str  # TOPS | TFLOPS | GFLOPS
    precision: str | None
    sparsity: str | None  # sparse | dense | None
    mode_hint: str | None
    excerpt: str


def perf_mentions(summary: str) -> list[PerfMention]:
    out: list[PerfMention] = []
    # "up to 275 INT8 TOPS (sparse)", "2070 FP4 TFLOPS (sparse)", "67 INT8 TOPS (Super mode)", "117 TOPS"
    for m in re.finditer(
        rf"(?P<num>\d[\d,]*(?:\.\d+)?)\s+(?:(?P<prec>{PRECISIONS})\s+)?(?P<unit>TOPS|TFLOPS|GFLOPS)\b"
        rf"(?:\s+(?P<prec2>{PRECISIONS})\b)?(?:\s*\((?P<paren>[^)]*)\))?",
        summary,
    ):
        paren = (m.group("paren") or "").lower()
        sparsity = "sparse" if "sparse" in paren else "dense" if "dense" in paren else None
        mode = "Super" if "super" in paren else None
        out.append(
            PerfMention(
                value=to_number(m.group("num")),
                unit=m.group("unit"),
                precision=m.group("prec") or m.group("prec2"),
                sparsity=sparsity,
                mode_hint=mode,
                excerpt=m.group(0),
            )
        )
    # "(67 TOPS Super mode)" / "117 TOPS," without precision are caught above with precision None.
    return out


OPTIONAL_FEATURES = {
    "poe": r"PoE",
    "wifi_bt": r"Wi-?Fi|Bluetooth",
    "cellular": r"5G|4G|LTE",
    "can_bus": r"CAN",
    "onboard_storage_gb": r"NVMe|eMMC|SSD",
}


def clause(summary: str, start: int, end: int) -> str:
    """The comma/semicolon-delimited clause around a match, for readable evidence excerpts."""
    left = max(summary.rfind(",", 0, start), summary.rfind(";", 0, start)) + 1
    rights = [i for i in (summary.find(",", end), summary.find(";", end)) if i != -1]
    right = min(rights) if rights else len(summary)
    return summary[left:right].strip()


def optional_markers(summary: str) -> list[tuple[str, str]]:
    """Return (attribute_id, excerpt) for features the summary marks as optional, e.g. '(PoE opt)'."""
    hits = []
    for attr, pat in OPTIONAL_FEATURES.items():
        for rx in (rf"\b(?:{pat})\b\s*\(?\s*(?:opt|optional)\b\.?\)?", rf"\boptional\s+(?:{pat})\b"):
            for m in re.finditer(rx, summary, flags=re.I):
                hits.append((attr, clause(summary, m.start(), m.end())))
    return hits


# Words indicating that a headline figure may depend on an optional component or configuration.
# Only accelerator add-ons can change a headline AI figure, so the rule is limited to dGPU wording.
# Negated mentions ("no dGPU support") are ignored: they cannot make a figure depend on a dGPU.
CONFIG_DEPENDENCY = r"\b(?:dGPU|discrete GPU)\b"
NEGATION = re.compile(r"\b(?:no|not|non)\s+(?:\w+\s+)?$", re.I)


def configuration_dependencies(summary: str) -> list[str]:
    out = []
    for m in re.finditer(CONFIG_DEPENDENCY, summary, flags=re.I):
        if NEGATION.search(summary[max(0, m.start() - 20) : m.start()]):
            continue
        out.append(clause(summary, m.start(), m.end()))
    return out


def built_on_module(summary: str) -> str | None:
    m = re.search(r"\bbuilt on (?:the |an? )?(?P<name>[A-Z][\w\- ]{2,40}?) module\b", summary)
    return m.group("name").strip() if m else None


def part_numbers(summary: str) -> list[str]:
    return re.findall(r"P/N\s*:?\s*([0-9A-Z][0-9A-Z\-]{5,})", summary)


def prices(summary: str) -> list[str]:
    return re.findall(r"(?:US)?\$\s?\d[\d,]*(?:\.\d{2})?", summary)
