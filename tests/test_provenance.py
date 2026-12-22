def test_every_populated_value_has_file_and_page(run_result):
    pages = {d.filename: d.page_count for d in run_result["docs"]}
    for f in run_result["facts"]:
        if f.value is None:
            continue
        assert f.filename and f.page is not None, f
        assert 1 <= f.page <= pages[f.filename], f


def test_evidence_belongs_to_the_products_own_document(run_result):
    for p in run_result["products"]:
        assert all(f.filename == p.doc.filename for f in p.facts)


def test_table_excerpt_contains_original_value(run_result):
    for f in run_result["facts"]:
        if f.method == "table_cell":
            assert f.raw_value in f.excerpt and f.raw_label in f.excerpt


def test_evidence_ids_unique(run_result):
    ids = [f.evidence_id for f in run_result["facts"]]
    assert len(ids) == len(set(ids))


def test_original_values_appear_on_cited_pages(run_result):
    """Check page text via Poppler, independently of the pdfplumber reader."""
    import shutil
    import subprocess

    import pytest

    executable = shutil.which("pdftotext")
    if not executable:
        pytest.skip("Optional Poppler pdftotext not installed")

    def compact(s):
        return "".join(s.split())

    pages = {}
    for doc in run_result["docs"]:
        output = subprocess.check_output([executable, "-layout", doc.path, "-"]).decode()
        pages[doc.filename] = [compact(s) for s in output.split("\f")]
    for fact in run_result["facts"]:
        assert compact(fact.raw_value) in pages[fact.filename][fact.page - 1], fact
