"""The model selects operations. Only validated catalog cells become product claims."""

import re

from .discovery import GOALS, DEFINITIONS, matching_products, resolve
from .tools import EXCLUDED, FAIL, UNKNOWN, VERIFIED, _fmt

PERFORMANCE = ["ai_tops", "ai_tops_basis", "fp4_tflops", "fp16_perf_summary", "fp32_tflops"]
THERMAL = ["operating_temp_min_c", "operating_temp_max_c", "operating_temp_condition"]
POWER = ["module_power_min_w", "module_power_max_w", "system_max_power_w"]
COMPARE = [
    "memory_gb",
    "memory_type",
    "cpu_cores",
    "gpu_cuda_cores",
    *PERFORMANCE,
    *POWER,
    "module_ttp_max_c",
    *THERMAL,
    "lifecycle_status",
]
BENCH = ["gmsl_camera_inputs", "memory_gb", "ai_tops", "cooling", *THERMAL, "system_max_power_w"]
OTHER = {
    "commercial": "Pricing, stock and delivery require a current quote. Check the marketplace or contact Sales for the exact SKU.",
    "unlisted": "There is no exact catalog match. Confirm the model and memory variant before using any specifications. A related module can have different limits.",
}


def answer_for_decision(dr):
    options = [p for p in dr["records"] if p["overall"] != EXCLUDED]
    if not options:
        return (
            "Every product fails at least one requirement. Review the exclusions before changing the design."
        )
    best = options[0]
    names = ", ".join(
        p["name"]
        for p in options
        if p["overall"] == best["overall"] and p["unknown_count"] == best["unknown_count"]
    )
    if len(options) > 4 and len(dr["requirements"]) == 1:
        return f"Showing all {len(options)} candidates for this filter. Add requirements to narrow the list."
    if best["overall"] == VERIFIED:
        return f"Verified against the selected requirements — {names}. Check integration and ordering details before purchase."
    gaps = [x["kind"] for x in best["results"] if x["result"] == UNKNOWN]
    if len(gaps) * 2 >= len(dr["requirements"]):
        return "No verified match. The remaining candidates lack evidence for key requirements."
    messages = {
        "ambient_range": "temperature in the intended power mode",
        "sealed": "sealed-cabinet cooling",
        "cable_reach": "cable reach",
    }
    missing = [messages.get(x["kind"], x["label"]) for x in best["results"] if x["result"] == UNKNOWN]
    intro = (
        f"{names} leads on the published specifications."
        if len(options) > 1 and options[1]["unknown_count"] > best["unknown_count"]
        else f"Shortlist {names}."
    )
    return f"{intro} No verified match. Confirm " + ", ".join(missing) + "."


def claim(c, pid, attr, mode, e):
    if (
        (pid, attr, mode) != (e.product_id, e.attribute_id, e.mode)
        or e not in c.products[pid].facts[attr]
        or not e.page
    ):
        raise ValueError("Inconsistent catalog evidence")
    return dict(
        product_id=pid,
        attribute_id=attr,
        mode=mode,
        value=_fmt(e.value, e.unit),
        unit=e.unit,
        evidence_id=e.evidence_id,
        qualifiers=e.qualifiers,
        method=e.method,
    )


def check_claims(c, claims):
    for item in claims:
        e = c.evidence.get(item["evidence_id"])
        if e is None or item != claim(c, e.product_id, e.attribute_id, e.mode, e):
            raise ValueError("Evidence mismatch")
    return {
        "passed": True,
        "citations": len(claims),
        "scope": "Structured product, field, mode, unit and value references",
    }


def table(c, products, attrs):
    rows = []
    for a in attrs:
        if a not in c.dictionary or a == "product_summary":
            raise ValueError("Unknown or unsupported attribute")
        cells = []
        for pid in products:
            entries = c.products[pid].facts.get(a, [])
            cells.append([claim(c, pid, a, e.mode, e) for e in entries])
        rows.append(dict(field=a, label=c.dictionary[a]["Column name"], cells=cells))
    return rows


