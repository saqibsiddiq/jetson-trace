"""Write the single catalog workbook with openpyxl."""

from __future__ import annotations

from collections import Counter
from textwrap import wrap

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.table import Table, TableStyleInfo

from .extract import Product
from .models import DocumentRead, Fact, Issue
from .schema import ATTR, ATTRIBUTES, MODE_ATTRIBUTES, SUPER_MODE_COLUMNS
from .validate import applicable

HEAD_FILL = PatternFill("solid", fgColor="1F2A37")
HEAD_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
GROUP_FILL = PatternFill("solid", fgColor="E8EEF4")
THIN = Side(style="thin", color="D0D7DE")
STATUS_FILLS = {
    "Extracted": "E6F4EA",
    "Needs review": "FFF4CE",
    "Optional / conflict": "FCE8D5",
    "Not stated": "F2F2F2",
    "Not applicable": "FFFFFF",
}

CATALOG_EXCLUDE = {
    "product_summary",
    "ai_tops_basis",
}  # basis is added explicitly next to ai_tops


_ATTR_NAME = {a.id: a.name for a in ATTRIBUTES}


def _check_note(f: Fact) -> tuple[str, str] | None:
    """(field, plain-English reason) when a value needs checking before it is quoted."""
    if (
        f.review_status == "auto_extracted"
        or f.attribute_id == "product_summary"
        or f.attribute_id.startswith("extra:")
        or f.method == "catalog_link"
    ):
        return None
    attr = f.attribute_id
    if attr.startswith("poe"):
        name = "PoE"
    elif attr == "ai_tops_basis":
        name = "AI TOPS"
    else:
        name = _ATTR_NAME.get(attr, attr).split(" (")[0]
    quals = "\n".join(f.qualifiers)
    if f.method == "rule_inference":
        reason = "inferred from the specs, not printed; confirm"
    elif attr == "ai_tops_basis":
        reason = "sparsity not stated" if "not stated" in str(f.value) else "sparse figure"
    elif "optional" in quals:
        reason = "optional, per the summary"
    elif "basis" in quals and "not stated" in quals:
        reason = "precision and sparsity not stated"
    elif "sparse" in quals:
        reason = "sparse figure"
    elif f.method.startswith("summary") or "summary only" in quals:
        reason = "stated in the summary text only"
    elif f.review_status == "parse_error":
        reason = "printed value could not be parsed"
    else:
        reason = "check the source"
    return name, reason


def _check_text(facts: list[Fact], n_issues: int) -> str:
    """One line per product: fields that share a reason are listed together."""
    first: dict[str, str] = {}
    for f in facts:
        note = _check_note(f)
        if note:
            first.setdefault(*note)
    by_reason: dict[str, list[str]] = {}
    for name, reason in first.items():
        by_reason.setdefault(reason, []).append(name)
    notes = [f"{', '.join(names)}: {reason}" for reason, names in by_reason.items()]
    if n_issues:
        notes.append(f"{n_issues} note{'s' if n_issues > 1 else ''} on the Quality Review sheet")
    return "; ".join(notes)


def catalog_columns() -> list[tuple[str, str, str]]:
    """(column_header, attribute_id, mode) in display order."""
    cols: list[tuple[str, str, str]] = []
    for a in ATTRIBUTES:
        if a.id in CATALOG_EXCLUDE:
            continue
        cols.append((a.name, a.id, "base"))
        if a.id == "ai_tops":
            cols.append(("AI basis (base/default)", "ai_tops_basis", "base"))
        if a.id in SUPER_MODE_COLUMNS:
            cols.append(
                (
                    a.name.replace(" (", ", Super mode (", 1)
                    if "(" in a.name
                    else a.name + ", Super mode",
                    a.id,
                    "Super",
                )
            )
        if a.id == "ai_tops":
            cols.append(("AI basis (Super mode)", "ai_tops_basis", "Super"))
    return cols


