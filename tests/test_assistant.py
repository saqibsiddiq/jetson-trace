"""New assistant path: model-size tool and the deterministic answer check (no LLM call)."""

import pytest

from agent.assistant import cite_range_ends, progress_note, verify
from agent.catalog import Catalog
from agent.llm import compact_for_model
from agent.tools import Tools


@pytest.fixture(scope="module")
def tools(run_result):
    return Tools(Catalog(run_result["workbook"]))


def test_model_memory_estimate(tools):
    r = tools.estimate_model_memory(27)
    assert r["weights_gb_by_precision"] == {"FP16/BF16": 54.0, "FP8/INT8": 27.0, "INT4 (4-bit)": 13.5}
    by = {p["product_id"]: p for p in r["products"]}
    assert by["nvidia-jetson-agx-thor-t5000"]["fit"]["FP16/BF16"] == "fits with at least 25% headroom"
    assert by["nvidia-jetson-agx-orin-32gb"]["fit"]["FP16/BF16"] == "does not fit"
    assert by["nvidia-jetson-orin-nano-8gb"]["fit"]["INT4 (4-bit)"] == "does not fit"
    assert by["ai-blox-blox-mx1010-1"]["fit"]["INT4 (4-bit)"].startswith("unknown")  # memory not stated
    assert "ESTIMATE" in r["method"]
    assert tools.estimate_model_memory("abc").get("error")


def test_verify_accepts_real_citation_and_rejects_wrong_value(tools):
    spec = tools.get_product_specs("nvidia-jetson-agx-thor-t5000", ["memory_gb"])
    eid = spec["specs"][0]["evidence_id"]
    trace = [{"tool": "get_product_specs", "result": spec}]
    assert verify(f"It has 128 GB [{eid}].", trace, "", tools.c.evidence)["passed"]
    bad = verify(f"It has 64 GB [{eid}] and 999 W.", trace, "", tools.c.evidence)
    assert not bad["passed"] and bad["citation_value_mismatches"] and "999 W" in bad["unsupported_numbers"]
    assert verify("See [EV-NOTREAL1].", trace, "", tools.c.evidence)["unknown_citations"]


def test_long_conversation_keeps_every_customer_message():
    from agent.assistant import compact_history

    h = []
    for i in range(25):
        h += [{"role": "user", "content": f"requirement {i}"}, {"role": "assistant", "content": "x" * 5000}]
    c = compact_history(h)
    users = [m["content"] for m in c if m["role"] == "user"]
    assert users[0] == "requirement 0" and len(users) == 25  # turn-1 details survive
    assert sum(len(m["content"]) for m in c) <= 14000  # prompt stays bounded
    assert c[-1]["role"] == "assistant" and len(c[-1]["content"]) < 1600  # recent answer kept, shortened


def test_invented_attribute_error_explains_fix(tools):
    err = tools.evaluate_requirements([{"kind": "present", "attribute": "sealed_enclosure"}])["error"]
    assert "'kind':'sealed'" in err and "memory_gb" in err


def test_product_name_numbers_are_not_checked_as_figures(tools):
    spec = tools.get_product_specs("nvidia-igx-orin-700", ["memory_gb"])
    eid = spec["specs"][0]["evidence_id"]
    trace = [{"tool": "get_product_specs", "result": spec}]
    assert verify(f"The IGX Orin 700 [{eid}] has 64 GB [{eid}].", trace, "", tools.c.evidence)["passed"]
    ports = tools.get_product_specs("vecow-eac-2100", ["poe_ports"])
    pid = ports["specs"][0]["evidence_id"]
    assert not verify(f"It has 3 [{pid}] PoE ports.", [{"tool": "x", "result": ports}], "", tools.c.evidence)[
        "passed"
    ]


def test_followups_are_split_from_the_answer():
    from agent.assistant import split_followups

    body, qs = split_followups(
        "**Answer.** 128 GB [EV-1].\n<<FOLLOWUPS>>\n- Does it have CAN bus?\n- What if ambient is 70 °C?\n- x"
    )
    assert body == "**Answer.** 128 GB [EV-1]." and qs == [
        "Does it have CAN bus?",
        "What if ambient is 70 °C?",
    ]
    assert split_followups("No suggestions here.") == ("No suggestions here.", [])


