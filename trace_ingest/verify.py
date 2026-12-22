"""Validate the exported views against their keyed, page-backed evidence."""

from openpyxl import load_workbook

from .export_xlsx import catalog_columns
from .schema import ATTR, MODE_ATTRIBUTES

REQUIRED_SHEETS = [
    "README",
    "Catalog",
    "Configurations",
    "Evidence",
    "Data Dictionary",
    "Quality Review",
    "Coverage Matrix",
    "Documents",
]


def verify_workbook(path, expected_products: int, expected_facts: int) -> list[str]:
    wb = load_workbook(path)
    errors = [f"Missing sheet {s}" for s in REQUIRED_SHEETS if s not in wb.sheetnames]
    if errors:
        return errors

    def rows(sheet):
        stream = wb[sheet].values
        header = next(stream)
        return [dict(zip(header, r)) for r in stream]

    cat, evidence = rows("Catalog"), rows("Evidence")
    products = {r["Product ID"]: r for r in cat}
    docs = {r["Datasheet file"]: r for r in rows("Documents")}
    ids = {r["Evidence ID"] for r in evidence}
    if len(cat) != expected_products or len(products) != len(cat) or None in products:
        errors.append("Invalid product count or identity")
    if len(evidence) != expected_facts or len(ids) != len(evidence) or None in ids:
        errors.append("Invalid evidence count or duplicate ID")
    if "Catalog" not in wb["Catalog"].tables or not wb["Catalog"].freeze_panes:
        errors.append("Missing table or frozen header")
    facts = {}
    configurations = set()
    for e in evidence:
        pid, attr, mode = e["Product ID"], e["Attribute ID"], e["Mode"]
        key = (pid, attr, mode)
        source = docs.get(e["Datasheet file"], {})
        page = e["PDF page"]
        if (
            pid not in products
            or source.get("Product ID") != pid
            or not isinstance(page, int)
            or not 1 <= page <= source.get("Pages", 0)
            or e["catalog_key"] != "|".join(key)
        ):
            errors.append(f"Bad source for {key}")
        links = set((e["Supporting evidence"] or "").split(", ")) - {""}
        if not links <= ids or (e["Extraction method"] == "rule_inference" and len(links) < 3):
            errors.append(f"Broken evidence links for {key}")
        if attr not in ATTR:
            continue
        num = e["Value (number)"]
        value = e["Value (text)"] if num is None else num
        if (
            value is None
            or (num is not None and e["Value (text)"] is not None)
            or (ATTR[attr].dtype in ("integer", "number")) != (type(num) in (float, int))
            or e["Unit"] != ATTR[attr].unit
        ):
            errors.append(f"Invalid type or unit for {key}")
        if key in facts:
            errors.append(f"Duplicate fact {key}")
        facts[key] = (value, e["Evidence ID"])
        if attr in MODE_ATTRIBUTES:
            configurations.add((pid, mode))
    for pid, r in products.items():
        doc = docs.get(r["Source file"], {})
        if doc.get("Product ID") != pid or doc.get("Pages") != r["Pages"]:
            errors.append(f"Bad catalog source for {pid}")
        for header, attr, mode in catalog_columns():
            expected = (
                facts.get((pid, attr, "Default")) or facts.get((pid, attr, "Base"))
                if mode == "base"
                else facts.get((pid, attr, mode))
            )
            if header not in r or r[header] != (expected[0] if expected else None):
                errors.append(f"Catalog mismatch {pid} / {header}")
    columns = dict(
        zip(
            MODE_ATTRIBUTES,
            [
                "AI performance (TOPS)",
                "AI performance basis",
                "FP4 AI performance (TFLOPS)",
                "FP32 (TFLOPS)",
                "Module power min (W)",
                "Module power max (W)",
                "Memory bandwidth (GB/s)",
            ],
        )
    )
    for row in rows("Configurations"):
        pid, m = row["Product ID"], row["Mode"]
        if (pid, m) not in configurations:
            errors.append(f"Unexpected configuration {pid} {m}")
            continue
        configurations.remove((pid, m))
        if (
            row["Product name"] != products[pid]["Product name"]
            or row["Category"] != products[pid]["Product category"]
        ):
            errors.append(f"Configuration identity mismatch {pid}")
        refs = []
        for attr, col in columns.items():
            fact = facts.get((pid, attr, m))
            value = None
            if fact:
                value, ref = fact
                refs.append(ref)
            elif attr == "ai_tops_basis" and (pid, "ai_tops", m) in facts:
                value = "Not stated"
            if row[col] != value:
                errors.append(f"Configuration mismatch {pid} {m} {col}")
        if row["Evidence IDs"] != ", ".join(refs):
            errors.append(f"Invalid configuration citations {pid} {m}")
    if configurations:
        errors.append("Missing configurations")
    wb.close()
    return errors