# Catalog layout. The first block holds what a buyer filters on, whatever its subject.
# In each later block the first `shown` columns stay visible and the rest fold behind
# the +/- button above them. A schema field not listed here joins its subject's block.
KEY_COLUMNS = [
    ("product_name", "base"),
    ("manufacturer", "base"),
    ("product_category", "base"),
    ("module_family", "base"),
    ("lifecycle_status", "base"),
    ("_flags", ""),
    ("ai_tops", "base"),
    ("ai_tops_basis", "base"),
    ("ai_tops", "Super"),
    ("ai_tops_basis", "Super"),
    ("fp4_tflops", "base"),
    ("memory_gb", "base"),
    ("module_power_min_w", "base"),
    ("module_power_max_w", "base"),
    ("module_power_min_w", "Super"),
    ("module_power_max_w", "Super"),
    ("operating_temp_min_c", "base"),
    ("operating_temp_max_c", "base"),
    ("operating_temp_condition", "base"),
    ("mipi_camera_inputs", "base"),
    ("gmsl_camera_inputs", "base"),
    ("poe", "base"),
    ("poe_ports", "base"),
    ("can_bus", "base"),
]
# name, header colour, subjects, columns that stay visible
BLOCKS = [
    ("Key specs", "19352E", (), ()),
    ("Compute and memory", "2F5D8C", ("Compute", "Memory & storage"), ("gpu_architecture",)),
    (
        "Power and thermal",
        "8A4B14",
        ("Power & thermal",),
        ("input_voltage_min_v", "input_voltage_max_v", "cooling"),
    ),
    ("Ports and connectivity", "5B4590", ("I/O", "Connectivity"), ("ethernet_ports", "usb_ports")),
    ("Physical and compliance", "35675F", ("Physical", "Compliance"), ("form_factor", "certifications")),
    ("Source and product details", "4A5568", ("Identity", "Software", "Ecosystem"), ("product_id", "_file")),
]


def catalog_layout() -> list[tuple[str, str, str, str, bool]]:
    """(column_header, attribute_id, mode, header_colour, folded) in display order."""
    extra = [
        ("Product ID", "product_id", ""),
        ("Check before quoting", "_flags", ""),
        ("Source file", "_file", ""),
        ("Pages", "_pages", ""),
    ]
    rest = {(attr, mode): header for header, attr, mode in catalog_columns() + extra}
    layout = [(rest.pop(k), *k, BLOCKS[0][1], False) for k in KEY_COLUMNS]
    for i, (_, colour, subjects, shown) in enumerate(BLOCKS[1:], 1):
        last = i == len(BLOCKS) - 1  # also takes anything no other block claims
        keys = [k for k in rest if last or k[0] in ATTR and ATTR[k[0]].group in subjects]
        keys.sort(key=lambda k: shown.index(k[0]) if k[0] in shown else len(shown))
        layout += [(rest.pop(k), *k, colour, k[0] not in shown) for k in keys]
    return layout


def _cell_fact(p: Product, attr: str, mode: str) -> Fact | None:
    if mode == "base":
        for m in ("Default", "Base"):
            f = p.get(attr, m)
            if f:
                return f
        return None
    return p.get(attr, mode)


def _style_header(ws, ncols: int, row: int = 1):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[row].height = 42


def _table(ws, name: str, nrows: int, ncols: int, start_row: int = 1):
    ref = f"A{start_row}:{get_column_letter(ncols)}{start_row + max(nrows, 1)}"
    t = Table(displayName=name, ref=ref)
    t.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=True)
    ws.add_table(t)


def _widths(ws, widths: dict[int, float] | None = None, default=14, cap=60):
    for col in ws.iter_cols(min_row=1, max_row=min(ws.max_row, 200)):
        idx = col[0].column
        if widths and idx in widths:
            w = widths[idx]
        else:
            longest = max(
                (len(str(c.value)) for c in col if c.value is not None), default=default
            )
            w = min(max(default, longest * 0.9), cap)
        ws.column_dimensions[get_column_letter(idx)].width = w


