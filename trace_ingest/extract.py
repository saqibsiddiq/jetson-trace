"""Turn read documents into products and provenance-carrying facts.

All logic here is deterministic: table-label lookup, regex, exact string matching and
explicit rules. Every derived value records which rule produced it.
"""

from __future__ import annotations

import re
from collections import defaultdict

from . import normalize as N
from . import summary_rules as S
from .models import DocumentRead, Fact, Issue
from .reader import split_mode
from .schema import ATTR, DEVICE_TYPE_TO_CATEGORY, LABEL_RULES, MODE_ATTRIBUTES, category_for, resolve_label


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class Product:
    def __init__(self, doc: DocumentRead):
        self.doc = doc
        self.product_id = ""
        self.facts: list[Fact] = []

    # convenience accessors -------------------------------------------------------------
    def get(self, attr: str, mode: str | None = None) -> Fact | None:
        for f in self.facts:
            if f.attribute_id == attr and (mode is None or f.mode == mode) and f.value is not None:
                return f
        return None

    def value(self, attr: str, mode: str | None = None):
        f = self.get(attr, mode)
        return f.value if f else None

    @property
    def modes(self) -> list[str]:
        ms = sorted({f.mode for f in self.facts if f.attribute_id in MODE_ATTRIBUTES})
        return ms or ["Default"]


def _fact(
    prod: Product,
    attr,
    mode,
    parsed: N.Parsed,
    raw_label,
    raw_value,
    page,
    excerpt,
    method,
    status="auto_extracted",
    extra_quals=(),
):
    f = Fact(
        product_id=prod.product_id,
        attribute_id=attr,
        mode=mode,
        value=parsed.value,
        unit=parsed.unit or (ATTR[attr].unit if attr in ATTR else None),
        raw_label=raw_label,
        raw_value=raw_value,
        filename=prod.doc.filename,
        page=page,
        excerpt=excerpt,
        method=method,
        qualifiers=list(parsed.qualifiers) + list(extra_quals),
        review_status=status,
    )
    if any(q.startswith("operator:") for q in f.qualifiers):
        f.review_status = "needs_review"
    prod.facts.append(f)
    return f


