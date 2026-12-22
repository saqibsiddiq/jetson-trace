from openpyxl import load_workbook

from trace_ingest.verify import REQUIRED_SHEETS


def _product(run_result, pid):
    return next(p for p in run_result["products"] if p.product_id == pid)


def test_workbook_opens_and_verifies(run_result):
    assert run_result["problems"] == []
    wb = load_workbook(run_result["workbook"])
    assert wb.sheetnames == REQUIRED_SHEETS
    rows = list(wb["Catalog"].iter_rows(min_row=2, values_only=True))
    assert len(rows) == 20


def test_numeric_columns_are_numeric(run_result):
    wb = load_workbook(run_result["workbook"])
    ws = wb["Catalog"]
    header = [c.value for c in ws[1]]
    for col in ("Memory (GB)", "AI performance (TOPS)", "Module power envelope max (W)", "Ethernet ports"):
        i = header.index(col)
        for r in ws.iter_rows(min_row=2, values_only=True):
            assert r[i] is None or isinstance(r[i], (int, float)), (col, r[i])


def test_missing_is_not_zero(run_result):
    blox = _product(run_result, "ai-blox-blox-mx1010-1")
    assert blox.value("memory_gb") is None  # not stated -> blank, NOT 4 GB from the Nano module
    assert blox.value("ai_tops") is None
    thor = _product(run_result, "nvidia-jetson-agx-thor-t5000")
    assert thor.value("tensor_cores") is None  # absent row stays absent
    nano = _product(run_result, "nvidia-jetson-nano")
    assert nano.value("tensor_cores") == 0  # explicit 0 kept


def test_modes_are_not_mixed(run_result):
    p = _product(run_result, "nvidia-jetson-orin-nano-8gb")
    assert p.value("ai_tops", "Base") == 40 and p.value("module_power_max_w", "Base") == 15
    assert p.value("ai_tops", "Super") == 67 and p.value("module_power_max_w", "Super") == 25


def test_optional_feature_flagged(run_result):
    seeed = _product(run_result, "seeed-studio-recomputer-industrial-j2012")
    poe = seeed.get("poe")
    assert poe.value is True and poe.review_status == "needs_review"
    assert any("optional" in q for q in poe.qualifiers)


def test_variants_not_inherited(run_result):
    aetina = _product(run_result, "aetina-aib-mn33-s1")
    assert aetina.value("installed_module") == "Jetson Orin NX 8GB"
    assert aetina.value("installed_module_product_id") is None  # catalog only has Orin NX 16GB
    vecow = _product(run_result, "vecow-eac-2100")
    assert vecow.value("installed_module_product_id") is None and vecow.value("memory_gb") == 8
    neousys = _product(run_result, "neousys-nru-120s")
    assert neousys.value("installed_module_product_id") == "nvidia-jetson-agx-xavier-32gb"


def test_expected_review_issues_raised(run_result):
    got = {(i.kind, i.product_id) for i in run_result["issues"]}
    assert ("system_vs_module_mismatch", "neousys-nru-120s") in got
    assert ("optional_vs_standard", "seeed-studio-recomputer-industrial-j2012") in got
    assert ("thermal_condition", "seeed-studio-recomputer-industrial-j2012") in got
    assert ("configuration_dependent_figure", "nvidia-igx-orin-700") in got
    assert ("configuration_dependent_figure", "nvidia-igx-t5000") not in got  # regression: negated dGPU
    assert ("unattributed_part_number", "nvidia-igx-t5000") in got


def test_ai_basis_never_invented(run_result):
    for p in run_result["products"]:
        for f in p.facts:
            if f.attribute_id == "ai_tops":
                assert any(q.startswith("basis:") for q in f.qualifiers)
    # Orin Nano base 40 TOPS has no stated basis; Super 67 is INT8 per summary
    p = _product(run_result, "nvidia-jetson-orin-nano-8gb")
    assert p.get("ai_tops_basis", "Base") is None
    assert p.value("ai_tops_basis", "Super") == "INT8; sparsity not stated"


