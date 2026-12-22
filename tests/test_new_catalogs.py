"""Datasheets from new vendors in layouts the original 20 PDFs don't use: no code changes, no AI."""
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("reportlab")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import make_sample_datasheets as M  # noqa: E402

from trace_ingest.pipeline import run  # noqa: E402


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    d = tmp_path_factory.mktemp("mixed")
    for f in (ROOT / "datasheets").glob("*.pdf"):
        shutil.copy(f, d)
    M.main(str(d))
    return run(d, tmp_path_factory.mktemp("mixed_out"), quiet=True)


def prod(r, file):
    return next(p for p in r["products"] if p.doc.filename == file)


def test_new_layouts_publish_alongside_the_originals(mixed):
    assert mixed["published"]
    # The 20 supplied datasheets are not in the repository, so a fresh clone has only the samples.
    originals = 20 if (ROOT / "datasheets").is_dir() else 0
    assert len(mixed["products"]) == originals + 3
    assert {d.filename for d in mixed["docs"] if d.layout == "unsupported"} == {"SAMPLE_Delta_Scan_D9_scanned.pdf"}


def test_generic_table_with_aliases_and_sections(mixed):
    p = prod(mixed, "SAMPLE_Zeta_EdgeBox_Z500.pdf")
    assert p.value("memory_gb") == 16 and p.value("system_max_power_w") == 35
    assert (p.value("operating_temp_min_c"), p.value("operating_temp_max_c")) == (-30, 70)
    assert p.value("product_category") == "Integrated System" and p.value("poe_ports") == 2
    extras = {f.raw_label: f.value for f in p.facts if f.attribute_id.startswith("extra:")}
    assert extras == {"Video Decode": "4x 4K30 H.265", "MTBF": "150,000 hours"}
    assert all(f.page == 1 for f in p.facts if f.value is not None and f.method != "title_text")


def test_headerless_table_across_pages(mixed):
    p = prod(mixed, "SAMPLE_Kappa_Vision_K2.pdf")
    assert p.value("memory_gb") == 8 and p.get("memory_gb").page == 1
    assert p.value("mipi_camera_inputs") == 4 and p.get("mipi_camera_inputs").page == 2


def test_label_value_text_fallback(mixed):
    p = prod(mixed, "SAMPLE_Omega_SmartCam_O1.pdf")
    assert p.value("ai_tops") == 6 and p.value("ip_rating") == "IP67"
    assert p.get("memory_gb").method == "text_line"


def test_unreadable_pdf_does_not_block_and_says_why(mixed):
    d = next(d for d in mixed["docs"] if d.filename.startswith("SAMPLE_Delta"))
    assert "no text layer" in " ".join(d.errors)


def test_assistant_tools_see_new_products_and_additional_specs(mixed):
    from agent.catalog import Catalog
    from agent.tools import Tools
    t = Tools(Catalog(mixed["workbook"]))
    hits = t.search_specs("MTBF")["results"]
    assert [h["product"] for h in hits] == ["Zeta EdgeBox Z500"] and hits[0]["value"] == "150,000 hours"
    r = t.evaluate_requirements([{"kind": "min", "attribute": "memory_gb", "value": 16},
                                 {"kind": "ambient_range", "min_c": -25, "max_c": 65},
                                 {"kind": "category", "value": ["Integrated System"]}])
    assert "Zeta EdgeBox Z500" in [x["name"] for x in r["records"] if x["overall"] == "Verified match"]


def test_alias_config_is_valid():
    from trace_ingest.schema import validate_aliases
    assert validate_aliases() == []
