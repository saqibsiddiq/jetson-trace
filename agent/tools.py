"""Deterministic agent tools. The LLM decides WHICH tool to call; these functions decide
WHAT is true. Every value returned carries its evidence (file + page + original text).

Constraint evaluation uses three outcomes per requirement:
  PASS    — the evidence explicitly satisfies the requirement
  FAIL    — the evidence explicitly violates it
  UNKNOWN — the evidence is missing, optional, conditional on an unstated configuration,
            or measured on a basis that cannot be compared
A product is a 'Verified match' only if every requirement PASSes in ONE operating mode.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .catalog import Catalog, Ev, ProductRec

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
VERIFIED, CONFIRM, EXCLUDED = "Verified match", "Potential match — confirm", "Excluded"

SYSTEM_LEVEL = {
    "system_max_power_w",
    "input_voltage_min_v",
    "input_voltage_max_v",
    "operating_temp_min_c",
    "operating_temp_max_c",
    "cooling",
    "ethernet_ports",
    "usb_ports",
    "poe",
    "poe_ports",
    "weight_g",
    "ip_rating",
    "onboard_storage_gb",
    "mipi_camera_inputs",
    "gmsl_camera_inputs",
    "can_bus",
    "can_ports",
    "certifications",
    "serial_ports",
    "max_ethernet_speed_gbps",
}


def _fmt(v, unit=None) -> str:
    if v is True:
        return "Yes"
    if v is False:
        return "No"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (int, float)):
        s = f"{v:,}" if abs(v) >= 1000 else str(v)
        return (
            f"{s} {unit}"
            if unit
            and unit not in ("cores", "ports", "gen", "inputs", "slots", "channels", "engines", "bays")
            else s
        )
    return str(v)


def _blocking_qualifiers(e: Ev) -> list[str]:
    return [
        q
        for q in e.qualifiers
        if any(
            t in q.lower()
            for t in ("optional", "conflict", "configuration-dependent", "operator:", "condition:")
        )
    ]


class Tools:
    def __init__(self, catalog: Catalog):
        self.c = catalog

    # ------------------------------------------------------------------ lookup tools
    def catalog_overview(self) -> dict:
        """All products with category, family and installed module — for orientation."""
        out = []
        for p in self.c.products.values():
            out.append(
                {
                    "product_id": p.product_id,
                    "name": p.name,
                    "category": p.category,
                    "manufacturer": p.val("manufacturer"),
                    "platform": p.val("platform"),
                    "family": p.val("module_family"),
                    "installed_module": p.val("installed_module"),
                    "lifecycle": p.val("lifecycle_status"),
                }
            )
        return {
            "products": out,
            "count": len(out),
            "note": "Catalog built from supplied datasheets only. Price, stock and lead time are not in the catalog.",
        }

    def search_products(self, query: str) -> dict:
        def norm(s):
            return re.sub(r"[^a-z0-9]", "", s.lower())

        def tokens(s):
            return set(re.findall(r"[a-z0-9]+", s.lower()))

        qt = tokens(query)
        scored = []
        for p in self.c.products.values():
            maker = p.val("manufacturer") or p.product_id.split("-")[0]
            names = [
                p.name,
                f"{maker} {p.name}",
                p.product_id,
                p.name.removeprefix("Jetson "),
                p.val("part_number") or "",
            ]
            hay = " ".join(
                names
                + [p.val(a) or "" for a in ("platform", "module_family", "product_line", "installed_module")]
            )
            exact = bool(qt) and norm(query) in {norm(n) for n in names}
            hits = len(qt & tokens(hay))
            if hits or exact:
                scored.append((exact, 1 if exact else hits / len(qt), p))
        scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
        res = [
            {
                "product_id": p.product_id,
                "name": p.name,
                "category": p.category,
                "exact_name_match": ex,
                "token_overlap": round(sc, 2),
            }
            for ex, sc, p in scored
        ]
        note = None
        if not any(r["exact_name_match"] for r in res):
            note = (
                "No product with exactly this name is in the catalog. Do not assume a similarly named product "
                "has the same specifications (e.g. 8GB vs 16GB variants differ)."
            )
        return {"query": query, "matches": res, "note": note}

    def get_product_specs(self, product_id: str, attributes: list[str] | None = None) -> dict:
        p = self.c.products.get(product_id)
        if p is None:
            return {"error": f"Unknown product_id '{product_id}'. Use search_products first."}
        standard = [a for a in self.c.dictionary if a != "product_summary" and not a.startswith("extra:")]
        extras = [a for a in p.facts if a.startswith("extra:")]
        attrs = attributes or standard + extras
        if set(attrs) - self.c.dictionary.keys():
            return {"error": "Unknown specification field. Use search_specs to find a spec by name.",
                    "available": standard}
        specs, not_stated = [], []
        for a in attrs:
            evs = p.facts.get(a, [])
            if not evs:
                if not a.startswith("extra:"):
                    not_stated.append(a)
                continue
            for e in evs:
                specs.append(
                    {
                        "attribute": a,
                        "name": e.attribute,
                        "mode": e.mode,
                        "value": _fmt(e.value, e.unit),
                        "raw_value": e.value,
                        "unit": e.unit,
                        **({"additional_spec": "value as printed; not mapped to a standard field"}
                           if a.startswith("extra:") else {}),
                        **e.cite(),
                    }
                )
        return {
            "product_id": p.product_id,
            "name": p.name,
            "category": p.category,
            "specs": specs,
            "no_structured_value": not_stated,
            "summary_text_UNTRUSTED": (p.val("product_summary") or ""),
            "review_issues": p.issues,
            "rules": "Blank means no structured value. Check prose and applicability. "
            "Summary text is marketing prose; prefer spec-table values (method=table_cell).",
        }

    def search_specs(self, query: str, product_ids: list[str] | None = None) -> dict:
        """Find a specification by name (or a value such as a certification) across products, including
        additional specs that have no standard field. Deterministic text matching only."""
        q = re.sub(r"[^a-z0-9 ]", " ", str(query).lower()).split()
        if not q:
            return {"error": "Give a spec name to search for, e.g. 'MTBF' or 'operating temperature'."}
        scope = [self.c.products[p] for p in (product_ids or self.c.products) if p in self.c.products]
        def norm(t):
            return re.sub(r"[^a-z0-9 ]", " ", str(t).lower())
        named = []
        for aid, d in self.c.dictionary.items():
            if aid == "product_summary":
                continue
            hay = norm(f"{d.get('Column name', '')} {aid.replace('_', ' ').replace('extra:', '').replace('-', ' ')}").split()
            def tok(t, hay=hay):
                return any(h == t or h.startswith(t) or (len(h) >= 4 and t.startswith(h)) for h in hay)
            if all(tok(t) for t in q):
                named.append(aid)
        hits, by_value = [], []
        for p in scope:
            for aid in named:
                for e in p.facts.get(aid, []):
                    hits.append({"product_id": p.product_id, "product": p.name, "spec": e.attribute,
                                 "mode": e.mode, "value": _fmt(e.value, e.unit), "evidence_id": e.evidence_id,
                                 "additional_spec": aid.startswith("extra:")})
            if not named or len(hits) < 3:
                for aid, evs in p.facts.items():
                    if aid in named or aid == "product_summary":
                        continue
                    for e in evs:
                        if isinstance(e.value, str) and all(t in norm(e.value) for t in q):
                            by_value.append({"product_id": p.product_id, "product": p.name, "spec": e.attribute,
                                             "value": _fmt(e.value, e.unit), "evidence_id": e.evidence_id})
        listed = {h["product_id"] for h in hits}
        return {
            "query": query,
            "matching_specs": [self.c.dictionary[a].get("Column name", a) for a in named],
            "results": hits[:60],
            "value_matches": by_value[:30],
            "products_without_this_spec": [p.name for p in scope if named and p.product_id not in listed][:40],
            "note": "additional_spec=true means the value is shown exactly as printed in the datasheet and is not "
                    "normalised; cite it as printed. A product without the spec means its datasheet does not state it.",
        }

    def get_source_evidence(self, evidence_ids: list[str]) -> dict:
        out = []
        for i in evidence_ids:
            e = self.c.evidence.get(i)
            if e:
                out.append(
                    {
                        "evidence_id": i,
                        "product_id": e.product_id,
                        "attribute": e.attribute,
                        "mode": e.mode,
                        "value": _fmt(e.value, e.unit),
                        "file": e.file,
                        "page": e.page,
                        "excerpt": e.excerpt,
                        "method": e.method,
                        "support": e.support,
                        "attribute_id": e.attribute_id,
                        "qualifiers": e.qualifiers,
                        "review_status": e.review_status,
                    }
                )
            else:
                out.append({"evidence_id": i, "error": "not found"})
        return {"evidence": out}

    def compare_products(self, product_ids: list[str], attributes: list[str] | None = None) -> dict:
        prods = [self.c.products.get(pid) for pid in product_ids]
        missing = [pid for pid, p in zip(product_ids, prods) if p is None]
        if missing:
            return {"error": f"Unknown product_id(s): {missing}"}
        attrs = attributes or [
            "product_category",
            "ai_tops",
            "ai_tops_basis",
            "fp4_tflops",
            "fp32_tflops",
            "memory_gb",
            "memory_bandwidth_gbps",
            "module_power_min_w",
            "module_power_max_w",
            "system_max_power_w",
            "operating_temp_min_c",
            "operating_temp_max_c",
            "module_ttp_max_c",
            "module_tj_max_c",
            "ethernet_ports",
            "poe_ports",
            "usb_ports",
            "lifecycle_status",
        ]
        if set(attrs) - self.c.dictionary.keys():
            return {"error": "Unknown specification field", "available": list(self.c.dictionary)}
        rows = []
        for a in attrs:
            cells = {}
            for p in prods:
                evs = p.facts.get(a, [])
                cells[p.product_id] = [
                    {
                        "mode": e.mode,
                        "value": _fmt(e.value, e.unit),
                        "evidence_id": e.evidence_id,
                        "file": e.file,
                        "page": e.page,
                        "qualifiers": e.qualifiers,
                    }
                    for e in evs
                ] or "not stated"
            rows.append(
                {"attribute": a, "name": self.c.dictionary.get(a, {}).get("Column name", a), "values": cells}
            )
        warnings = []
        bases = {p.product_id: [(e.mode, e.value) for e in p.facts.get("ai_tops_basis", [])] for p in prods}
        tops = {p.product_id: bool(p.facts.get("ai_tops")) for p in prods}
        if sum(tops.values()) >= 2:
            kinds = {pid: tuple(sorted(str(v) for _m, v in b)) for pid, b in bases.items() if tops[pid]}
            if len(set(kinds.values())) > 1 or any(
                not k
                or any("not stated" in v for v in k)
                or len(k) != len(self.c.products[pid].facts["ai_tops"])
                for pid, k in kinds.items()
            ):
                warnings.append(
                    "AI TOPS figures do not share a stated basis (precision/sparsity/mode): "
                    f"{ {k: (v or 'not stated') for k, v in kinds.items()} }. Do not rank them as like-for-like."
                )
        cats = {p.category for p in prods}
        if len(cats) > 1:
            warnings.append(
                f"Mixed product categories {sorted(c for c in cats if c)}: modules state a module power envelope "
                "and TTP/junction limits; systems state system power and ambient range. These are different quantities."
            )
        if any(p.modes != ["Default"] for p in prods):
            warnings.append(
                "Some products have Base and Super operating modes; compare like-for-like modes and pair "
                "performance with the power envelope of the same mode."
            )
        return {
            "products": [{"product_id": p.product_id, "name": p.name, "category": p.category} for p in prods],
            "rows": rows,
            "comparability_warnings": warnings,
        }

    # ------------------------------------------------------------------ the decision engine
    def evaluate_requirements(
        self,
        requirements: list[dict],
        product_ids: list[str] | None = None,
        categories: list[str] | None = None,
    ) -> dict:
        """Engineering Decision Record: PASS / FAIL / UNKNOWN per requirement per product."""
        errors = validate_requirements(requirements)
        if errors:
            return {
                "error": "Invalid requirements — fix and call again: " + "; ".join(errors),
                "supported_kinds": REQ_KINDS,
            }
        if product_ids is not None and (not product_ids or set(product_ids) - self.c.products.keys()):
            return {"error": "Select valid product IDs."}
        if categories and set(categories) - {p.category for p in self.c.products.values()}:
            return {"error": "Unknown category"}
        reqs = []
        for r in requirements:
            a = r.get("attribute")
            if r["kind"] == "category":
                categories_in_rule = r["value"] if isinstance(r["value"], list) else [r["value"]]
                if set(categories_in_rule) - {"Integrated System", "Developer Kit", "Board Kit", "Module"}:
                    return {"error": "Unknown category."}
            if a and a not in self.c.dictionary:
                return {"error": f"Unknown specification '{a}'. Fix the requirement and call again. "
                                 "For a sealed/outdoor enclosure use {'kind':'sealed'}; for an IP rating use "
                                 "{'kind':'ip_min','value':65}; for fanless use {'kind':'fanless'}; for temperature use "
                                 "{'kind':'ambient_range','min_c':..,'max_c':..}. Valid attribute IDs: "
                                 + ", ".join(k for k in self.c.dictionary if k != "product_summary")}
            if a == "product_summary":
                return {"error": "Raw summary text cannot be used to qualify products."}
            if r["kind"] in ("min", "max") and self.c.dictionary[a]["Data type"] not in ("number", "integer"):
                num = [k for k, d in self.c.dictionary.items() if d["Data type"] in ("number", "integer")]
                hint = " For IP ratings use {'kind':'ip_min','value':65}." if a == "ip_rating" else ""
                return {"error": f"'{a}' is text, not a number, so min/max can't be used. Use 'contains' or "
                                 f"'present' for text and flags.{hint} Numeric attribute IDs: " + ", ".join(num)}
            label = _label(r)
            if a:
                label = label.replace(a, self.c.dictionary[a]["Column name"])
                if a == "certifications":
                    label = f"Lists {r['value']}"
            reqs.append(dict(r, label=label))
        prods = [self.c.products[p] for p in (product_ids or self.c.products) if p in self.c.products]
        if categories:
            prods = [p for p in prods if p.category in categories]

        records = []
        for p in prods:
            best = None
            for mode in p.modes:
                results = [self._eval(p, r, mode) for r in reqs]
                fails = sum(r["result"] == FAIL for r in results)
                unknowns = sum(r["result"] == UNKNOWN for r in results)
                status = EXCLUDED if fails else CONFIRM if unknowns else VERIFIED
                rank = (
                    2 if status == VERIFIED else 1 if status == CONFIRM else 0,
                    -fails,
                    -unknowns,
                    mode in ("Default", "Base"),
                )
                if best is None or rank > best["_rank"]:
                    best = {
                        "_rank": rank,
                        "mode": mode,
                        "status": status,
                        "results": results,
                        "fails": fails,
                        "unknowns": unknowns,
                    }
            rec = {
                "product_id": p.product_id,
                "name": p.name,
                "category": p.category,
                "lifecycle": p.val("lifecycle_status"),
                "evaluated_mode": best["mode"],
                "overall": best["status"],
                "fail_count": best["fails"],
                "unknown_count": best["unknowns"],
                "results": best["results"],
            }
            if best["status"] != EXCLUDED:
                rec["confirm_before_ordering"] = self._checklist(p, best)
            records.append(rec)

        order = {VERIFIED: 0, CONFIRM: 1, EXCLUDED: 2}
        records.sort(key=lambda r: (order[r["overall"]], r["fail_count"], r["unknown_count"], r["name"]))
        verified = [r for r in records if r["overall"] == VERIFIED]
        nearest = []
        if not verified:
            ex = [r for r in records if r["overall"] == EXCLUDED]
            m = min((r["fail_count"] for r in ex), default=None)
            nearest = [
                {
                    "product_id": r["product_id"],
                    "name": r["name"],
                    "fails_on": [x["label"] for x in r["results"] if x["result"] == FAIL],
                }
                for r in ex
                if r["fail_count"] == m
            ][:3]
        limiting = {}
        for r in records:
            for x in r["results"]:
                if x["result"] == FAIL:
                    limiting[x["label"]] = limiting.get(x["label"], 0) + 1
        return {
            "requirements": [r["label"] for r in reqs],
            "criteria": reqs,
            "summary": {
                "evaluated": len(records),
                "verified": len(verified),
                "confirm": sum(r["overall"] == CONFIRM for r in records),
                "excluded": sum(r["overall"] == EXCLUDED for r in records),
            },
            "records": records,
            "most_limiting_requirements": dict(sorted(limiting.items(), key=lambda kv: -kv[1])),
            "nearest_alternatives_if_no_verified_match": nearest,
            "rules": "Verified = every requirement PASSES in the same operating mode. UNKNOWN never counts as PASS. "
            "Requirements were not relaxed.",
        }

    def for_chat(self, name: str, out: dict) -> dict:
        """Add sourced memory and AI performance to a decision, so the chat can quote them without another lookup."""
        if name != "evaluate_requirements" or "records" not in out:
            return out
        return out | {"records": [
            r if r["overall"] == EXCLUDED else r | {"key_specs": [
                {"attribute": a, "mode": e.mode, "value": _fmt(e.value, e.unit), "evidence_id": e.evidence_id,
                 "qualifiers": e.qualifiers}
                for a in ("memory_gb", "ai_tops") for e in self.c.products[r["product_id"]].facts.get(a, [])]}
            for r in out["records"]]}

    def _checklist(self, p: ProductRec, best: dict) -> list[str]:
        """Deterministic 'confirm before ordering' list: unknowns, conditions, and unconstrained gaps."""
        items = []
        for x in best["results"]:
            if x["result"] == UNKNOWN:
                items.append(f"{x['label']}: {x['note'] or 'not stated in the datasheet'}")
            for c in x.get("caveats", []):
                if x["result"] != UNKNOWN and c.startswith("condition:"):
                    items.append(f"{x['label']}: stated range carries a {c}")
        labels = " ".join(x["label"].lower() for x in best["results"])
        if p.category == "Integrated System":
            if p.fact("product_category").method == "rule_inference":
                items.append(
                    "The system category is inferred. Confirm enclosure and integration requirements."
                )
            if "power" not in labels and p.val("system_max_power_w") is None:
                items.append(
                    "System power consumption is not stated (only the DC input range) — needed for the "
                    "power and thermal budget."
                )
            if "memory" not in labels:
                items.append(
                    f"Memory is {_fmt(p.val('memory_gb'), 'GB')} — confirm it fits the model and number of streams."
                    if p.val("memory_gb") is not None
                    else "Memory (RAM) is not stated in the datasheet."
                )
            if p.val("installed_module_product_id") is None:
                if p.val("installed_module"):
                    items.append(
                        f"Installed module '{p.val('installed_module')}' is not in this catalog — its module-level "
                        "specs cannot be confirmed here."
                    )
                elif p.val("module_family"):
                    items.append(
                        f"Installed module is stated only as family '{p.val('module_family')}' — the exact "
                        "module variant is not stated."
                    )
        tops = p.fact("ai_tops", best["mode"])
        if (
            tops
            and not p.fact("ai_tops_basis", tops.mode)
            and not any(x["kind"] == "ai_tops_min" for x in best["results"])
        ):
            items.append(
                f"AI performance {_fmt(tops.value, 'TOPS')} has no stated precision/sparsity basis — "
                "benchmark the actual model rather than sizing on TOPS."
            )
        for i in p.issues:
            if i["severity"] in ("warning", "error"):
                items.append(f"Data-quality flag ({i['type']}): {i['message']}")
        seen, out = set(), []
        for it in items:
            if it not in seen:
                seen.add(it)
                out.append(it)
        return out

    # ------------------------------------------------------------------ model sizing (arithmetic only)
    def estimate_model_memory(self, params_billion: float, product_ids: list[str] | None = None) -> dict:
        """Weights footprint of an N-billion-parameter model per precision, and how each product's stated
        memory compares. Pure arithmetic on catalog values — estimates, never datasheet facts."""
        try:
            n = float(params_billion)
        except (TypeError, ValueError):
            return {"error": "params_billion must be a number, e.g. 27"}
        if not 0 < n < 10000:
            return {"error": "params_billion out of range"}
        precisions = {"FP16/BF16": 2.0, "FP8/INT8": 1.0, "INT4 (4-bit)": 0.5}
        weights = {k: round(n * b, 1) for k, b in precisions.items()}
        prods = [self.c.products[p] for p in (product_ids or self.c.products) if p in self.c.products]
        rows = []
        for p in prods:
            mem = p.fact("memory_gb")
            bw = p.fact("memory_bandwidth_gbps")
            fit = {}
            for k, w in weights.items():
                if mem is None:
                    fit[k] = "unknown (memory not stated)"
                elif w > mem.value:
                    fit[k] = "does not fit"
                elif w > 0.75 * mem.value:
                    fit[k] = "weights fit, under 25% left for KV cache/runtime"
                else:
                    fit[k] = "fits with at least 25% headroom"
            ceiling = None
            if bw is not None:
                ceiling = {k: round(bw.value / w, 1) for k, w in weights.items() if mem is None or w <= mem.value}
            rows.append({
                "product_id": p.product_id, "name": p.name, "category": p.category,
                "lifecycle": p.val("lifecycle_status"),
                "memory_gb": mem.value if mem else None, "memory_evidence_id": mem.evidence_id if mem else None,
                "bandwidth_gbps": bw.value if bw else None, "bandwidth_evidence_id": bw.evidence_id if bw else None,
                "fit": fit, "decode_ceiling_tokens_per_s": ceiling,
                "remaining_after_weights_gb": {k: round(mem.value-w,1) for k,w in weights.items()
                                               if mem is not None and mem.value >= w},
            })
        order = {"fits with at least 25% headroom": 0, "weights fit, under 25% left for KV cache/runtime": 1}
        rows.sort(key=lambda r: (order.get(r["fit"]["INT4 (4-bit)"], 2), -(r["memory_gb"] or 0)))
        return {
            "model_params_billion": n,
            "weights_gb_by_precision": weights,
            "products": rows,
            "method": "ESTIMATE, not a datasheet value. Weights = parameters x bytes per weight (FP16 2 B, "
                      "INT8 1 B, INT4 0.5 B), decimal GB. KV cache, activations, runtime and OS need extra memory "
                      "that depends on context length and batch; the 25% headroom threshold is a planning "
                      "heuristic. decode_ceiling_tokens_per_s = memory bandwidth / weights size: a theoretical "
                      "upper bound for single-stream decoding, real throughput is lower. Benchmark before committing.",
        }

    # ------------------------------------------------------------------ requirement semantics
    def _res(self, result, value=None, evs=(), note="", caveats=()):
        return {
            "result": result,
            "value": value,
            "evidence": [e.cite() | {"value": _fmt(e.value, e.unit), "mode": e.mode} for e in evs if e],
            "note": note,
            "caveats": list(caveats),
        }

    def _missing(self, p: ProductRec, attr: str, what: str) -> dict:
        if p.category == "Module" and attr in SYSTEM_LEVEL:
            return self._res(
                UNKNOWN,
                None,
                note=f"{what} is not specified for a bare module — it depends on the carrier "
                "board / system it is integrated into.",
            )
        if (
            p.category == "Integrated System"
            and p.val("installed_module_product_id")
            and attr in ("ai_tops", "memory_bandwidth_gbps", "gpu_cuda_cores")
        ):
            return self._res(
                UNKNOWN,
                None,
                note=f"{what} not stated in the system datasheet (module-level values are not "
                "copied onto systems).",
            )
        return self._res(
            UNKNOWN,
            None,
            note=f"No structured value for {what}. Check the source or confirm with the supplier.",
        )

    def _eval(self, p: ProductRec, r: dict, mode: str) -> dict:
        attr = r.get("attribute")
        k = r["kind"]
        if k == "min" and attr == "ai_tops":
            k = "ai_tops_min"
        if k == "equals" and attr == "cooling" and str(r["value"]).casefold() == "fanless":
            k = "fanless"
        out = getattr(self, "_req_" + k)(p, r, mode)
        if attr and (ev := p.fact(attr, mode)) and _blocking_qualifiers(ev):
            if out["result"] == PASS or any("CONFLICT" in q for q in ev.qualifiers):
                out = self._res(
                    UNKNOWN, _fmt(ev.value, ev.unit), [ev], note=" · ".join(_blocking_qualifiers(ev))
                )
        out["label"] = r["label"]
        out["kind"] = r["kind"]
        return out

    def _num_attr(self, p, r, mode, cmp):
        attr = r["attribute"]
        e = p.fact(attr, mode)
        name = self.c.dictionary.get(attr, {}).get("Column name", attr)
        if e is None or not isinstance(e.value, (int, float)) or isinstance(e.value, bool):
            return self._missing(p, attr, name)
        ok = cmp(e.value, r["value"])
        block = _blocking_qualifiers(e)
        if ok and block:
            return self._res(
                UNKNOWN, _fmt(e.value, e.unit), [e], note="Value is listed, but " + "; ".join(block)
            )
        return self._res(
            PASS if ok else FAIL,
            _fmt(e.value, e.unit),
            [e],
            caveats=[q for q in e.qualifiers if q not in block],
        )

    def _req_min(self, p, r, mode):
        if r["attribute"] == "poe_ports" and (ep := p.fact("ethernet_ports")) and ep.value < r["value"]:
            return self._res(
                FAIL, f"{ep.value} Ethernet total", [ep], note="PoE ports cannot exceed total Ethernet ports."
            )
        return self._num_attr(p, r, mode, lambda v, x: v >= x)

    def _req_max(self, p, r, mode):
        return self._num_attr(p, r, mode, lambda v, x: v <= x)

    def _req_equals(self, p, r, mode):
        e = p.fact(r["attribute"], mode)
        if e is None:
            return self._missing(p, r["attribute"], r["attribute"])
        actual = _fmt(e.value) if type(e.value) == bool else str(e.value)
        target = str(r["value"]).strip().lower()
        if type(e.value) == bool:
            target = {"true": "yes", "false": "no"}.get(target, target)
        ok = actual.strip().lower() == target
        return self._res(PASS if ok else FAIL, _fmt(e.value), [e], caveats=e.qualifiers)

    def _req_contains(self, p, r, mode):
        e = p.fact(r["attribute"], mode)
        if e is None:
            return self._missing(p, r["attribute"], r["attribute"])
        norm = lambda s: re.sub(r"[\s\-]", "", str(s).lower())  # noqa: E731
        ok = norm(r["value"]) in norm(e.value)
        if r["attribute"] == "certifications":
            ok = norm(r["value"]) in {norm(x) for x in e.value.split(";")}
        if not ok and self.c.dictionary.get(r["attribute"], {}).get("Data type") == "list":
            # A list (e.g. certifications) that does not mention an item is not proof the item is absent.
            return self._res(
                UNKNOWN,
                _fmt(e.value),
                [e],
                note=f"'{r['value']}' is not among the items the datasheet "
                "lists — treat as not certified/supported until the vendor confirms.",
            )
        return self._res(PASS if ok else FAIL, _fmt(e.value), [e], caveats=e.qualifiers)

    def _req_present(self, p, r, mode):
        attr = r["attribute"]
        e = p.fact(attr, mode)
        name = self.c.dictionary.get(attr, {}).get("Column name", attr)
        if e is None:
            return self._missing(p, attr, name)
        if e.value is False or e.value == 0:
            return self._res(FAIL, _fmt(e.value, e.unit), [e], note="Datasheet explicitly states none/No.")
        block = _blocking_qualifiers(e)
        if block:
            return self._res(UNKNOWN, _fmt(e.value, e.unit), [e], note="Listed, but " + "; ".join(block))
        return self._res(PASS, _fmt(e.value, e.unit), [e], caveats=e.qualifiers)

    def _req_category(self, p, r, mode):
        e = p.fact("product_category")
        allowed = r["value"] if isinstance(r["value"], list) else [r["value"]]
        if e is None:
            return self._res(UNKNOWN, None, note="Category not determined.")
        ok = e.value in allowed
        note = (
            ""
            if ok
            else (
                "A bare module needs a carrier board and enclosure before deployment."
                if e.value == "Module"
                else ""
            )
        )
        return self._res(
            PASS if ok else FAIL,
            e.value,
            [e],
            note=note,
            caveats=[q for q in e.qualifiers if "inferred" in q],
        )

    def _req_not_eol(self, p, r, mode):
        e = p.fact("lifecycle_status")
        if e is None:
            return self._res(UNKNOWN, None, note="Lifecycle status not stated in the datasheet.")
        return self._res({"EOL": FAIL, "ACTIVE": PASS}.get(str(e.value).upper(), UNKNOWN), e.value, [e])

    def _req_ai_tops_min(self, p, r, mode):
        e = p.fact("ai_tops", mode)
        if e is None or (mode in ("Base", "Super") and e.mode != mode):
            fp4 = p.fact("fp4_tflops", mode)
            if fp4:
                return self._res(
                    UNKNOWN,
                    None,
                    [fp4],
                    note=f"Only an FP4 figure is stated ({_fmt(fp4.value, fp4.unit)}); FP4 TFLOPS cannot be "
                    "compared with a TOPS requirement.",
                )
            if e is None:
                return self._missing(p, "ai_tops", "AI performance (TOPS)")
        basis = p.fact("ai_tops_basis", e.mode)
        caveats = [f"measured in {e.mode} mode"] if e.mode in ("Base", "Super") else []
        if basis is None:
            caveats.append("TOPS basis (precision/sparsity) not stated in datasheet")
        else:
            caveats.append(f"basis: {basis.value}")
        caveats += [q for q in e.qualifiers if not q.startswith("basis:")]
        evs = [e] + ([basis] if basis else [])
        ok = e.value >= r["value"]
        want = r.get("basis")
        if (
            want
            and basis is not None
            and not set(re.findall(r"[a-z0-9]+", want.lower()))
            <= set(re.findall(r"[a-z0-9]+", str(basis.value).lower()))
        ):
            return self._res(
                UNKNOWN,
                _fmt(e.value, e.unit),
                evs,
                note=f"Figure is on a different basis ({basis.value}) than required ({want}).",
                caveats=caveats,
            )
        if want and basis is None:
            return self._res(
                UNKNOWN,
                _fmt(e.value, e.unit),
                evs,
                note=f"Required basis {want}; datasheet does not state the basis of this figure.",
                caveats=caveats,
            )
        if _blocking_qualifiers(e) and ok:
            return self._res(
                UNKNOWN,
                _fmt(e.value, e.unit),
                evs,
                note="Headline figure may depend on optional hardware (see qualifiers).",
                caveats=caveats,
            )
        return self._res(PASS if ok else FAIL, _fmt(e.value, e.unit), evs, caveats=caveats)

    def _req_power_max_w(self, p, r, mode):
        limit = r["value"]
        within = lambda x: x < limit if r.get("strict") else x <= limit
        if p.category == "Integrated System":
            e = p.fact("system_max_power_w")
            if e and _blocking_qualifiers(e):
                return self._res(UNKNOWN, _fmt(e.value, e.unit), [e], note="Check qualified power limit.")
            if e is None:
                vin = (p.fact("input_voltage_min_v"), p.fact("input_voltage_max_v"))
                note = "System power consumption not stated in the datasheet"
                if all(vin):
                    note += f" (only the DC input range {vin[0].value}–{vin[1].value} V is given)"
                mid = p.val("installed_module_product_id")
                if mid:
                    note += ". The installed module's own power envelope is NOT the system's consumption."
                return self._res(UNKNOWN, None, [x for x in vin if x], note=note + ".")
            ok = within(e.value)
            return self._res(
                PASS if ok else FAIL, _fmt(e.value, e.unit), [e], caveats=["system maximum power consumption"]
            )
        lo, hi = p.fact("module_power_min_w", mode), p.fact("module_power_max_w", mode)
        if hi is None:
            return self._missing(p, "module_power_max_w", "Power envelope")
        evs = [x for x in (lo, hi) if x]
        rng = (
            f"{_fmt(lo.value) if lo else '?'}–{_fmt(hi.value)} W ({hi.mode} mode)"
            if hi.mode != "Default"
            else f"{_fmt(lo.value) if lo else '?'}–{_fmt(hi.value)} W"
        )
        cav = ["module power envelope — excludes carrier board and peripherals"]
        if within(hi.value):
            return self._res(PASS, rng, evs, caveats=cav)
        if lo is not None and within(lo.value):
            return self._res(
                UNKNOWN,
                rng,
                evs,
                caveats=cav,
                note=f"Fits {limit} W only in a capped power mode; the datasheet does not state performance "
                f"at that cap.",
            )
        return self._res(FAIL, rng, evs, caveats=cav)

    def _req_ambient_range(self, p, r, mode):
        lo, hi = p.fact("operating_temp_min_c"), p.fact("operating_temp_max_c")
        need = f"{r.get('min_c', '—')} to {r.get('max_c', '—')} °C"
        if lo is None and hi is None:
            if p.category == "Module":
                lims = [x for x in (p.fact("module_ttp_max_c"), p.fact("module_tj_max_c")) if x]
                lim = ", ".join(f"{x.attribute} {x.value} °C" for x in lims)
                return self._res(
                    UNKNOWN,
                    None,
                    lims,
                    note="Bare module: only "
                    + (lim or "no thermal limits")
                    + " stated. These are component limits, not an ambient rating — ambient depends on the "
                    "thermal solution of the carrier/enclosure.",
                )
            return self._missing(p, "operating_temp_max_c", "Ambient operating range")
        res, evs = PASS, [x for x in (lo, hi) if x]
        notes = []
        if "min_c" in r:
            if lo is None:
                res = UNKNOWN
                notes.append("minimum operating temperature not stated")
            elif lo.value > r["min_c"]:
                res = FAIL
        if "max_c" in r:
            if hi is None:
                res = UNKNOWN if res != FAIL else FAIL
                notes.append("maximum operating temperature not stated")
            elif hi.value < r["max_c"]:
                res = FAIL
        val = f"{lo.value if lo else '?'} to {hi.value if hi else '?'} °C"
        cond = p.fact("operating_temp_condition")
        caveats = [f"condition: {cond.value}"] if cond else []
        if cond:
            evs.append(cond)
            if res == PASS:
                res = UNKNOWN
                notes.append(f"Published range is conditional. Confirm setup ({cond.value}).")
        return self._res(
            res,
            val,
            evs,
            note="; ".join(notes) or (f"required {need}" if res == FAIL else ""),
            caveats=caveats,
        )

    def _req_dc_input(self, p, r, mode):
        lo, hi = p.fact("input_voltage_min_v"), p.fact("input_voltage_max_v")
        if lo is None or hi is None:
            return self._missing(p, "input_voltage_min_v", "DC input range")
        ok = lo.value <= r["value"] <= hi.value
        return self._res(PASS if ok else FAIL, f"{_fmt(lo.value)}–{_fmt(hi.value)} V", [lo, hi])

    def _req_ip_min(self, p, r, mode):
        e = p.fact("ip_rating")
        if e is None:
            return self._missing(p, "ip_rating", "IP rating")
        m = re.search(r"IP(\d)(\d)", str(e.value))
        if not m:
            return self._res(UNKNOWN, e.value, [e], note="IP rating not in IPxy form.")
        want = int(r["value"])
        ok = int(m.group(1)) >= want // 10 and int(m.group(2)) >= want % 10
        return self._res(PASS if ok else FAIL, e.value, [e])

    def _req_sealed(self, p, r, mode):
        return self._res(
            UNKNOWN,
            None,
            [p.fact("cooling"), p.fact("operating_temp_condition")],
            note="Verify heat dissipation in the sealed cabinet under load.",
        )

    def _req_cable_reach(self, p, r, mode):
        return self._res(
            UNKNOWN,
            None,
            [p.fact("gmsl_camera_inputs")],
            note="Confirm GMSL generation, cable length and camera compatibility.",
        )

    def _req_unverified(self, p, r, mode):
        return self._res(UNKNOWN, None, note="Requires confirmation outside the structured catalog.")

    def _req_fanless(self, p, r, mode):
        e = p.fact("cooling")
        if e is None:
            return self._missing(p, "cooling", "Cooling method")
        v = str(e.value).lower()
        cond = p.fact("operating_temp_condition")
        if v == "fanless":
            if cond and "airflow" in str(cond.value).lower():
                return self._res(
                    UNKNOWN,
                    e.value,
                    [e, cond],
                    note=f"Fanless, but the operating range is stated with "
                    f"'{cond.value}' — confirm behaviour in a sealed enclosure.",
                )
            return self._res(PASS, e.value, [e])
        if "fanless" in v:
            return self._res(
                UNKNOWN,
                e.value,
                [e],
                note="Fan and fanless options exist — confirm the ordered configuration.",
            )
        return self._res(FAIL, e.value, [e])


REQ_KINDS = {
    "sealed": "operation inside a sealed cabinet",
    "cable_reach": "long-reach camera compatibility",
    "unverified": "hard requirement outside the structured catalog, value is its description",
    "min": "numeric attribute >= value",
    "max": "numeric attribute <= value",
    "equals": "text attribute equals value",
    "contains": "text attribute contains value (e.g. a certification)",
    "present": "feature flag is Yes / count >= 1",
    "category": "product category in list",
    "not_eol": "lifecycle is not EOL",
    "ai_tops_min": "AI TOPS >= value (mode-aware; optional 'basis' e.g. 'INT8')",
    "power_max_w": "power budget in W (module envelope for modules/kits, system consumption for systems)",
    "ambient_range": "ambient operating range covers min_c..max_c",
    "dc_input": "DC input range includes value (V)",
    "ip_min": "IP rating at least IPxy, value as integer e.g. 65",
    "fanless": "fanless cooling without airflow condition",
}


NEEDS = {
    "unverified": ("value",),
    "min": ("attribute", "value"),
    "max": ("attribute", "value"),
    "equals": ("attribute", "value"),
    "contains": ("attribute", "value"),
    "present": ("attribute",),
    "category": ("value",),
    "ai_tops_min": ("value",),
    "power_max_w": ("value",),
    "dc_input": ("value",),
    "ip_min": ("value",),
}
NUMERIC_VALUE = {"min", "max", "ai_tops_min", "power_max_w", "dc_input", "ip_min"}


def validate_requirements(reqs) -> list[str]:
    if not isinstance(reqs, list) or not reqs:
        return ["requirements must be a non-empty list"]
    errs = []
    for i, r in enumerate(reqs):
        if not isinstance(r, dict) or not isinstance(r.get("kind"), str) or r.get("kind") not in REQ_KINDS:
            errs.append(f"#{i}: unknown kind {r.get('kind') if isinstance(r, dict) else r!r}")
            continue
        for f in NEEDS.get(r["kind"], ()):
            if r.get(f) in (None, "", []):
                errs.append(f"#{i} ({r['kind']}): missing '{f}'")
        if r.get("attribute") is not None and not isinstance(r["attribute"], str):
            errs.append("Invalid attribute")
        if r.get("basis") is not None and not isinstance(r["basis"], str):
            errs.append("Invalid basis")
        if r["kind"] == "category" and not (
            isinstance(r.get("value"), str)
            or isinstance(r.get("value"), list)
            and all(isinstance(v, str) for v in r["value"])
        ):
            errs.append("Invalid category")
        if r["kind"] == "ambient_range":
            keys = [k for k in ("min_c", "max_c") if k in r]
            if not keys:
                errs.append("Give a temperature bound.")
        else:
            keys = ["value"] if r["kind"] in NUMERIC_VALUE else []
        if any(type(r.get(k)) not in (int, float) or not math.isfinite(r[k]) for k in keys):
            errs.append("Use finite numeric values.")
        elif len(keys) == 2 and r["min_c"] > r["max_c"]:
            errs.append("Minimum temperature exceeds maximum.")
        elif r["kind"] == "ip_min" and (type(r["value"]) != int or not 0 <= r["value"] <= 69):
            errs.append("Invalid IP rating.")
        if "strict" in r and not isinstance(r["strict"], bool):
            errs.append("Strict must be a boolean.")
        if r.get("strict") and r["kind"] != "power_max_w":
            errs.append("Unsupported strict comparison.")
    return errs


def _label(r: dict) -> str:
    k = r["kind"]
    a = r.get("attribute", "")
    return {
        "sealed": "Sealed enclosure",
        "cable_reach": "Long-reach GMSL",
        "unverified": str(r.get("value", "")),
        "min": f"{a} ≥ {r.get('value')}",
        "max": f"{a} ≤ {r.get('value')}",
        "equals": f"{a} = {r.get('value')}",
        "contains": f"{a} includes {r.get('value')}",
        "present": f"{a} present",
        "category": f"Category: {', '.join(r['value']) if isinstance(r.get('value'), list) else r.get('value')}",
        "not_eol": "Not end-of-life",
        "ai_tops_min": f"AI ≥ {r.get('value')} TOPS" + (f" ({r['basis']})" if r.get("basis") else ""),
        "power_max_w": f"Power {'<' if r.get('strict') else '≤'} {r.get('value')} W",
        "ambient_range": f"Ambient {r.get('min_c', '—')}…{r.get('max_c', '—')} °C",
        "dc_input": f"Accepts {r.get('value')} V DC",
        "ip_min": f"IP{r.get('value')} or better",
        "fanless": "Fanless",
    }[k]


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "catalog_overview",
        "description": "List every product in the catalog with category, family, installed module and lifecycle. Use to orient yourself.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "search_products",
        "description": "Find products by (partial) name. Reports when no exact name match exists.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    {
        "name": "get_product_specs",
        "description": "Specifications of one product with evidence (file, page, original text, qualifiers, mode). Optionally restrict to attribute IDs.",
        "parameters": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string"},
                "attributes": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["product_id"],
        },
    },
    {
        "name": "compare_products",
        "description": "Side-by-side values with evidence and comparability warnings (basis, mode, module vs system).",
        "parameters": {
            "type": "object",
            "properties": {
                "product_ids": {"type": "array", "items": {"type": "string"}},
                "attributes": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["product_ids"],
        },
    },
    {
        "name": "evaluate_requirements",
        "description": "Engineering Decision Record. Evaluates each product against hard requirements with PASS/FAIL/UNKNOWN per requirement and an overall Verified / Confirm / Excluded, in the best single operating mode. "
        "Requirement kinds: "
        + "; ".join(f"{k}: {v}" for k, v in REQ_KINDS.items())
        + ". Each requirement is an object {kind, attribute?, value?, min_c?, max_c?, basis?, label?}. Attribute IDs come from the data dictionary (e.g. memory_gb, ethernet_ports, poe_ports, mipi_camera_inputs, gmsl_camera_inputs, can_bus, usb_ports, onboard_storage_gb, certifications).",
        "parameters": {
            "type": "object",
            "properties": {
                "requirements": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "kind": {"type": "string", "enum": sorted(REQ_KINDS)},
                            "attribute": {"type": "string"},
                            "value": {},
                            "strict": {"type": "boolean"},
                            "min_c": {"type": "number"},
                            "max_c": {"type": "number"},
                            "basis": {"type": "string"},
                            "label": {"type": "string"},
                        },
                        "required": ["kind"],
                    },
                },
                "product_ids": {"type": "array", "items": {"type": "string"}},
                "categories": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["requirements"],
        },
    },
    {
        "name": "get_source_evidence",
        "description": "Full evidence rows (file, page, excerpt, method, qualifiers) for evidence IDs.",
        "parameters": {
            "type": "object",
            "properties": {"evidence_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["evidence_ids"],
        },
    },
    {
        "name": "search_specs",
        "description": "Find a specification by name across products — including 'additional specs' printed in datasheets that have no standard field (e.g. MTBF, codecs, warranty, a vendor-specific feature). Also matches values (e.g. a certification). Use this when a question asks about a spec you don't see among the standard fields, or 'which products list X'.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"},
                           "product_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["query"],
        },
    },
    {
        "name": "estimate_model_memory",
        "description": "For 'can I run model X / an N-billion-parameter LLM' questions: arithmetic estimate of the model's weight memory at FP16, INT8 and INT4, compared with each product's stated memory, plus a memory-bandwidth ceiling on decode tokens/s. Results are ESTIMATES and must be presented as such.",
        "parameters": {
            "type": "object",
            "properties": {"params_billion": {"type": "number"},
                           "product_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["params_billion"],
        },
    },
]