def test_empty_run_preserves_published_artifact(tmp_path):
    from trace_ingest.pipeline import WORKBOOK_NAME, main

    good = tmp_path / WORKBOOK_NAME
    good.write_bytes(b"good")
    folder = tmp_path / "empty"
    folder.mkdir()
    assert main(["--input", str(folder), "--output", str(tmp_path)]) == 1
    assert good.read_bytes() == b"good"


def test_source_and_dictionary_completeness():
    from agent.catalog import Catalog

    c = Catalog()
    assert all(e.file and e.page for e in c.evidence.values())
    assert all(e.unit == c.dictionary[e.attribute_id]["Canonical unit"] for e in c.evidence.values())
    assert all(
        all(d[k] for k in ("Meaning", "Normalization rule", "Why it matters for selection"))
        for d in c.dictionary.values()
    )
    thor = c.products["nvidia-jetson-agx-thor-t5000"]
    assert thor.val("pcie_max_gen") == 5 and thor.val("max_ethernet_speed_gbps") == 25
    maker = thor.fact("manufacturer")
    assert maker.value == "NVIDIA" and maker.method == "document_metadata" and "NVIDIA" in maker.excerpt
    assert c.products["vecow-eac-2100"].fact("manufacturer").method == "table_cell"
    assert {c.evidence[k].page for k in c.products["vecow-eac-2100"].fact("product_category").support} == {
        1,
        2,
    }


def test_detect_corrupted_views(tmp_path):
    from agent.catalog import DEFAULT_WORKBOOK
    from trace_ingest.verify import verify_workbook

    wb = load_workbook(DEFAULT_WORKBOOK)
    n = wb["Evidence"].max_row - 1
    catalog = wb["Catalog"]
    idx = next(c.column for c in catalog[1] if c.value == "Memory (GB)")
    catalog.cell(21, idx).value = 999
    wb["Configurations"]["E15"] = 999
    path = tmp_path / "tampered.xlsx"
    wb.save(path)
    errors = verify_workbook(path, 20, n)
    assert any("Catalog mismatch" in i for i in errors)
    assert any("Configuration mismatch" in i for i in errors)


def test_snapshot_is_reproducible(run_result):
    from agent.catalog import Catalog

    assert Catalog().snapshot == Catalog(run_result["workbook"]).snapshot


def test_workbook_navigation_and_source_notes(run_result):
    wb = load_workbook(run_result["workbook"])
    targets = [c.hyperlink.location for c in wb["README"]["A"] if c.hyperlink]
    for title in REQUIRED_SHEETS[1:]:
        assert f"'{title}'!A1" in targets
    for target in targets:
        sheet, cell = target.split("!")
        assert wb[sheet.strip("'")][cell].value is not None or cell.endswith("2")
    by_id = {f.evidence_id: f for f in run_result["facts"]}
    for name in ("Catalog", "Configurations"):
        notes = [c.comment.text for row in wb[name] for c in row if c.comment]
        assert notes
        for text in notes:
            ref = next(word for word in text.split() if word.startswith("EV-"))
            fact = by_id[ref]
            assert f"{fact.filename}  ·  p. {fact.page}" in text
    assert len([c for row in wb["Catalog"] for c in row if c.comment]) == 561
    wb.close()


def test_catalog_layout_puts_key_specs_first_and_loses_no_column(run_result):
    from openpyxl.utils import get_column_letter
    from trace_ingest.export_xlsx import KEY_COLUMNS, catalog_columns, catalog_layout

    layout = catalog_layout()
    placed = [(attr, mode) for _, attr, mode, *_ in layout]
    assert placed[: len(KEY_COLUMNS)] == KEY_COLUMNS
    assert len(placed) == len(set(placed)) == len(catalog_columns()) + 4
    assert {(a, m) for _, a, m in catalog_columns()} <= set(placed)
    wb = load_workbook(run_result["workbook"])
    ws = wb["Catalog"]
    assert [c.value for c in ws[1]] == [c[0] for c in layout]
    # Links from README must land on a column that is not folded away.
    for cell in wb["README"]["A"]:
        if cell.hyperlink and cell.hyperlink.location.startswith("'Catalog'!"):
            column = ws[cell.hyperlink.location.split("!")[1]].column
            assert not layout[column - 1][4]
            assert not ws.column_dimensions[get_column_letter(column)].hidden
    wb.close()