def execute(t, plan, question=""):
    c = t.c
    plan = resolve(c, plan, question)
    action = plan["action"]
    pids = plan.get("products", [])
    attrs = plan.get("attributes") or []
    if (
        not isinstance(pids, list)
        or not isinstance(attrs, list)
        or any(pid not in c.products for pid in pids)
    ):
        raise ValueError("Unknown products")
    dr = None
    claims = []
    rows = []
    notes = []
    if action == "explore":
        family, category = plan["family"], plan["category"]
        pids = matching_products(c, family, category)
        if not pids:
            answer = "There are no matching products in this catalog. Choose another family or product type."
        else:
            counts = {}
            for pid in pids:
                key = c.products[pid].category
                counts[key] = counts.get(key, 0) + 1
            names = {
                "Module": "module",
                "Integrated System": "integrated system",
                "Developer Kit": "developer kit",
                "Board Kit": "board kit",
            }
            breakdown = ", ".join(
                f"{count} {names.get(key, key or 'product')}{'s' if count != 1 else ''}"
                for key, count in counts.items()
            )
            answer = f"{len(pids)} products in the catalog" if len(pids) > 1 else c.products[pids[0]].name
            if family:
                answer += f" matching {family}" if len(pids) > 1 else ""
            answer += f" · {breakdown}."
            if plan["goal"] != "overview" or not category:
                notes.append(GOALS[plan["goal"]])
            rows = table(
                c,
                pids,
                [
                    "product_category",
                    "memory_gb",
                    "module_power_max_w",
                    "system_max_power_w",
                    "lifecycle_status",
                ],
            )
            claims = [item for row in rows for cell in row["cells"] for item in cell]
    elif action == "explain":
        attr = plan["attribute"]
        if attr not in c.dictionary or attr == "product_summary":
            raise ValueError("Unknown catalog field")
        field = c.dictionary[attr]
        answer = DEFINITIONS.get(attr) or field["Meaning"]
        if attr not in DEFINITIONS:
            notes.append(field["Why it matters for selection"])
        count = sum(bool(p.facts.get(attr)) for p in c.products.values())
        notes.append(f"{count} of {len(c.products)} products list {field['Column name']}.")
    elif action == "evaluate":
        reqs = list(plan["requirements"])
        if question:
            for kind, pattern in {"sealed": r"\bsealed\b", "cable_reach": r"long[- ]reach"}.items():
                if re.search(pattern, question, re.I) and not any(r.get("kind") == kind for r in reqs):
                    reqs.append({"kind": kind})
            for r in reqs:
                if r.get("kind") == "power_max_w" and re.search(
                    r"(?:under|below|less than|<)\s*" + re.escape(str(r["value"])) + r"\s*W", question, re.I
                ):
                    r["strict"] = True
            plan = {**plan, "requirements": reqs}
        dr = t.evaluate_requirements(reqs, product_ids=pids or None)
        if "error" in dr:
            raise ValueError(dr["error"])
        answer = answer_for_decision(dr)
        for product in dr["records"]:
            product["context_refs"] = []
            pid = product["product_id"]
            if product["overall"] != EXCLUDED:
                p = c.products[pid]
                for field in (
                    "memory_gb",
                    "ai_tops",
                    "module_family",
                    "installed_module",
                    "product_category",
                ):
                    e = p.fact(field, product["evaluated_mode"])
                    if e:
                        context = claim(c, pid, field, e.mode, e)
                        claims.append(context)
                        product["context_refs"].append(context)
            for result in product["results"]:
                for item in result["evidence"]:
                    e = c.evidence[item["evidence_id"]]
                    ref = claim(c, pid, item["attribute_id"], item["mode"], e)
                    if item["value"] != ref["value"]:
                        raise ValueError("Decision value mismatch")
                    claims.append(ref)
        if any(r.get("kind") == "ambient_range" for r in reqs):
            for p in dr["records"]:
                for x in p["results"]:
                    if (
                        x["kind"] == "ambient_range"
                        and x["result"] == FAIL
                        and p["category"] == "Integrated System"
                        and p["fail_count"] == 1
                    ):
                        notes.append(f"{p['name']} is excluded. Its published range is {x['value']}.")
        if any(r.get("attribute") == "certifications" for r in reqs):
            notes.append(
                "A listing establishes the named standard only. Obtain the certificate and verify its scope for this installation."
            )
    elif action in ("lookup", "compare", "benchmark", "ranking"):
        if action == "ranking":
            pids = list(c.products)
        if not pids or len(pids) > len(c.products) or len(set(pids)) != len(pids):
            raise ValueError("Select valid products.")
        prods = [c.products[k] for k in pids]
        if action == "benchmark":
            attrs = BENCH
            answer = "The supplied data cannot confirm that throughput. Camera count and peak compute alone cannot establish simultaneous frame rates."
            notes = [
                "Confirm camera modes and cable reach. Benchmark the requested model, resolution and precision with all streams active at the highest intended ambient temperature.",
                "Applications Engineering should measure sustained per-stream FPS, latency, throttling and whole-system power on the proposed hardware.",
            ]
        elif action == "ranking":
            attrs = PERFORMANCE
            answer = "There is no reliable cross-product ranking. Compare precision, sparsity and operating mode separately. FP4 TFLOPS and TOPS measure different workloads."
        elif action == "compare" or len(pids) > 1:
            attrs = attrs or COMPARE
            answer = "Compare the published limits below. Blank entries have no structured evidence."
            if "ai_tops" in attrs and "fp32_tflops" not in attrs:
                attrs = [*attrs, "fp32_tflops"]
            if (
                all(
                    p.val("module_ttp_max_c") is not None and p.val("module_power_max_w") is not None
                    for p in prods
                )
                and "module_ttp_max_c" in attrs
            ):
                cool = max(prods, key=lambda p: p.val("module_ttp_max_c"))
                power = min(prods, key=lambda p: p.val("module_power_max_w"))
                if cool.val("module_ttp_max_c") > power.val("module_ttp_max_c") and cool.val(
                    "module_power_max_w"
                ) > power.val("module_power_max_w"):
                    answer = f"Consider {power.name} for the lower power ceiling, or {cool.name} for a higher plate temperature limit if your supply supports it. Confirm ambient conditions separately."
                    attrs = [*attrs, *POWER]
            if any(p.facts.get("ai_tops") for p in prods) and "ai_tops" in attrs:
                notes.append(
                    "Only compare TOPS in the same mode with matching precision and known sparsity. Benchmark the intended workload before choosing."
                )
        else:
            p = prods[0]
            attrs = attrs or [a for a in p.facts if a != "product_summary" and not a.startswith("extra:")]
            answer = f"Published specifications for {p.name}."
            if "ai_tops" in attrs and p.fact("ai_tops"):
                ev = max(p.facts["ai_tops"], key=lambda e: e.value)
                answer = (
                    f"{p.name} peaks at {_fmt(ev.value, ev.unit)}"
                    + (f" in {ev.mode} mode" if ev.mode != "Default" else "")
                    + f" [{ev.evidence_id}]."
                )
                attrs = [
                    *attrs,
                    "ai_tops_basis",
                    *(POWER if p.category == "Integrated System" else POWER[:2]),
                ]
                if any("configuration-dependent" in q for q in ev.qualifiers):
                    notes.append(
                        "The headline figure may depend on the GPU configuration. Confirm the required hardware."
                    )
                if any(p.fact("ai_tops", m) and not p.fact("ai_tops_basis", m) for m in p.modes):
                    notes.append(
                        "The precision or sparsity basis is incomplete. Avoid a direct performance ranking."
                    )
                if ev.mode != "Default":
                    notes.append(
                        "Pair performance with the envelope for the same mode. A lower power cap may change performance."
                    )
            if any(a.startswith("poe") for a in attrs) and p.fact("poe_option"):
                answer = "PoE is optional. Confirm the ordered configuration before promising powered ports."
                attrs = [*attrs, "poe_option", "poe_ports", "ethernet_ports"]
        if "ai_tops" in attrs:
            attrs = [*attrs, "ai_tops_basis"]
        if any(a in THERMAL for a in attrs):
            attrs = [*attrs, "operating_temp_condition"]
        if any(a.startswith("poe") for a in attrs) and any(p.fact("poe_option") for p in prods):
            attrs = [*attrs, "poe_option"]
        rows = table(c, pids, list(dict.fromkeys(attrs)))
        claims = [e for row in rows for cell in row["cells"] for e in cell]
        if len(rows) > 6:
            empty = [r["label"] for r in rows if not any(r["cells"])]
            rows = [r for r in rows if any(r["cells"])]
            if empty:
                notes.append(
                    "No structured value for "
                    + ", ".join(empty[:3])
                    + (f" and {len(empty) - 3} other fields." if len(empty) > 3 else ".")
                )
        if not claims:
            answer = "No structured evidence for those specifications. Review the source document or ask Applications Engineering."
    elif action in OTHER:
        answer = OTHER[action]
    else:
        raise ValueError("Unsupported action")
    return dict(
        answer=answer,
        notes=notes,
        products=[dict(id=k, name=c.products[k].name) for k in pids],
        rows=rows,
        decision_record=dr,
        plan=plan,
        snapshot=c.snapshot,
        grounding_check=check_claims(c, claims),
        **(
            {"related": [pid for pid, p in c.products.items() if p.facts.get(plan["attribute"])][:3]}
            if action == "explain"
            else {}
        ),
    )


