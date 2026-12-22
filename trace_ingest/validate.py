"""Catalog-level validation. Every check appends Issues; nothing is silently fixed."""

from __future__ import annotations

from .extract import Product
from .models import Issue
from .schema import ATTR

NUMERIC = {"number", "integer"}

# Which canonical attributes are meaningful per category (used for the coverage matrix).
SYSTEM_ONLY = {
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
    "poe_standard",
    "poe_option",
    "installed_module",
    "weight_g",
    "ip_rating",
    "dim_1_mm",
    "onboard_storage_gb",
    "mipi_camera_inputs",
    "gmsl_camera_inputs",
    "can_bus",
    "certifications",
}
MODULE_ONLY = {"module_ttp_max_c", "module_tj_max_c", "form_factor", "module_power_max_w"}
SYSTEM_LIKE = {"Integrated System", "Developer Kit", "Board Kit"}


def applicable(attr: str, category: str | None) -> bool:
    if category == "Module":
        return attr not in SYSTEM_ONLY
    if category == "Integrated System":
        return attr not in MODULE_ONLY
    return True  # kits/boards straddle both worlds


def validate(products: list[Product], page_counts: dict[str, int], issues: list[Issue]) -> None:
    ids = [p.product_id for p in products]
    for pid in {i for i in ids if ids.count(i) > 1}:
        issues.append(Issue("error", "duplicate_product_id", pid, "", "Product ID is not unique."))
    names = [str(p.value("product_name")).lower() for p in products]
    for n in {n for n in names if names.count(n) > 1}:
        issues.append(
            Issue("error", "duplicate_product", "", "product_name", f"Two documents describe '{n}'.")
        )

    for p in products:
        if not p.value("product_name"):
            issues.append(Issue("error", "missing_identity", p.product_id, "product_name", "No title found."))
        for f in p.facts:
            if f.page is None or not (1 <= f.page <= page_counts.get(f.filename, 0)):
                issues.append(
                    Issue(
                        "error",
                        "bad_provenance",
                        p.product_id,
                        f.attribute_id,
                        f"Page {f.page} does not exist in {f.filename}.",
                    )
                )
            if f.filename != p.doc.filename:
                issues.append(
                    Issue(
                        "error",
                        "cross_document_evidence",
                        p.product_id,
                        f.attribute_id,
                        "Evidence file differs from the product's datasheet.",
                    )
                )
            a = ATTR.get(f.attribute_id)
            if a and f.value is not None and a.dtype in NUMERIC and not isinstance(f.value, (int, float)):
                issues.append(
                    Issue(
                        "error",
                        "type_error",
                        p.product_id,
                        f.attribute_id,
                        f"Numeric attribute holds {type(f.value).__name__}: {f.value!r}",
                    )
                )
            if a and a.dtype in NUMERIC and isinstance(f.value, bool):
                issues.append(
                    Issue("error", "type_error", p.product_id, f.attribute_id, "Boolean in numeric field.")
                )
        for lo, hi in (
            ("module_power_min_w", "module_power_max_w"),
            ("input_voltage_min_v", "input_voltage_max_v"),
            ("operating_temp_min_c", "operating_temp_max_c"),
        ):
            for mode in p.modes + ["Default"]:
                a, b = p.value(lo, mode), p.value(hi, mode)
                if a is not None and b is not None and a > b:
                    issues.append(
                        Issue("error", "min_gt_max", p.product_id, lo, f"{lo}={a} > {hi}={b} ({mode}).")
                    )
        # Port-count consistency (a count without its flag and vice versa is fine; contradictions are not).
        for flag, count in (
            ("poe", "poe_ports"),
            ("can_bus", "can_ports"),
            ("m2_slot", "m2_slots"),
            ("mpcie", "mpcie_slots"),
            ("serial_com", "serial_ports"),
        ):
            fv, cv = p.value(flag), p.value(count)
            if fv is False and cv:
                issues.append(
                    Issue("error", "flag_count_conflict", p.product_id, flag, f"{flag}=No but {count}={cv}.")
                )
        di, do, tot = p.value("di_channels"), p.value("do_channels"), p.value("dio_channels_total")
        if di is not None and do is not None and tot is not None and di + do != tot:
            issues.append(
                Issue(
                    "warning",
                    "dio_sum_mismatch",
                    p.product_id,
                    "dio_channels_total",
                    f"Digital inputs ({di}) + outputs ({do}) = {di + do}, but total is stated as {tot}.",
                    f"{p.doc.filename}",
                )
            )
        sh, vi = p.get("shock_rating"), p.get("vibration_rating")
        if sh and vi and sh.value == vi.value:
            issues.append(
                Issue(
                    "warning",
                    "duplicate_text",
                    p.product_id,
                    "shock_rating",
                    f"Shock and vibration ratings are identical ('{sh.value}') — possibly a copy error "
                    "in the source; kept verbatim.",
                    f"{p.doc.filename} p{sh.page}, p{vi.page}",
                )
            )
        pp, ep = p.value("poe_ports"), p.value("ethernet_ports")
        if pp is not None and ep is not None and pp > ep:
            issues.append(
                Issue(
                    "error", "poe_exceeds_ethernet", p.product_id, "poe_ports", f"{pp} PoE > {ep} Ethernet."
                )
            )