def test_followups_only_kept_when_catalog_has_the_data(tools):
    from agent.assistant import filter_followups

    c = tools.c
    ans = "The Jetson AGX Thor T5000 has 128 GB and the Jetson T4000 has 64 GB."
    assert filter_followups(c, ["Do both have the same camera and Ethernet interfaces?"], ans) == []
    assert filter_followups(c, ["Does the T4000 have CAN bus?"], ans) == []
    assert filter_followups(c, ["How much does the T5000 cost?"], ans) == []
    keep = [
        "What are the power envelopes of the 128 GB options?",
        "Does the Vecow EAC-2100 have CAN bus?",
        "How much memory would a 70B model need on each?",
    ]
    assert filter_followups(c, keep, ans) == keep


def test_followup_repeating_a_cited_answer_is_dropped(tools):
    from agent.assistant import filter_followups

    c = tools.c
    life = tools.get_product_specs("vecow-eac-2100", ["lifecycle_status"])["specs"][0]["evidence_id"]
    ans = f"Propose the Vecow EAC-2100. Lifecycle: Active [{life}]."
    assert filter_followups(c, ["What is the EAC-2100's lifecycle status?"], ans) == []
    assert filter_followups(c, ["Does the EAC-2100 have CAN bus?"], ans) == [
        "Does the EAC-2100 have CAN bus?"
    ]


def test_verify_product_names_and_earlier_answers():
    tools = Tools(Catalog())
    eid = next(i for i, e in tools.c.evidence.items() if e.value == 128)
    # "AGX Orin 64GB" is a product name, not an unchecked figure
    assert verify("The AGX Orin 64GB has CAN bus: true or false?", [], "", tools.c.evidence)["passed"]
    # a value and source already shown (and checked) earlier in the conversation may be referred to again
    earlier = f"It has 128 GB [{eid}]."
    assert verify(f"Those 128 GB options [{eid}] are the best fit.", [], "thanks", tools.c.evidence, earlier)[
        "passed"
    ]
    assert not verify("Those 128 GB options are the best fit.", [], "thanks", tools.c.evidence)["passed"]
    # an unknown figure is still caught
    assert not verify("It draws 999 W.", [], "", tools.c.evidence, earlier)["passed"]


def test_unit_and_failed_citation_checks():
    t = Tools(Catalog())
    row = t.get_product_specs("vecow-eac-2100", ["memory_gb"])
    eid = row["specs"][0]["evidence_id"]
    bad = verify(f"It draws 8 W [{eid}].", [{"result": row}], "8 W?", t.c.evidence)
    assert bad["citation_value_mismatches"]
    assert not verify(f"8 GB [{eid}]", [{"result": {"error": eid}}], "", t.c.evidence)["passed"]
    assert not verify("8 W", [{"result": row}], "", t.c.evidence)["passed"]


def test_remaining_memory_is_computed():
    t = Tools(Catalog())
    result = t.estimate_model_memory(13, ["nvidia-jetson-orin-nano-8gb"])
    assert result["products"][0]["remaining_after_weights_gb"]["INT4 (4-bit)"] == 1.5
    trace = [{"tool": "estimate_model_memory", "result": result}]
    assert verify("Estimated space after weights is 1.5 GB.", trace, "", t.c.evidence)["passed"]
    assert not verify("Estimated space after weights is 1.5 W.", trace, "", t.c.evidence)["passed"]


def test_guided_choices_have_evidence():
    from agent.picker import pick, FOCUS, STAGES
    import re

    c = Catalog()
    for stage, category in STAGES.items():
        for focus in FOCUS[category]:
            for compare in [True, False]:
                r = pick(c, dict(stage=stage, focus=focus, compare=compare))
                refs = re.findall(r"EV-[A-Z0-9]+", r["answer"])
                assert refs and all(i in c.evidence for i in refs)
                assert r["choices"]