def markdown(result, c):
    """Single export path for the runner, terminal and browser."""
    text = [result["answer"], *result["notes"]]
    refs = []
    if result["plan"]["action"] == "explain":
        text.append(
            "Catalog terminology · Data Dictionary / "
            + c.dictionary[result["plan"]["attribute"]]["Column name"]
        )
    if result["rows"]:
        header = ["Specification"] + [p["name"] for p in result["products"]]
        lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        for r in result["rows"]:
            cells = []
            for items in r["cells"]:
                values = []
                for i in items:
                    refs.append(i["evidence_id"])
                    mode = i["mode"] + " " if i["mode"] != "Default" else ""
                    values.append(f"{mode}{i['value']} [{i['evidence_id']}]")
                cells.append(" / ".join(values) or "—")
            lines.append("| " + " | ".join([r["label"], *cells]) + " |")
        text.append("\n".join(lines))
    dr = result["decision_record"]
    if dr:
        text.append("## Current requirements\n\n" + " · ".join(dr["requirements"]))
        for p in dr["records"]:
            items = [f"### {p['name']} — {p['overall']} ({p['evaluated_mode']})\n"]
            for x in p["results"]:
                keys = [e["evidence_id"] for e in x["evidence"]]
                refs.extend(keys)
                items.append(
                    f"- {x['result']} · {x['label']} · {x['value'] or '—'} {x['note']} "
                    + " ".join(f"[{k}]" for k in keys)
                )
            items.extend("- Confirm · " + v for v in p.get("confirm_before_ordering", []))
            for ctx in p["context_refs"]:
                refs.append(ctx["evidence_id"])
            text.append("\n".join(items))
    if refs:
        lines = ["## Evidence\n"]
        for k in dict.fromkeys(refs):
            e = c.evidence[k]
            lines.append(
                f"- [{k}] {e.file} p. {e.page} · {e.attribute} · {e.mode} · {_fmt(e.value, e.unit)} "
                + " ".join(e.qualifiers)
            )
        text.append("\n".join(lines))
    return "\n".join(line.rstrip() for line in "\n\n".join(text).splitlines()) + "\n"
