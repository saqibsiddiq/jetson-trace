"""Synthetic PDFs that try to break the pipeline (generated at test time with reportlab)."""

import pytest

reportlab = pytest.importorskip("reportlab")
from pathlib import Path  # noqa: E402

from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import getSampleStyleSheet  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle  # noqa: E402

from trace_ingest.pipeline import run  # noqa: E402

UNICODE_FONT = "Helvetica"
for cand in (
    "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
):
    if Path(cand).exists():
        pdfmetrics.registerFont(TTFont("Uni", cand))
        UNICODE_FONT = "Uni"
        break


def _pdf(path, title, summary, rows=None, font=None):
    ss = getSampleStyleSheet()
    story = [Paragraph(title, ss["Title"]), Paragraph(summary, ss["Normal"])]
    if rows is not None:
        t = Table([["Spec type", "Attribute", "Value"]] + rows)
        t.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("FONTNAME", (0, 0), (-1, -1), font or UNICODE_FONT),
                ]
            )
        )
        story.append(t)
    SimpleDocTemplate(str(path), pagesize=A4).build(story)


@pytest.fixture(scope="module")
def adv(tmp_path_factory):
    d = tmp_path_factory.mktemp("adv")
    _pdf(d / "Acme_NoTable_datasheet.pdf", "Acme Widget", "A brochure with no spec table at all.")
    _pdf(
        d / "Acme_Edge_X1_datasheet.pdf",
        "Edge X1",
        "Acme rugged edge AI system; 4x GbE (PoE opt), optional 5G.",
        [
            ["Identity", "Manufacturer", "Acme"],
            ["I/O", "Ethernet Ports", "4"],
            ["I/O", "USB Ports", "2"],
            ["Power", "Power Input", "9-36 V"],
            ["Power", "Max Power Consumption", "≤ 45 W"],
            ["Memory", "Memory", "16 GB"],
            ["Memory", "Memory", "32 GB"],  # duplicate label, different value
            ["Storage", "Onboard Storage", "0.5 TB"],  # unit variation
            ["I/O", "PoE", "Yes"],
            ["Connectivity", "Cellular", "5G"],
            ["Thermal", "Max Operating Temp (device)", "approx. hot"],  # unparseable
            ["Fancy", "Quantum Flux Capacitor", "3"],  # unknown label
            ["Compatibility", "Compute Module Families", "Jetson Orin NX"],
        ],
    )
    # Built-in Type1 Helvetica cannot encode '≤': the glyph comes out as '£' in the text layer.
    _pdf(
        d / "Acme_Glyph_datasheet.pdf",
        "Glyph Box",
        "Acme system.",
        [["Identity", "Manufacturer", "Acme"], ["Power", "Max Power Consumption", "≤ 45 W"]],
        font="Helvetica",
    )
    (d / "notes.txt").write_text("not a pdf")
    return run(d, tmp_path_factory.mktemp("adv_out"), quiet=True)


def _edge(adv):
    return next(p for p in adv["products"] if p.doc.filename == "Acme_Edge_X1_datasheet.pdf")


def test_unsupported_layout_reported_not_dropped(adv):
    assert any(d.filename == "Acme_NoTable_datasheet.pdf" and d.layout == "unsupported" for d in adv["docs"])
    assert len(adv["products"]) == 2


def test_misencoded_operator_becomes_parse_error_not_a_value(adv):
    glyph = next(p for p in adv["products"] if p.doc.filename == "Acme_Glyph_datasheet.pdf")
    assert glyph.value("system_max_power_w") is None
    assert any(i.kind == "parse_error" and i.product_id == glyph.product_id for i in adv["issues"])


def test_duplicate_label_conflict(adv):
    assert any(i.kind == "conflicting_values" and i.attribute_id == "memory_gb" for i in adv["issues"])


def test_operator_preserved(adv):
    p = _edge(adv)
    f = p.get("system_max_power_w")
    assert f.value == 45 and f.review_status == "needs_review"
    assert any("at most" in q for q in f.qualifiers)


def test_unit_variation_normalized(adv):
    assert _edge(adv).value("onboard_storage_gb") == 500


def test_parse_error_and_unknown_label_visible(adv):
    kinds = [i.kind for i in adv["issues"]]
    assert "parse_error" in kinds and "unmapped_label" in kinds
    assert _edge(adv).value("operating_temp_max_c") is None


def test_optional_markers(adv):
    p = _edge(adv)
    assert any("optional" in q for q in p.get("poe").qualifiers)
    assert any("optional" in q for q in p.get("cellular").qualifiers)


def test_hyphen_range(adv):
    p = _edge(adv)
    assert (p.value("input_voltage_min_v"), p.value("input_voltage_max_v")) == (9, 36)


def test_workbook_still_written(adv):
    assert adv["workbook"].exists()


def test_empty_second_table_rejects_partial_document(tmp_path):
    story = [Paragraph("Widget", getSampleStyleSheet()["Title"])]
    for rows in ([["Memory", "Memory", "8 GB"]], []):
        story.append(Paragraph("Specifications", getSampleStyleSheet()["Normal"]))
        table = Table([["Spec type", "Attribute", "Value"]] + rows)
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
        story.append(table)
    SimpleDocTemplate(str(tmp_path / "widget.pdf"), pagesize=A4).build(story)
    result = run(tmp_path, tmp_path / "out", quiet=True, reference=None)
    assert not result["published"]
    assert any("header without spec rows" in error for error in result["docs"][0].errors)


def test_unmapped_label_is_kept_out_of_product_answers(tmp_path):
    from agent.answers import execute
    from agent.catalog import Catalog
    from agent.tools import Tools

    _pdf(
        tmp_path / "widget.pdf",
        "Widget",
        "New hardware.",
        [["Memory", "Memory", "8 GB"], ["Extra", "Mystery field", "42"]],
    )
    result = run(tmp_path, tmp_path / "out", quiet=True, reference=None)
    assert result["published"]
    c = Catalog(result["workbook"])
    res = execute(Tools(c), {"action": "lookup", "products": list(c.products)})
    assert "memory_gb" in [r["field"] for r in res["rows"]]
    assert not any(r["field"].startswith(("unmapped:", "extra:")) for r in res["rows"])