def _start_page(ws, run_info, products, facts, docs):
    """Opening page and internal workbook links that also work offline."""
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 86
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.tabColor = "78AF36"

    def line(label, description="", *, dark=False, link=None, height=33):
        row = ws.max_row + 1 if ws["A1"].value else 1
        if not description:
            ws.merge_cells(start_row=row, end_row=row, start_column=1, end_column=2)
        for col, value in enumerate(
            (label, description) if description else (label,), 1
        ):
            cell = ws.cell(row, col, value)
            fill = (
                "19352E"
                if dark
                else (
                    "E8F4D8"
                    if link and col == 1
                    else ("F0F6F3" if row % 2 == 0 else "FAFCFB")
                )
            )
            cell.fill = PatternFill("solid", fgColor=fill)
            cell.font = Font(
                name="Calibri",
                size=18 if row == 1 else 11,
                bold=col == 1,
                color="FFFFFF"
                if dark
                else ("306112" if link and col == 1 else "19352E"),
                underline="single" if link and col == 1 else None,
            )
            cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
            if link and col == 1:
                cell.hyperlink = Hyperlink(
                    ref=cell.coordinate, location=link, display=label
                )
        ws.row_dimensions[row].height = height

    line("NVIDIA Marketplace    /    Jetson & IGX catalog", dark=True, height=49)
    line(
        "RAPIDFLARE   •   TRACE",
        f"{products} products    /    {docs} documents    /    {facts} evidence records",
        height=35,
    )
    line("01    Open a worksheet", dark=True, height=26)
    for name, description in [
        (
            "Catalog",
            "One row per product, key specs first. Hover over a value to see its file, page and original text. Click + above the columns for more fields, or 2 at the top left to show all.",
        ),
        (
            "Configurations",
            "Compare performance and power for the same operating mode. Check precision and sparsity before ranking TOPS.",
        ),
        (
            "Evidence",
            "Filter by evidence ID, or by product ID, attribute ID and mode. Read the source excerpt and qualifiers.",
        ),
        (
            "Quality Review",
            "Check extraction counts and the issue register. Confirm optional and conflicting claims before quoting.",
        ),
        (
            "Coverage Matrix",
            "Distinguish missing specifications from inapplicable fields, options and values that need review.",
        ),
        (
            "Data Dictionary",
            "Find the meaning, unit, normalization and reason for including each field.",
        ),
        (
            "Documents",
            "Verify filenames, page counts, file fingerprints and processing outcomes.",
        ),
    ]:
        line(name, description, link=f"'{name}'!A1", height=39)
    line("02    Jump to a catalog column", dark=True, height=26)
    columns = {
        key: get_column_letter(i)
        for i, (_, key, mode, *_rest) in enumerate(catalog_layout(), 1)
        if mode == "base"
    }
    for label, key, description in [
        (
            "Compute and memory",
            "ai_tops",
            "Keep Base and Super values separate. FP4 TFLOPS and INT8 TOPS measure different operations.",
        ),
        (
            "Power and thermal",
            "module_power_min_w",
            "Separate module power from system draw and input voltage. Plate and junction temperatures are different from ambient limits.",
        ),
        (
            "Camera and control",
            "mipi_camera_inputs",
            "Check powered ports, power budget, GMSL inputs and CAN. A listed interface may be optional.",
        ),
    ]:
        line(label, description, link=f"'Catalog'!{columns[key]}2", height=41)
    line("03    Why it is built this way", dark=True, height=26)
    for label, description in [
        (
            "One row per product",
            "Customers filter and compare products. Each value is one typed cell with its unit in the header, so \"memory at least 8 GB\" is a filter.",
        ),
        (
            "Base and Super kept apart",
            "Orin NX 16GB lists 100 TOPS at up to 25 W, or 157 TOPS at up to 40 W. One shared column could pair 157 TOPS with 25 W, which the datasheet never claims.",
        ),
        (
            "Blanks stay blank",
            "Nothing is guessed or copied from a related product. Only a printed zero or No means absent. Coverage Matrix says whether a priority field is not stated or not applicable.",
        ),
        (
            "Amber cells",
            "The value came from summary text, was inferred, or conflicts with another statement. \"Check before quoting\" gives the reason in plain words.",
        ),
    ]:
        line(label, description, height=41)
    line("04    Reading the evidence", dark=True, height=26)
    line(
        "Derived fields",
        "Category and module links can be inferred. Check the extraction method and supporting IDs before relying on a match.",
        height=40,
    )
    line(
        "Generated in Python",
        f"{run_info['generated_utc']}   /   Deterministic PDF extraction without AI",
        height=32,
    )


