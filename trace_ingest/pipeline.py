"""Project Trace ingestion pipeline: PDF datasheets -> one Excel catalog.

    python -m trace_ingest --input datasheets --output output

Stages: discover -> read (text, positions, ruled tables) -> map labels -> normalize ->
summary rules -> link products -> validate -> export workbook -> verify workbook.
No LLM, ML, OCR or network calls anywhere in this package.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .export_xlsx import write_workbook
from .extract import extract_product, link_products
from .models import Issue
from .reader import read_document
from .reference_check import check as check_reference
from .validate import validate
from .verify import verify_workbook

WORKBOOK_NAME = "Rapidflare_NVIDIA_Marketplace_Catalog.xlsx"

COVERAGE_ATTRS = [
    "product_category",
    "lifecycle_status",
    "installed_module",
    "ai_tops",
    "ai_tops_basis",
    "fp32_tflops",
    "memory_gb",
    "memory_bandwidth_gbps",
    "onboard_storage_gb",
    "module_power_max_w",
    "system_max_power_w",
    "input_voltage_min_v",
    "module_ttp_max_c",
    "operating_temp_min_c",
    "operating_temp_max_c",
    "cooling",
    "ethernet_ports",
    "poe",
    "poe_ports",
    "usb_ports",
    "mipi_camera_inputs",
    "gmsl_camera_inputs",
    "can_bus",
    "ip_rating",
    "weight_g",
    "certifications",
    "form_factor",
]


DEFAULT_REFERENCE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "reference_values.json"


def run(
    input_dir: Path, output_dir: Path, quiet: bool = False, reference: Path | None = DEFAULT_REFERENCE
) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    all_files = sorted(p for p in input_dir.iterdir() if p.is_file())
    pdfs = [p for p in all_files if p.suffix.lower() == ".pdf"]
    skipped = [p.name for p in all_files if p.suffix.lower() != ".pdf"]

    issues: list[Issue] = []
    docs = [read_document(p) for p in pdfs]
    outcomes: dict[str, str] = {}
    products = []
    for d in docs:
        for e in d.errors:
            # A document the reader can't use is excluded with a visible reason; it never blocks the others.
            issues.append(Issue("warning", "reader", "", "", e, d.filename))
        if d.layout == "unsupported":
            outcomes[d.filename] = "NOT PROCESSED — " + (d.errors[-1] if d.errors else "unsupported layout")
            continue
        products.append(extract_product(d, issues))
    link_products(products, issues)
    validate(products, {d.filename: d.page_count for d in docs}, issues)
    # Quarantine: a product with an integrity error is left out of the catalog (with its reason) instead of
    # blocking every other document. Reference-check and catalog-level errors still block publishing.
    pid_by_file = {p.doc.filename: p.product_id for p in products}
    quarantined = {}
    for i in issues:
        if i.severity == "error" and i.product_id and not i.kind.startswith("reference"):
            quarantined.setdefault(i.product_id, i.message)
    if quarantined:
        products = [p for p in products if p.product_id not in quarantined]
        for p in products:
            p.facts = [f for f in p.facts if not (f.attribute_id == "installed_module_product_id"
                                                   and f.value in quarantined)]
    if not products:
        issues.append(Issue("error", "empty_catalog", "", "", "No supported products."))
    if reference == DEFAULT_REFERENCE and reference.exists():
        files = {v["file"] for v in json.loads(reference.read_text())["values"]}
        if not files.intersection(d.filename for d in docs):
            reference = None
    ref = check_reference(products, reference, issues) if reference and reference.exists() else None

    for d in docs:
        if d.filename in outcomes:
            continue
        p = next((p for p in products if p.doc.filename == d.filename), None)
        if p is None:
            outcomes[d.filename] = "QUARANTINED — " + quarantined.get(pid_by_file.get(d.filename, ""), "integrity error")
            continue
        errs = [i for i in issues if i.product_id == p.product_id and i.severity == "error"]
        outcomes[d.filename] = (
            "Processed with errors — see Quality Review" if errs else "Processed"
        ) + f" → 1 product ({p.product_id})"

    facts = [f for p in products for f in p.facts]
    seen = Counter()
    for f in facts:
        key = (f.product_id, f.attribute_id, f.mode)
        seen[key] += 1
        digest = hashlib.sha256(json.dumps((*key, seen[key])).encode()).hexdigest()
        f.evidence_id = "EV-" + digest[:10].upper()

    populated = [f for f in facts if f.value is not None and not f.attribute_id.startswith("extra:")]
    additional = [f for f in facts if f.attribute_id.startswith("extra:")]
    with_prov = [f for f in populated if f.filename and (f.page is not None)]
    table_rows = sum(len(d.rows) for d in docs)
    mapped_rows = len(
        {
            (f.filename, f.page, f.excerpt)
            for f in facts
            if f.method in ("table_cell", "text_line") and not f.attribute_id.startswith("extra:")
        }
    )
    sev = Counter(i.severity for i in issues)
    kinds = Counter(i.kind for i in issues)
    methods = Counter(f.method for f in populated)
    review = Counter(f.review_status for f in facts)

    metrics = {
        "Files in input folder": (len(all_files), "All files found"),
        "PDFs discovered": (len(pdfs), "*.pdf in input folder"),
        "Non-PDF files skipped": (len(skipped), ", ".join(skipped) or "none"),
        "PDFs processed": (len(products), "Supported layout and at least one table row"),
        "PDFs not processed": (len(pdfs) - len(products), "Unsupported layout / unreadable"),
        "Pages read": (sum(d.page_count for d in docs), "Sum of PDF page counts"),
        "Products identified": (
            len(products),
            "One per processed datasheet (no document lists several variants)",
        ),
        "Spec-table rows read": (table_rows, "Data rows in 'Spec type | Attribute | Value' tables"),
        "Spec-table rows mapped to canonical attributes": (
            mapped_rows,
            "Rows with a label rule and a successful parse",
        ),
        "Unmapped labels": (kinds.get("unmapped_label", 0), "Kept verbatim as additional specs (see Data Dictionary)"),
        "Additional specs (kept verbatim)": (len(additional), "Labels without a standard field; map them in config/label_aliases.json"),
        "Documents quarantined": (len(quarantined), "Excluded because of an integrity error; see Quality Review"),
        "Parse errors": (kinds.get("parse_error", 0), "Rows whose value did not match the expected shape"),
        "Populated values (facts)": (
            len(populated),
            "Non-empty normalized values incl. derived identity facts",
        ),
        "  of which from spec-table cells": (methods.get("table_cell", 0), "method = table_cell"),
        "  of which from summary text": (
            methods.get("summary_regex", 0) + methods.get("summary_text", 0),
            "method = summary_regex / summary_text",
        ),
        "  of which from title": (methods.get("title_text", 0), "method = title_text"),
        "  of which rule-inferred": (methods.get("rule_inference", 0), "method = rule_inference"),
        "  of which catalog links": (methods.get("catalog_link", 0), "method = catalog_link"),
        "  of which from PDF metadata": (methods.get("document_metadata", 0), "method = document_metadata (PDF Title, file name and printed row agree)"),
        "Values with file + page provenance": (
            f"{len(with_prov)} / {len(populated)}",
            "Provenance coverage — NOT an accuracy measure",
        ),
        "Values flagged needs_review": (
            review.get("needs_review", 0),
            "Derived, optional/conflict, or summary-sourced",
        ),
        "Issues — errors": (sev.get("error", 0), "Issue register"),
        "Issues — warnings": (sev.get("warning", 0), "Issue register"),
        "Issues — info": (sev.get("info", 0), "Issue register"),
    }
    if ref:
        metrics["Independently checked values (reference set)"] = (
            ref["checked"],
            f"{ref['documents']} documents; {ref['how']}",
        )
        metrics["  matching value AND page"] = (
            ref["matched"],
            "Accuracy on the checked subset only — unchecked values are not covered",
        )
        metrics["  mismatched"] = (ref["mismatched"], "See issue register (reference_mismatch)")
        metrics["  not extracted"] = (ref["missing"], "See issue register (reference_missing)")
    else:
        metrics["Independently checked values (reference set)"] = ("not run", "No reference file supplied")
    for k, v in sorted(kinds.items()):
        metrics[f"Issue type: {k}"] = (v, "count")

    run_info = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "command": f"python -m trace_ingest --input {input_dir} --output {output_dir}",
        "metrics": metrics,
    }
    wb_path = output_dir / ".candidate.xlsx"
    write_workbook(wb_path, docs, products, facts, issues, outcomes, COVERAGE_ATTRS, run_info)
    problems = verify_workbook(wb_path, expected_products=len(products), expected_facts=len(facts))

    blocking = [i for i in issues if i.severity == "error" and i.product_id not in quarantined]
    publish = not problems and not blocking
    target = output_dir / (WORKBOOK_NAME if publish else "rejected.xlsx")
    wb_path.replace(target)
    wb_path = target
    manifest = {
        "workbook": wb_path.name,
        "published": publish,
        "generated_utc": run_info["generated_utc"],
        "inputs": [
            {"file": d.filename, "sha256": d.sha256, "pages": d.page_count, "outcome": outcomes[d.filename]}
            for d in docs
        ],
        "skipped_non_pdf": skipped,
        "metrics": {k: v[0] for k, v in metrics.items()},
        "workbook_verification_problems": problems,
    }
    (output_dir / ("run_manifest.json" if publish else "rejected.json")).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False)
    )
    if not quiet:
        print(
            f"Processed {len(products)}/{len(pdfs)} PDFs -> {len(products)} products, {len(populated)} values."
        )
        print(f"Provenance: {len(with_prov)}/{len(populated)} values have file+page.")
        print(
            f"Issues: {sev.get('error', 0)} errors, {sev.get('warning', 0)} warnings, {sev.get('info', 0)} info."
        )
        print(f"Workbook: {wb_path}")
        if ref:
            print(
                f"Reference check: {ref['matched']}/{ref['checked']} independently transcribed values match (value and page)."
            )
        if not publish:
            print("REJECTED. Previous published catalog preserved.")
        print(
            "Workbook verification: " + ("OK" if not problems else f"{len(problems)} problem(s): {problems}")
        )
    return {
        "products": products,
        "facts": facts,
        "issues": issues,
        "docs": docs,
        "problems": problems,
        "workbook": wb_path,
        "published": publish,
        "quarantined": quarantined,
        "outcomes": outcomes,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic datasheet -> Excel catalog pipeline (no AI).")
    ap.add_argument(
        "--input", type=Path, default=Path("datasheets"), help="Folder containing the datasheet PDFs"
    )
    ap.add_argument(
        "--output", type=Path, default=Path("output"), help="Folder for the workbook and manifest"
    )
    ap.add_argument(
        "--reference",
        type=Path,
        default=DEFAULT_REFERENCE,
        help="Optional independently transcribed reference values used only to measure accuracy",
    )
    args = ap.parse_args(argv)
    if not args.input.is_dir():
        print(f"Input folder not found: {args.input}", file=sys.stderr)
        return 2
    result = run(args.input, args.output, reference=args.reference)
    return 0 if result["published"] else 1


if __name__ == "__main__":
    sys.exit(main())
