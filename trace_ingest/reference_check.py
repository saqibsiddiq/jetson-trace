"""Compare extracted facts with an independently transcribed reference set (QA stage).

The reference file is optional input; it never feeds values into the catalog. It only
measures agreement on the subset of values a reviewer checked against the PDFs.
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import Issue


def check(products, reference_path: Path, issues: list[Issue]) -> dict:
    ref = json.loads(reference_path.read_text())
    values = ref["values"]
    by_file = {p.doc.filename: p for p in products}
    matched, mismatched, missing = 0, [], []
    for r in values:
        p = by_file.get(r["file"])
        f = None
        if p:
            for g in p.facts:
                if (
                    g.attribute_id == r["attribute"]
                    and g.value is not None
                    and (g.mode == r["mode"] or (r["mode"] == "Default" and g.mode in ("Default", "Base")))
                ):
                    f = g
                    break
        if f is None:
            missing.append(r)
            issues.append(
                Issue(
                    "error",
                    "reference_missing",
                    p.product_id if p else "",
                    r["attribute"],
                    f"Reference value {r['value']!r} ({r['mode']}) not extracted.",
                    r["file"],
                )
            )
        elif f.value != r["value"] or f.page != r["page"]:
            mismatched.append(r)
            issues.append(
                Issue(
                    "error",
                    "reference_mismatch",
                    p.product_id,
                    r["attribute"],
                    f"Extracted {f.value!r} p{f.page}; reference {r['value']!r} p{r['page']}.",
                    r["file"],
                )
            )
        else:
            matched += 1
    return {
        "checked": len(values),
        "matched": matched,
        "mismatched": len(mismatched),
        "missing": len(missing),
        "documents": len({r["file"] for r in values}),
        "how": ref.get("_how", ""),
    }