def extract_product(doc: DocumentRead, issues: list[Issue]) -> Product:
    prod = Product(doc)
    # Provisional ID; finalised once the manufacturer is known.
    prod.product_id = slugify(doc.title or doc.filename)

    # 1. Spec-table rows ------------------------------------------------------------------
    for row in doc.rows:
        base_label, mode = split_mode(row.label)
        handler, how = resolve_label(base_label)
        method = "table_cell" if row.bbox is not None or doc.layout == "spec_table_v1" or not doc.layout.endswith("text") else "text_line"
        if handler is None:
            issues.append(
                Issue(
                    "info",
                    "unmapped_label",
                    prod.product_id,
                    "",
                    f"Label '{row.label}' has no standard field; kept verbatim as an additional spec. "
                    "Map it in config/label_aliases.json to use it in filters and comparisons.",
                    f"{doc.filename} p{row.page}: {row.excerpt}",
                )
            )
            _fact(
                prod,
                f"extra:{slugify(row.label)}",
                mode or "Default",
                N.Parsed(row.value),
                row.label,
                row.value,
                row.page,
                row.excerpt,
                method,
                status="needs_review",
                extra_quals=["additional spec: not mapped to a standard field; value as printed"],
            )
            continue
        try:
            results = handler(row.value)
        except N.ParseError as exc:
            issues.append(
                Issue(
                    "warning",
                    "parse_error",
                    prod.product_id,
                    base_label,
                    f"{exc} — the value is kept as printed (additional spec) and is not used in filters.",
                    f"{doc.filename} p{row.page}: {row.excerpt}",
                )
            )
            _fact(
                prod,
                f"extra:{slugify(row.label)}",
                mode or "Default",
                N.Parsed(row.value),
                row.label,
                row.value,
                row.page,
                row.excerpt,
                method,
                status="parse_error",
                extra_quals=[f"could not be parsed as a standard value ({exc}); shown as printed"],
            )
            continue
        for attr, parsed in results:
            extra = []
            fmode = mode or "Default"
            if attr == "product_category":
                cat = category_for(str(parsed.value))
                if cat is None:
                    issues.append(
                        Issue(
                            "warning",
                            "unknown_device_type",
                            prod.product_id,
                            attr,
                            f"Device Type '{parsed.value}' is not in the category map; kept verbatim.",
                        )
                    )
                    cat = str(parsed.value)
                extra.append(f"source Device Type: {parsed.value}")
                parsed = N.Parsed(cat)
            if attr == "ai_tops_basis":
                applies = [q for q in parsed.qualifiers if q.startswith("applies to:")]
                if any("base" in q for q in applies):
                    fmode = "Base"
            _fact(
                prod,
                attr,
                fmode,
                parsed,
                row.label,
                row.value,
                row.page,
                row.excerpt,
                method,
                extra_quals=extra,
            )

    # 2. Identity facts from title/summary/filename -----------------------------------------
    if doc.title:
        _fact(
            prod,
            "product_name",
            "Default",
            N.Parsed(doc.title),
            "(document title)",
            doc.title,
            doc.title_page,
            f"Title: {doc.title}",
            "title_text",
        )
    if doc.summary:
        _fact(
            prod,
            "product_summary",
            "Default",
            N.Parsed(doc.summary),
            "(summary paragraph)",
            doc.summary,
            doc.summary_page,
            doc.summary,
            "summary_text",
            status="needs_review",
        )

    # No printed Manufacturer row: accept the maker only when three document signals
    # agree: the file-name prefix, the PDF's Title metadata, and the same name printed
    # on a spec row of the datasheet (cited as the source). A file name alone is never
    # a manufacturer claim.
    prefix = doc.filename.split("_")[0]
    printed = next(
        (r for r in doc.rows if re.search(rf"\b{re.escape(prefix)}\b", r.value)),
        None,
    ) if prefix else None
    if prod.get("manufacturer") is None and printed and doc.pdf_title.startswith(prefix + " "):
        _fact(
            prod,
            "manufacturer",
            "Default",
            N.Parsed(prefix),
            "(PDF Title + file name + printed row)",
            prefix,
            printed.page,
            printed.excerpt,
            "document_metadata",
            extra_quals=[
                f"no Manufacturer row; '{prefix}' agrees in the PDF Title metadata "
                f"('{doc.pdf_title}'), the file name and the printed row cited"
            ],
        )
    # Otherwise the file prefix is only an ID namespace.
    manufacturer = str(prod.value("manufacturer") or prefix)
    title_slug = slugify(doc.title or doc.filename)
    man_slug = slugify(manufacturer)
    prod.product_id = title_slug if title_slug.startswith(man_slug) else f"{man_slug}-{title_slug}"
    for f in prod.facts:
        f.product_id = prod.product_id
    for i in issues:
        if i.product_id == title_slug:
            i.product_id = prod.product_id

    if prod.get("product_category") is None:
        anchors = [
            prod.get("input_voltage_min_v"),
            prod.get("ethernet_ports") or prod.get("usb_ports"),
            prod.get("installed_module") or prod.get("module_family") or prod.get("operating_temp_max_c")
            or prod.get("cooling") or prod.get("weight_g") or prod.get("ip_rating"),
        ]
        if all(anchors):
            support = " + ".join(f"p{f.page} {f.excerpt}" for f in anchors)
            _fact(
                prod,
                "product_category",
                "Default",
                N.Parsed("Integrated System"),
                "(classification rule)",
                anchors[0].raw_value,
                anchors[0].page,
                support,
                "rule_inference",
                status="needs_review",
                extra_quals=[
                    "inferred from DC input, external I/O and compute module. Confirm enclosure and integration."
                    if (prod.get("installed_module") or prod.get("module_family")) else
                    "inferred from DC input, external I/O and an enclosure spec (no compute module named). "
                    "Confirm enclosure and integration."
                ],
            )
        else:
            issues.append(
                Issue(
                    "warning",
                    "category_unknown",
                    prod.product_id,
                    "product_category",
                    "No Device Type row and the system-inference rule did not apply.",
                )
            )
    category = prod.value("product_category")

    # 3. Summary-text rules --------------------------------------------------------------------
    summary = doc.summary
    mentions = S.perf_mentions(summary)
    for attr, pattern, parse in [
        ("pcie_max_gen", r"\bPCIe Gen(\d+)\b", lambda m: N.Parsed(int(m[1]), "gen")),
        (
            "max_ethernet_speed_gbps",
            r"(\d+(?:\.\d+)?)GbE\b",
            lambda m: N.Parsed(float(m[1]), "Gbps", ["advertised link speed only"]),
        ),
        (
            "power_without_dgpu_w",
            r"up to (\d+(?:\.\d+)?) W without dGPU",
            lambda m: N.Parsed(float(m[1]), "W", ["without dGPU only"]),
        ),
        ("mig_support", r"\bMIG-capable\b", lambda m: N.Parsed(True)),
        ("codec_summary", r"\bdual NVDEC/NVENC\b", lambda m: N.Parsed(m[0])),
    ]:
        match = re.search(pattern, summary)
        if match and not prod.get(attr):
            _fact(
                prod,
                attr,
                "Default",
                parse(match),
                "(summary paragraph)",
                match[0],
                doc.summary_page,
                match[0],
                "summary_regex",
                status="needs_review",
                extra_quals=["summary only"],
            )

    # Operating modes: label the unlabelled mode 'Base' when the product also has another mode.
    has_modes = any(
        f.mode not in ("Default", "Base") for f in prod.facts if f.attribute_id in MODE_ATTRIBUTES
    )
    if has_modes:
        for f in prod.facts:
            if f.attribute_id in MODE_ATTRIBUTES and f.mode == "Default":
                f.mode = "Base"

    # AI performance basis from the summary, only on an exact numeric match.
    for f in [f for f in prod.facts if f.attribute_id == "ai_tops" and f.value is not None]:
        if prod.get("ai_tops_basis", f.mode):
            continue
        match = [
            m
            for m in mentions
            if m.unit == "TOPS"
            and m.precision
            and m.value == f.value
            and (m.mode_hint is None or m.mode_hint == f.mode)
        ]
        if match:
            m = match[0]
            basis = f"{m.precision}; {m.sparsity or 'sparsity not stated'}"
            _fact(
                prod,
                "ai_tops_basis",
                f.mode,
                N.Parsed(basis),
                "(summary paragraph)",
                m.excerpt,
                doc.summary_page,
                m.excerpt,
                "summary_regex",
                status="needs_review",
                extra_quals=[f"matched summary figure '{m.excerpt}' to table value {f.value} TOPS"],
            )
    for f in [f for f in prod.facts if f.attribute_id == "fp4_tflops"]:
        for m in mentions:
            if m.unit == "TFLOPS" and m.precision == "FP4" and m.value == f.value and m.sparsity:
                f.review_status = "needs_review"
                f.qualifiers.append(f"{m.sparsity} (per summary: '{m.excerpt}')")
    # Basis qualifiers travel with the TOPS fact so the agent cannot lose them.
    for f in [f for f in prod.facts if f.attribute_id == "ai_tops"]:
        b = prod.get("ai_tops_basis", f.mode)
        f.qualifiers.append(f"basis: {b.value}" if b else "basis: precision/sparsity not stated in datasheet")

    # FP16 figures that only exist in prose.
    for m in mentions:
        if m.precision == "FP16":
            val = round(m.value / 1000, 6) if m.unit == "GFLOPS" else m.value
            _fact(
                prod,
                "fp16_perf_summary",
                "Default",
                N.Parsed(val, "TFLOPS"),
                "(summary paragraph)",
                m.excerpt,
                doc.summary_page,
                m.excerpt,
                "summary_regex",
                status="needs_review",
                extra_quals=["stated in summary prose only; not in spec table"]
                + (["converted from GFLOPS"] if m.unit == "GFLOPS" else []),
            )

    # Summary figures with no table counterpart -> review.
    table_perf = {(f.value) for f in prod.facts if f.attribute_id in ("ai_tops", "fp4_tflops", "fp32_tflops")}
    for m in mentions:
        if m.precision == "FP16":
            continue
        if m.value not in table_perf:
            issues.append(
                Issue(
                    "warning",
                    "summary_table_mismatch",
                    prod.product_id,
                    "ai_tops",
                    f"Summary states '{m.excerpt}' but no spec-table performance value equals {m.value}.",
                    f"{doc.filename} p{doc.summary_page}",
                )
            )

    # Headline figures that may depend on an optional component (e.g. a dGPU).
    deps = S.configuration_dependencies(summary)
    if deps:
        perf = [f for f in prod.facts if f.attribute_id in ("ai_tops", "fp4_tflops")]
        for f in perf:
            f.qualifiers.append("summary mentions configuration-dependent hardware: " + " | ".join(deps))
            f.review_status = "needs_review"
        if perf:
            issues.append(
                Issue(
                    "warning",
                    "configuration_dependent_figure",
                    prod.product_id,
                    perf[0].attribute_id,
                    f"Summary mentions {' | '.join(repr(d) for d in deps)}. The datasheet does not say "
                    f"whether the {perf[0].value} {perf[0].unit} figure requires that configuration.",
                    f"{doc.filename} p{perf[0].page} and p{doc.summary_page}",
                )
            )

    # Optional-feature markers.
    for attr, excerpt in S.optional_markers(summary):
        affected = [
            f
            for f in prod.facts
            if f.attribute_id == attr
            or (attr == "poe" and f.attribute_id in {"poe_ports", "poe_standard", "poe_budget_w"})
        ]
        for f in affected:
            f.qualifiers.append(f"summary marks this as optional: '{excerpt}'")
            f.review_status = "needs_review"
        if attr == "poe" and not prod.get("poe_option"):
            _fact(
                prod,
                "poe_option",
                "Default",
                N.Parsed("Optional"),
                "(summary paragraph)",
                excerpt,
                doc.summary_page,
                excerpt,
                "summary_regex",
                status="needs_review",
            )
        if affected:
            issues.append(
                Issue(
                    "warning",
                    "optional_vs_standard",
                    prod.product_id,
                    attr,
                    f"Spec table lists {ATTR[attr].name} as present ('{affected[0].raw_value}') but the summary says "
                    f"'{excerpt}'. Treat as optional/configuration-dependent until confirmed.",
                    f"{doc.filename} p{affected[0].page} and p{doc.summary_page}",
                )
            )

    # Base module named only in prose.
    if prod.get("installed_module") is None:
        name = S.built_on_module(summary)
        if name:
            _fact(
                prod,
                "installed_module",
                "Default",
                N.Parsed(name),
                "(summary paragraph)",
                name,
                doc.summary_page,
                f"...built on the {name} module...",
                "summary_regex",
                status="needs_review",
            )

    # Part numbers: only the first P/N is attributed; others are reported.
    pns = S.part_numbers(summary)
    if pns:
        _fact(
            prod,
            "part_number",
            "Default",
            N.Parsed(pns[0]),
            "(summary paragraph)",
            pns[0],
            doc.summary_page,
            f"P/N {pns[0]}",
            "summary_regex",
            status="needs_review",
            extra_quals=["first P/N in summary. Confirm attribution before ordering"],
        )
        for other in pns[1:]:
            issues.append(
                Issue(
                    "warning",
                    "unattributed_part_number",
                    prod.product_id,
                    "part_number",
                    f"Summary also mentions P/N {other}; not assigned to this product (likely a related SKU).",
                    f"{doc.filename} p{doc.summary_page}",
                )
            )
    for p in S.prices(summary):
        issues.append(
            Issue(
                "info",
                "commercial_text_ignored",
                prod.product_id,
                "",
                f"Summary contains price text '{p}'. Price remains in the raw summary only. "
                "pricing must come from an authoritative commerce source.",
                f"{doc.filename} p{doc.summary_page}",
            )
        )

    # 4. Context qualifiers -----------------------------------------------------------------
    cond = prod.get("operating_temp_condition")
    for attr in ("operating_temp_min_c", "operating_temp_max_c"):
        f = prod.get(attr)
        if f and cond:
            f.qualifiers.append(f"condition: {cond.value}")
    cooling = prod.value("cooling")
    if cooling and cond and "fanless" in str(cooling).lower() and "airflow" in str(cond.value).lower():
        issues.append(
            Issue(
                "warning",
                "thermal_condition",
                prod.product_id,
                "operating_temp_max_c",
                f"Cooling is '{cooling}' but the operating range condition is '{cond.value}'. "
                "A sealed, no-airflow enclosure is not covered by the stated range.",
                f"{doc.filename} p{cond.page}",
            )
        )
    ff = prod.get("form_factor")
    if ff and category not in (None, "Module"):
        ff.qualifiers.append(f"describes the compute module connector/board, not this {category}")
        issues.append(
            Issue(
                "info",
                "applicability",
                prod.product_id,
                "form_factor",
                f"'{ff.raw_value}' is a module form factor printed on a {category} datasheet; "
                "kept with an applicability qualifier.",
                f"{doc.filename} p{ff.page}",
            )
        )
    if category == "Integrated System":
        for attr in ("ai_tops", "fp32_tflops"):
            for f in [f for f in prod.facts if f.attribute_id == attr]:
                f.qualifiers.append("system-level figure as published by the system vendor")
        m = prod.get("memory_gb")
        if m:
            m.qualifiers.append("system memory as listed by the system vendor")
    if prod.get("max_ethernet_speed_gbps") and prod.get("sfp_qsfp_ports"):
        f = prod.get("max_ethernet_speed_gbps")
        f.qualifiers.append(
            "per-port/lane speed; a QSFP cage may carry several lanes — not an aggregate figure"
        )

    # 5. Duplicate labels within a product ---------------------------------------------------
    seen: dict[tuple, Fact] = {}
    for f in prod.facts:
        if f.value is None or f.attribute_id.startswith("extra:"):
            continue
        key = (f.attribute_id, f.mode)
        if key in seen and seen[key].value != f.value and f.method == seen[key].method:
            for g in (seen[key], f):
                g.review_status = "needs_review"
                g.qualifiers.append("CONFLICT: product has two different values for this attribute")
            issues.append(
                Issue(
                    "warning",
                    "conflicting_values",
                    prod.product_id,
                    f.attribute_id,
                    f"Two values for {f.attribute_id} ({f.mode}): {seen[key].value!r} vs {f.value!r}.",
                    f"{doc.filename} p{seen[key].page}, p{f.page}",
                )
            )
        seen.setdefault(key, f)
    return prod