def _source_note(cell, fact):
    if fact is None or fact.value is None:
        return
    details = [
        f"{fact.filename}  ·  p. {fact.page}",
        f"{fact.raw_label}  ·  {fact.raw_value}",
        f"{fact.mode}  /  {fact.method}  /  {fact.evidence_id}",
        *fact.qualifiers,
    ]
    cell.comment = Comment("\n".join(details), "Trace")
    cell.comment.width = 365
    cell.comment.height = min(
        380, 48 + 17 * sum(max(1, len(wrap(str(t), 46))) for t in details)
    )
    if fact.review_status == "needs_review":
        cell.fill = PatternFill("solid", fgColor="FFF0CD")


def _fit_sheet(sheet):
    sheet.sheet_properties.tabColor = (
        "317669" if sheet.title in ("Catalog", "Configurations") else "64798B"
    )
    sheet.sheet_view.zoomScale = 85
    sheet.print_title_rows = "1:1"
    sheet.page_setup.orientation = "landscape"
    if not sheet.freeze_panes:
        sheet.freeze_panes = "B2"
    for row in sheet.iter_rows():
        header = row[0].value == "Issue #" or row[0].row == 1
        lines = 1
        for c in row:
            if c.value is None:
                continue
            width = sheet.column_dimensions[c.column_letter].width
            chars = max(6, int(width * 0.89) - (4 if header else 1))
            count = sum(
                max(1, len(wrap(part, chars))) for part in str(c.value).splitlines()
            )
            lines = max(lines, count)
            centred = (
                not header
                and sheet.title in ("Catalog", "Configurations")
                and isinstance(c.value, (int, float))
            )
            c.alignment = Alignment(
                wrap_text=True,
                vertical="center" if header else "top",
                horizontal="center" if centred else None,
            )
        sheet.row_dimensions[row[0].row].height = min(
            405, max(46 if header else 26, lines * 16 + 9)
        )


