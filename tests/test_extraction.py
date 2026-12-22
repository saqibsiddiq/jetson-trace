from trace_ingest import summary_rules as S
from trace_ingest.reader import split_mode


def test_every_pdf_discovered_and_processed(run_result):
    docs = run_result["docs"]
    assert len(docs) == 20
    assert all(d.layout == "spec_table_v1" for d in docs)
    assert len(run_result["products"]) == 20


def test_product_ids_unique_and_stable(run_result):
    ids = [p.product_id for p in run_result["products"]]
    assert len(set(ids)) == len(ids)
    assert "nvidia-jetson-agx-orin-32gb" in ids and "seeed-studio-recomputer-industrial-j2012" in ids


def test_mode_suffix_split():
    assert split_mode("Max AI Performance, Super mode (TOPS)") == ("Max AI Performance (TOPS)", "Super")
    assert split_mode("Power Envelope, Super mode") == ("Power Envelope", "Super")
    assert split_mode("Memory Bandwidth (GB/s)") == ("Memory Bandwidth (GB/s)", None)


def test_no_unmapped_labels_or_parse_errors(run_result):
    kinds = [i.kind for i in run_result["issues"]]
    assert "unmapped_label" not in kinds and "parse_error" not in kinds


def _fact(run_result, file, attr, mode):
    p = next(p for p in run_result["products"] if p.doc.filename == file)
    for f in p.facts:
        if (
            f.attribute_id == attr
            and f.value is not None
            and (f.mode == mode or (mode == "Default" and f.mode in ("Default", "Base")))
        ):
            return f
    return None


def test_independent_reference_values(run_result, reference):
    """Regression check against values transcribed from rendered page images."""
    failures = []
    for r in reference:
        f = _fact(run_result, r["file"], r["attribute"], r["mode"])
        if f is None:
            failures.append(f"MISSING {r}")
            continue
        if f.value != r["value"]:
            failures.append(
                f"VALUE {r['file']} {r['attribute']} {r['mode']}: got {f.value!r} want {r['value']!r}"
            )
        if f.page != r["page"]:
            failures.append(f"PAGE {r['file']} {r['attribute']}: got p{f.page} want p{r['page']}")
    assert not failures, "\n".join(failures)


def test_summary_rules():
    assert S.optional_markers("2x RJ45 (PoE opt), RS232")[0] == ("poe", "2x RJ45 (PoE opt)")
    assert S.configuration_dependencies("no dGPU support (use IGX T7000).") == []
    assert S.configuration_dependencies("board kit with dGPU support, up to 125 W without dGPU")
    assert S.built_on_module("kit built on the IGX T5000 module; 2070") == "IGX T5000"
    m = S.perf_mentions("up to 275 INT8 TOPS (sparse), 472 GFLOPS FP16")
    assert (m[0].value, m[0].precision, m[0].sparsity) == (275, "INT8", "sparse")
    assert (m[1].value, m[1].unit, m[1].precision) == (472, "GFLOPS", "FP16")
