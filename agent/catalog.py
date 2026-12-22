"""Load the generated Excel workbook — the agent's only source of product facts.

The agent never reads the PDFs and never keeps its own product table: everything below
is rebuilt from the Evidence, Catalog and Quality Review sheets at start-up.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import load_workbook

DEFAULT_WORKBOOK = (
    Path(__file__).resolve().parents[1] / "output" / "Rapidflare_NVIDIA_Marketplace_Catalog.xlsx"
)


@dataclass
class Ev:
    evidence_id: str
    product_id: str
    attribute_id: str
    attribute: str
    mode: str
    value: object
    unit: str | None
    raw_label: str
    raw_value: str
    file: str
    page: int | None
    excerpt: str
    qualifiers: list[str]
    method: str
    review_status: str
    support: list[str] = field(default_factory=list)

    def cite(self) -> dict:
        return {
            "evidence_id": self.evidence_id,
            "product_id": self.product_id,
            "attribute_id": self.attribute_id,
            "support": self.support,
            "file": self.file,
            "page": self.page,
            "original": f"{self.raw_label}: {self.raw_value}",
            "method": self.method,
            "review_status": self.review_status,
            "qualifiers": self.qualifiers,
        }


@dataclass
class ProductRec:
    product_id: str
    name: str
    category: str | None
    facts: dict[str, list[Ev]] = field(default_factory=lambda: defaultdict(list))
    issues: list[dict] = field(default_factory=list)

    def fact(self, attr: str, mode: str | None = None) -> Ev | None:
        cands = self.facts.get(attr, [])
        if mode is None:
            for m in ("Default", "Base"):
                for e in cands:
                    if e.mode == m:
                        return e
            return cands[0] if cands else None
        for e in cands:
            if e.mode == mode:
                return e
        # Mode-independent attributes are stored once as 'Default'.
        for e in cands:
            if e.mode == "Default":
                return e
        return None

    def val(self, attr: str, mode: str | None = None):
        e = self.fact(attr, mode)
        return None if e is None else e.value

    @property
    def modes(self) -> list[str]:
        ms = {e.mode for evs in self.facts.values() for e in evs if e.mode not in ("Default",)}
        return sorted(ms) if ms else ["Default"]


class Catalog:
    def __init__(self, path: Path = DEFAULT_WORKBOOK):
        self.path = Path(path)

        wb = load_workbook(self.path, read_only=True, data_only=True)
        self.products: dict[str, ProductRec] = {}
        self.evidence: dict[str, Ev] = {}

        rows = wb["Catalog"].iter_rows(values_only=True)
        header = next(rows)
        for r in rows:
            d = dict(zip(header, r))
            self.products[d["Product ID"]] = ProductRec(
                d["Product ID"], d["Product name"], d["Product category"]
            )

        rows = wb["Evidence"].iter_rows(values_only=True)
        header = next(rows)
        for r in rows:
            d = dict(zip(header, r))
            v = d["Value (number)"] if d["Value (number)"] is not None else d["Value (text)"]
            if v == "Yes":
                v = True
            elif v == "No":
                v = False
            if v is None:
                continue
            e = Ev(
                d["Evidence ID"],
                d["Product ID"],
                d["Attribute ID"],
                d["Attribute"],
                d["Mode"],
                v,
                d["Unit"],
                d["Original label"],
                str(d["Original value"]),
                d["Datasheet file"],
                d["PDF page"],
                d["Source excerpt"],
                [q for q in (d["Qualifiers / conditions"] or "").split("\n") if q],
                d["Extraction method"],
                d["Review status"],
                (d.get("Supporting evidence") or "").split(", ") if d.get("Supporting evidence") else [],
            )
            self.evidence[e.evidence_id] = e
            self.products[e.product_id].facts[e.attribute_id].append(e)

        ws = wb["Quality Review"]
        in_register = False
        for r in ws.iter_rows(values_only=True):
            if r[0] == "Issue #":
                in_register = True
                continue
            if in_register and r[0]:
                pid = r[3]
                if pid in self.products:
                    self.products[pid].issues.append(
                        {
                            "id": r[0],
                            "severity": r[1],
                            "type": r[2],
                            "attribute": r[4],
                            "message": r[5],
                            "where": r[6],
                        }
                    )
        self.documents = {r[0]: r[1] for r in wb["Documents"].iter_rows(min_row=2, values_only=True)}
        dd = wb["Data Dictionary"]
        rows = dd.iter_rows(values_only=True)
        h = next(rows)
        self.dictionary = {d["Attribute ID"]: d for d in (dict(zip(h, r)) for r in rows)}
        # Generated timestamps, output paths and ZIP metadata do not change product evidence.
        canonical = [
            self.documents,
            self.dictionary,
            [vars(e) for e in self.evidence.values()],
            [(p.product_id, p.name, p.category, p.issues) for p in self.products.values()],
        ]
        self.snapshot = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
        wb.close()