def test_verify_reads_every_citation_after_a_range(tools):
    ev = tools.c.evidence
    ref = {a: next(i for i, e in ev.items() if e.product_id == "vecow-eac-2100" and e.attribute_id == a)
           for a in ("operating_temp_min_c", "operating_temp_max_c")}
    lo, hi = ref["operating_temp_min_c"], ref["operating_temp_max_c"]
    trace = [{"tool": "x", "result": {"ids": [lo, hi]}}]
    check = lambda text: verify(text, trace, "70 °C?", ev)
    for cites in (f"[{lo}][{hi}]", f"[{lo}] [{hi}]", f"[{lo}, {hi}]"):
        assert check(f"Rated -20 to 65 °C {cites}.")["passed"], cites
        assert check(f"Rated -20 to 70 °C {cites}.")["citation_value_mismatches"], cites
        assert check(f"Rated -25 to 65 °C {cites}.")["citation_value_mismatches"], cites
    assert check(f"Rated -20 to 65 °C [{lo}].")["citation_value_mismatches"]
    assert check(f"Rated -20 to 65 °C [{lo}][EV-NOTREAL1].")["unknown_citations"]


def test_range_with_one_source_gets_the_other_end(tools):
    ev = tools.c.evidence
    find = lambda pid, a: next(i for i, e in ev.items() if e.product_id == pid and e.attribute_id == a)
    lo, hi = (find("vecow-eac-2100", f"operating_temp_{x}_c") for x in ("min", "max"))
    trace = [{"tool": "x", "result": {"ids": [lo, hi]}}]
    fixed = cite_range_ends(f"Rated -20 to 65 °C [{lo}], fanless.", trace, ev)
    assert fixed == f"Rated -20 to 65 °C [{lo}][{hi}], fanless."
    assert verify(fixed, trace, "", ev)["passed"]
    assert cite_range_ends(f"Rated −20 to 65 °C [{hi}].", trace, ev).endswith(f"[{hi}][{lo}].")
    # Wrong values, an end no tool returned, and complete ranges are left alone.
    for text, tr in ((f"Rated -20 to 70 °C [{lo}].", trace), (f"Rated -25 to 65 °C [{lo}].", trace),
                     (f"Rated -20 to 65 °C [{lo}].", [{"tool": "x", "result": {"ids": [lo]}}]),
                     (f"Rated -20 to 65 °C [{lo}][{hi}].", trace), (f"Up to 65 °C [{hi}].", trace)):
        assert cite_range_ends(text, tr, ev) == text
    assert not verify(f"Rated -20 to 70 °C [{lo}].", trace, "70 °C?", ev)["passed"]


def test_recommendation_carries_sourced_memory_and_ai_performance(tools):
    raw = tools.evaluate_requirements([{"kind": "min", "attribute": "gmsl_camera_inputs", "value": 4}])
    assert not any("key_specs" in r for r in raw["records"])  # saved recordings compare the plain result
    out = tools.for_chat("evaluate_requirements", raw)
    rec = next(r for r in out["records"] if r["product_id"] == "vecow-eac-2100")
    specs = {s["attribute"]: s for s in rec["key_specs"]}
    assert (specs["memory_gb"]["value"], specs["ai_tops"]["value"]) == ("8 GB", "21 TOPS")
    for s in rec["key_specs"]:
        e = tools.c.evidence[s["evidence_id"]]
        assert (e.product_id, e.attribute_id) == ("vecow-eac-2100", s["attribute"])
    slim = compact_for_model("evaluate_requirements", out)
    assert next(r for r in slim["records"] if r["product_id"] == "vecow-eac-2100")["key_specs"] == rec["key_specs"]


def test_progress_note_uses_the_tool_counts():
    event = lambda text: {"message": {"content": [{"type": "tool_result", "content": [{"type": "text", "text": text}]}]}}
    assert progress_note(event('{"summary": {"evaluated": 20, "excluded": 4}}')).startswith("Checked 20 products, ruled out 4.")
    for other in ('{"specs": []}', "not json"):
        assert progress_note(event(other)) == "Writing your answer…"
    assert progress_note({}) == "Writing your answer…"