def write_workbook(
    path,
    docs: list[DocumentRead],
    products: list[Product],
    facts: list[Fact],
    issues: list[Issue],
    outcomes: dict[str, str],
    coverage_attrs: list[str],
    run_info: dict,
):
    wb = Workbook()

    # ---------------------------------------------------------------- README
    ws = wb.active
    ws.title = "README"
    issue_by_product = Counter(
        i.product_id for i in issues if i.severity in ("error", "warning")
    )
    _start_page(ws, run_info, len(products), len(facts), len(docs))

    # ---------------------------------------------------------------- Catalog
    ws = wb.create_sheet("Catalog")
    layout = catalog_layout()
    cols = [c[:3] for c in layout]
    ws.append([c[0] for c in cols])
    for p in products:
        row = []
        for header, attr, mode in cols:
            if attr == "product_id":
                row.append(p.product_id)
            elif attr == "_flags":
                row.append(_check_text(p.facts, issue_by_product.get(p.product_id, 0)))
            elif attr == "_file":
                row.append(p.doc.filename)
            elif attr == "_pages":
                row.append(p.doc.page_count)
            else:
                f = _cell_fact(p, attr, mode)
                v = None if f is None else f.value
                if isinstance(v, bool):
                    v = "Yes" if v else "No"
                row.append(v)
        ws.append(row)
        for i, (_, attr, mode) in enumerate(cols, 1):
            if mode:
                _source_note(ws.cell(ws.max_row, i), _cell_fact(p, attr, mode))
    _style_header(ws, len(cols))
    _table(ws, "Catalog", len(products), len(cols))
    ws.freeze_panes = "B2"
    wide = {"product_name": 36, "_flags": 58, "product_id": 40}
    _widths(
        ws,
        {
            i: wide.get(c[1], 16)
            for i, c in enumerate(cols, 1)
            if c[1] in wide or c[1] in ATTR and ATTR[c[1]].dtype in ("number", "integer")
        },
        default=15,
        cap=44,
    )
    ws.sheet_properties.outlinePr.summaryRight = False  # button sits left of its block
    previous = False
    for i, (*_, colour, folded) in enumerate(layout, 1):
        ws.cell(1, i).fill = PatternFill("solid", fgColor=colour)
        dim = ws.column_dimensions[get_column_letter(i)]
        if folded:
            dim.outlineLevel, dim.hidden = 1, True
            if not previous:
                ws.column_dimensions[get_column_letter(i - 1)].collapsed = True
        previous = folded
    for r in ws.iter_rows(min_row=2):
        for c in r:
            c.alignment = Alignment(vertical="top", wrap_text=True)

    # ---------------------------------------------------------------- Configurations
    ws = wb.create_sheet("Configurations")
    hdr = [
        "Product ID",
        "Product name",
        "Category",
        "Mode",
        "AI performance (TOPS)",
        "AI performance basis",
        "FP4 AI performance (TFLOPS)",
        "FP4 qualifiers",
        "FP32 (TFLOPS)",
        "Module power min (W)",
        "Module power max (W)",
        "Memory bandwidth (GB/s)",
        "Evidence IDs",
        "Notes",
    ]
    ws.append(hdr)
    n = 0
    for p in products:
        modes = sorted({f.mode for f in p.facts if f.attribute_id in MODE_ATTRIBUTES})
        for m in modes:
            g = {a: p.get(a, m) for a in MODE_ATTRIBUTES}
            ev = ", ".join(f.evidence_id for f in g.values() if f)
            notes = []
            if g["ai_tops"] and not g["ai_tops_basis"]:
                notes.append(
                    "TOPS basis not stated — do not compare with figures of a known basis"
                )
            if m == "Super":
                notes.append("Super mode figures; pair only with Super-mode power")
            ws.append(
                [
                    p.product_id,
                    p.value("product_name"),
                    p.value("product_category"),
                    m,
                    g["ai_tops"].value if g["ai_tops"] else None,
                    g["ai_tops_basis"].value
                    if g["ai_tops_basis"]
                    else ("Not stated" if g["ai_tops"] else None),
                    g["fp4_tflops"].value if g["fp4_tflops"] else None,
                    "; ".join(q for q in g["fp4_tflops"].qualifiers)
                    if g["fp4_tflops"]
                    else None,
                    g["fp32_tflops"].value if g["fp32_tflops"] else None,
                    g["module_power_min_w"].value if g["module_power_min_w"] else None,
                    g["module_power_max_w"].value if g["module_power_max_w"] else None,
                    g["memory_bandwidth_gbps"].value
                    if g["memory_bandwidth_gbps"]
                    else None,
                    ev,
                    "; ".join(notes),
                ]
            )
            for i, attr in zip((5, 6, 7, 9, 10, 11, 12), MODE_ATTRIBUTES):
                _source_note(ws.cell(ws.max_row, i), g[attr])
            n += 1
    _style_header(ws, len(hdr))
    _table(ws, "Configurations", n, len(hdr))
    ws.freeze_panes = "C2"
    _widths(ws, {1: 38, 2: 34, 8: 40, 13: 40, 14: 60})

    # ---------------------------------------------------------------- Evidence
    ws = wb.create_sheet("Evidence")
    hdr = [
        "Evidence ID",
        "catalog_key",
        "Product ID",
        "Attribute ID",
        "Attribute",
        "Mode",
        "Value (number)",
        "Value (text)",
        "Unit",
        "Original label",
        "Original value",
        "Datasheet file",
        "PDF page",
        "Source excerpt",
        "Qualifiers / conditions",
        "Extraction method",
        "Review status",
    ]
    hdr.append("Supporting evidence")
    ws.append(hdr)
    refs = {(f.product_id, f.attribute_id): f.evidence_id for f in facts}
    for f in facts:
        support = []
        if f.method == "rule_inference":
            support = [
                refs.get((f.product_id, k))
                for k in (
                    "input_voltage_min_v",
                    "ethernet_ports",
                    "usb_ports",
                    "module_family",
                    "installed_module",
                )
            ]
        if f.method == "catalog_link":
            support = [
                refs.get((f.product_id, "installed_module")),
                refs.get((f.value, "product_name")),
            ]
        if f.method == "summary_regex" or any("summary" in q for q in f.qualifiers):
            support.append(refs.get((f.product_id, "product_summary")))
        num = (
            f.value
            if isinstance(f.value, (int, float)) and not isinstance(f.value, bool)
            else None
        )
        txt = (
            None
            if num is not None
            else ("Yes" if f.value is True else "No" if f.value is False else f.value)
        )
        ws.append(
            [
                f.evidence_id,
                f"{f.product_id}|{f.attribute_id}|{f.mode}",
                f.product_id,
                f.attribute_id,
                ATTR[f.attribute_id].name if f.attribute_id in ATTR else f.raw_label,
                f.mode,
                num,
                txt,
                f.unit,
                f.raw_label,
                f.raw_value,
                f.filename,
                f.page,
                f.excerpt,
                "\n".join(f.qualifiers) or None,
                f.method,
                f.review_status,
                ", ".join(filter(None, support)),
            ]
        )
    _style_header(ws, len(hdr))
    _table(ws, "Evidence", len(facts), len(hdr))
    ws.freeze_panes = "B2"
    for r in ws.iter_rows(min_row=2):
        for cell in r:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    _widths(ws, {2: 50, 3: 36, 10: 30, 11: 30, 14: 60, 15: 60}, cap=50)

    # ---------------------------------------------------------------- Data Dictionary
    ws = wb.create_sheet("Data Dictionary")
    hdr = [
        "Attribute ID",
        "Column name",
        "Group",
        "Data type",
        "Canonical unit",
        "Applies to",
        "Meaning",
        "Normalization rule",
        "Why it matters for selection",
        "Populated (products)",
    ]
    ws.append(hdr)
    pop = Counter((f.attribute_id, f.product_id) for f in facts if f.value is not None)
    pop_by_attr = Counter(a for (a, _p) in pop)
    for a in ATTRIBUTES:
        ws.append(
            [
                a.id,
                a.name,
                a.group,
                a.dtype,
                a.unit,
                a.applies_to,
                a.meaning,
                a.normalization,
                a.why,
                pop_by_attr.get(a.id, 0),
            ]
        )
    # Additional specs: labels without a standard field, generated from the documents themselves.
    extra_labels: dict[str, Counter] = {}
    for f in facts:
        if f.attribute_id.startswith("extra:"):
            extra_labels.setdefault(f.attribute_id, Counter())[f.raw_label] += 1
    for aid, labels in sorted(extra_labels.items()):
        label = labels.most_common(1)[0][0]
        ws.append(
            [
                aid,
                label,
                "Additional (unmapped)",
                "text",
                None,
                "Products whose datasheet lists it",
                f"Specification printed as '{label}' in the datasheet. Not mapped to a standard field.",
                "Kept verbatim. Add the label to config/label_aliases.json to normalise it into a standard field.",
                "Lets the assistant find and cite specs that the standard schema does not cover.",
                pop_by_attr.get(aid, 0),
            ]
        )
    _style_header(ws, len(hdr))
    _table(ws, "DataDictionary", len(ATTRIBUTES) + len(extra_labels), len(hdr))
    ws.freeze_panes = "B2"
    _widths(ws, {7: 60, 8: 60, 9: 50}, cap=60)
    for r in ws.iter_rows(min_row=2):
        for c in r:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    # ---------------------------------------------------------------- Quality Review
    ws = wb.create_sheet("Quality Review")
    ws.append(["Metric", "Value", "How it is measured"])
    metrics = run_info["metrics"]
    for k, (v, how) in metrics.items():
        ws.append([k, v, how])
    _style_header(ws, 3)
    _table(ws, "QualityMetrics", len(metrics), 3)
    start = len(metrics) + 4
    ws.cell(row=start - 1, column=1, value="Issue register").font = Font(
        bold=True, size=12
    )
    hdr = ["Issue #", "Severity", "Type", "Product ID", "Attribute", "Message", "Where"]
    for c, h in enumerate(hdr, 1):
        ws.cell(row=start, column=c, value=h)
    _style_header(ws, len(hdr), row=start)
    order = {"error": 0, "warning": 1, "info": 2}
    for i, iss in enumerate(
        sorted(issues, key=lambda x: (order[x.severity], x.kind, x.product_id)), start=1
    ):
        for c, v in enumerate(
            [
                f"Q-{i:03d}",
                iss.severity,
                iss.kind,
                iss.product_id,
                iss.attribute_id,
                iss.message,
                iss.evidence,
            ],
            1,
        ):
            cell = ws.cell(row=start + i, column=c, value=v)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    _table(ws, "IssueRegister", len(issues), len(hdr), start_row=start)
    _widths(ws, {1: 40, 2: 14, 3: 70, 4: 36, 5: 22, 6: 90, 7: 50})

    # ---------------------------------------------------------------- Coverage Matrix
    ws = wb.create_sheet("Coverage Matrix")
    hdr = ["Product ID", "Category"] + [ATTR[a].name for a in coverage_attrs]
    ws.append(hdr)
    for p in products:
        cat = p.value("product_category")
        row = [p.product_id, cat]
        for a in coverage_attrs:
            fs = [f for f in p.facts if f.attribute_id == a and f.value is not None]
            if fs:
                if any(
                    "optional" in q or "CONFLICT" in q for f in fs for q in f.qualifiers
                ):
                    row.append("Optional / conflict")
                elif any(f.review_status == "needs_review" for f in fs):
                    row.append("Needs review")
                else:
                    row.append("Extracted")
            else:
                row.append("Not stated" if applicable(a, cat) else "Not applicable")
        ws.append(row)
    _style_header(ws, len(hdr))
    for r in ws.iter_rows(min_row=2, min_col=3):
        for c in r:
            c.fill = PatternFill("solid", fgColor=STATUS_FILLS.get(c.value, "FFFFFF"))
            c.border = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
    ws.freeze_panes = "C2"
    _widths(ws, {1: 38, 2: 18}, default=13, cap=16)
    for c in range(3, len(hdr) + 1):
        ws.cell(row=1, column=c).alignment = Alignment(
            wrap_text=True, text_rotation=0, vertical="center"
        )

    # ---------------------------------------------------------------- Documents
    ws = wb.create_sheet("Documents")
    hdr = [
        "Datasheet file",
        "SHA-256",
        "Pages",
        "Text layer",
        "Layout",
        "Product ID",
        "Product name",
        "Category",
        "Spec-table rows read",
        "Values extracted",
        "Outcome",
        "Reader errors",
    ]
    ws.append(hdr)
    pid_by_file = {p.doc.filename: p for p in products}
    for d in docs:
        p = pid_by_file.get(d.filename)
        ws.append(
            [
                d.filename,
                d.sha256,
                d.page_count,
                "Yes" if d.text_layer else "No",
                d.layout,
                p.product_id if p else None,
                p.value("product_name") if p else None,
                p.value("product_category") if p else None,
                len(d.rows),
                sum(
                    1 for f in facts if f.filename == d.filename and f.value is not None
                ),
                outcomes[d.filename],
                "; ".join(d.errors) or None,
            ]
        )
    _style_header(ws, len(hdr))
    _table(ws, "Documents", len(docs), len(hdr))
    _widths(ws, {2: 37}, cap=48)

    for sheet in wb:
        sheet.sheet_view.showGridLines = False
        if sheet.title != "README":
            _fit_sheet(sheet)
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    wb.save(path)