def link_products(products: list[Product], issues: list[Issue]) -> None:
    """Exact-name links from systems/kits to modules, plus cross-document consistency checks."""
    by_name = defaultdict(list)
    for module in products:
        if module.value("product_category") == "Module" and module.value("product_name"):
            by_name[module.value("product_name").casefold()].append(module)
    modules_by_family = defaultdict(list)
    for p in products:
        if p.value("product_category") == "Module" and p.value("module_family"):
            modules_by_family[str(p.value("module_family")).lower()].append(p)

    for p in products:
        if p.value("product_category") == "Module":
            continue
        inst = p.get("installed_module")
        if inst:
            matches = by_name[str(inst.value).casefold()]
            target = matches[0] if len(matches) == 1 else None
            if target and target is not p:
                _fact(
                    p,
                    "installed_module_product_id",
                    "Default",
                    N.Parsed(target.product_id),
                    inst.raw_label,
                    inst.raw_value,
                    inst.page,
                    inst.excerpt,
                    "catalog_link",
                    status=inst.review_status,
                    extra_quals=[f"exact name match '{inst.value}' -> {target.product_id}"],
                )
                for attr in ("ai_tops", "fp32_tflops", "memory_gb", "gpu_cuda_cores"):
                    s_f = next(
                        (f for f in p.facts if f.attribute_id == attr and f.mode in ("Default", "Base")), None
                    )
                    m_f = next(
                        (f for f in target.facts if f.attribute_id == attr and f.mode in ("Default", "Base")),
                        None,
                    )
                    if s_f and m_f and s_f.value != m_f.value:
                        sb = p.get("ai_tops_basis", s_f.mode)
                        mb = target.get("ai_tops_basis", m_f.mode)
                        issues.append(
                            Issue(
                                "warning",
                                "system_vs_module_mismatch",
                                p.product_id,
                                attr,
                                f"{ATTR[attr].name}: system datasheet says {s_f.value}"
                                f"{' (' + str(sb.value) + ')' if attr == 'ai_tops' and sb else ''}; "
                                f"installed module {target.product_id} says {m_f.value}"
                                f"{' (' + str(mb.value) + ')' if attr == 'ai_tops' and mb else (' (basis not stated)' if attr == 'ai_tops' else '')}. "
                                "Both kept; the system value describes the system as sold.",
                                f"{p.doc.filename} p{s_f.page} vs {target.doc.filename} p{m_f.page}",
                            )
                        )
            else:
                issues.append(
                    Issue(
                        "info",
                        "module_not_in_catalog",
                        p.product_id,
                        "installed_module",
                        f"Installed module '{inst.value}' is not a product in this catalog. Module-level "
                        "specs are deliberately NOT inherited from other variants.",
                        f"{p.doc.filename} p{inst.page}",
                    )
                )
        else:
            fam = p.value("module_family")
            cands = modules_by_family.get(str(fam).lower(), []) if fam else []
            if cands:
                names = ", ".join(c.product_id for c in cands)
                note = ""
                mem = p.value("memory_gb")
                if mem is not None and all(c.value("memory_gb") != mem for c in cands):
                    note = f" System memory ({mem} GB) matches none of them, so confirm the exact variant."
                issues.append(
                    Issue(
                        "info",
                        "family_only_link",
                        p.product_id,
                        "installed_module",
                        f"Datasheet names only the family '{fam}'. Catalog modules in that family: {names}. "
                        f"No module link made.{note}",
                        f"{p.doc.filename}",
                    )
                )
