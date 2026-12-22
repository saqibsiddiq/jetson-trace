"""Deterministic decision-engine tests against the generated workbook (no LLM)."""

import pytest

from agent.catalog import Catalog
from agent.llm import verify_answer
from agent.tools import Tools


@pytest.fixture(scope="module")
def tools():
    return Tools(Catalog())


def rec(result, pid):
    return next(r for r in result["records"] if r["product_id"] == pid)


RAIL = [
    {"kind": "category", "value": ["Integrated System"]},
    {"kind": "min", "attribute": "gmsl_camera_inputs", "value": 4},
    {"kind": "dc_input", "value": 24},
    {"kind": "fanless"},
    {"kind": "ambient_range", "min_c": -20, "max_c": 60},
    {"kind": "contains", "attribute": "certifications", "value": "EN 50155"},
    {"kind": "not_eol"},
    {"kind": "sealed"},
    {"kind": "cable_reach"},
]


def test_rail_scenario(tools):
    r = tools.evaluate_requirements(RAIL)
    assert r["summary"] == dict(evaluated=20, verified=0, confirm=3, excluded=17)
    best = r["records"][0]
    assert best["name"] == "EAC-2100" and best["overall"].startswith("Potential")
    assert {x["kind"] for x in best["results"] if x["result"] == "UNKNOWN"} == {
        "ambient_range",
        "sealed",
        "cable_reach",
    }
    assert rec(r, "neousys-nru-120s")["overall"] == "Excluded"  # EOL
    assert rec(r, "aetina-aib-mn33-s1")["overall"].startswith("Potential")  # GMSL / cooling not stated
    assert any(
        "power consumption is not stated" in i for i in rec(r, "vecow-eac-2100")["confirm_before_ordering"]
    )


def test_tightening_temperature_removes_the_match(tools):
    reqs = [dict(x) for x in RAIL]
    reqs[4] = {"kind": "ambient_range", "min_c": -20, "max_c": 70}
    r = tools.evaluate_requirements(reqs)
    assert r["summary"]["verified"] == 0
    assert rec(r, "vecow-eac-2100")["overall"] == "Excluded"


def test_unknown_never_passes(tools):
    r = tools.evaluate_requirements([{"kind": "min", "attribute": "memory_gb", "value": 1}])
    assert rec(r, "ai-blox-blox-mx1010-1")["results"][0]["result"] == "UNKNOWN"


def test_optional_poe_is_unknown(tools):
    r = tools.evaluate_requirements([{"kind": "present", "attribute": "poe"}])
    assert rec(r, "seeed-studio-recomputer-industrial-j2012")["results"][0]["result"] == "UNKNOWN"
    assert rec(r, "vecow-eac-2100")["results"][0]["result"] == "PASS"


def test_system_power_never_uses_module_envelope(tools):
    r = tools.evaluate_requirements([{"kind": "power_max_w", "value": 25}])
    assert (
        rec(r, "seeed-studio-recomputer-industrial-j2012")["results"][0]["result"] == "UNKNOWN"
    )  # no system power stated
    assert rec(r, "aetina-aib-mn33-s1")["results"][0]["result"] == "FAIL"  # 78 W system
    assert rec(r, "nvidia-jetson-agx-orin-32gb")["results"][0]["result"] == "UNKNOWN"  # 15-40 W: only capped


def test_modes_are_coupled(tools):
    # 60 TOPS only in Super mode (67) whose envelope is 7-25 W: must evaluate both in Super mode
    r = tools.evaluate_requirements(
        [{"kind": "ai_tops_min", "value": 60}, {"kind": "power_max_w", "value": 20}]
    )
    nano = rec(r, "nvidia-jetson-orin-nano-8gb")
    assert nano["overall"] != "Verified match"  # 67 TOPS needs Super (max 25 W); base 15 W only gives 40 TOPS


def test_fp4_not_compared_with_tops(tools):
    r = tools.evaluate_requirements([{"kind": "ai_tops_min", "value": 100}])
    assert rec(r, "nvidia-igx-t5000")["results"][0]["result"] == "UNKNOWN"


def test_module_ambient_is_unknown_not_ttp(tools):
    r = tools.evaluate_requirements([{"kind": "ambient_range", "min_c": -20, "max_c": 80}])
    x = rec(r, "nvidia-jetson-agx-orin-industrial")["results"][0]
    assert x["result"] == "UNKNOWN" and "not an ambient rating" in x["note"]


def test_impossible_constraints_give_no_match_and_nearest(tools):
    r = tools.evaluate_requirements(
        [{"kind": "ai_tops_min", "value": 5000}, {"kind": "power_max_w", "value": 5}]
    )
    assert r["summary"]["verified"] == 0


def test_unknown_product_name(tools):
    res = tools.search_products("Jetson Orin NX 8GB")
    assert not any(m["exact_name_match"] for m in res["matches"]) and res["note"]


def test_grounding_check_catches_invented_and_miscited_numbers(tools):
    trace = [{"result": tools.get_product_specs("nvidia-jetson-orin-nx-16gb", ["ai_tops"])}]
    ids = [s["evidence_id"] for s in trace[0]["result"]["specs"]]
    ok = verify_answer(f"157 TOPS [{ids[1]}]", trace, "", tools.c.evidence)
    assert ok["passed"]
    bad = verify_answer(f"100 TOPS [{ids[1]}] and 300 TOPS", trace, "", tools.c.evidence)
    assert bad["citation_value_mismatches"] and "300 TOPS" in bad["unsupported_numbers"]


def test_ethernet_upper_bound(tools):
    r = tools.evaluate_requirements([dict(kind="min", attribute="poe_ports", value=2)])
    x = rec(r, "ai-blox-blox-mx1010-1")["results"][0]
    assert x["result"] == "FAIL" and x["evidence"][0]["attribute_id"] == "ethernet_ports"


@pytest.mark.parametrize(
    "request_rule,expected",
    [
        (dict(kind="equals", attribute="poe", value=True), "UNKNOWN"),
        (dict(kind="equals", attribute="poe_standard", value="802.3af"), "UNKNOWN"),
        (dict(kind="equals", attribute="can_bus", value="Yes"), "PASS"),
        (dict(kind="present", attribute="poe"), "UNKNOWN"),
    ],
)
def test_flag_consistency(tools, request_rule, expected):
    r = tools.evaluate_requirements([request_rule])
    assert rec(r, "seeed-studio-recomputer-industrial-j2012")["results"][0]["result"] == expected


def test_known_and_unknown_basis(tools):
    r = tools.evaluate_requirements([dict(kind="ai_tops_min", value=275, basis="INT8 sparse")])
    assert rec(r, "nvidia-jetson-agx-orin-64gb")["overall"] == "Verified match"
    assert rec(r, "vecow-eac-2100")["unknown_count"] == 1
    r = tools.evaluate_requirements([dict(kind="min", attribute="ai_tops", value=1500)])
    assert rec(r, "nvidia-igx-orin-700")["unknown_count"] == 1
    comparison = tools.compare_products(
        ["nvidia-jetson-agx-xavier-32gb", "nvidia-jetson-agx-orin-industrial"]
    )
    assert comparison["comparability_warnings"]


def test_validate_query(tools):
    assert "error" in tools.evaluate_requirements([dict(kind="ambient_range", min_c=65, max_c=-20)])
    assert "error" in tools.evaluate_requirements([dict(kind="min", attribute="ai_performance", value=20)])
    assert "error" in tools.compare_products(["vecow-eac-2100"], ["ai_performance"])
    r = tools.evaluate_requirements([dict(kind="contains", attribute="certifications", value="EN 5015")])
    assert rec(r, "vecow-eac-2100")["unknown_count"] == 1
    r = tools.evaluate_requirements([dict(kind="power_max_w", value=30, strict=True)])
    assert rec(r, "neousys-nru-120s")["overall"] == "Excluded"


def test_names_and_part_number(tools):
    for name in ("Aetina AIB-MN33-S1", "Vecow EAC-2100", "900-23834-0080-000"):
        assert tools.search_products(name)["matches"][0]["exact_name_match"]
    assert tools.search_products("NVIDIA Jetson")["matches"]


def test_citation_claims(tools):
    from agent.answers import check_claims, execute

    t = tools
    pid = "vecow-eac-2100"
    d = execute(t, dict(action="lookup", products=[pid], attributes=["memory_gb"]))
    item = d["rows"][0]["cells"][0][0]
    trace = [{"result": t.get_product_specs(pid, ["memory_gb"])}]
    ev = item["evidence_id"]
    for fake in [
        f"Vecow draws 8 W [{ev}]",
        f"The Aetina has 8 GB [{ev}]",
        f"EOL [{ev}]",
        "99 GMSL inputs",
        "8 GB",
    ]:
        assert not verify_answer(fake, trace, "", t.c.evidence)["passed"]
    err = [dict(result=t.get_source_evidence(["EV-9999"]))]
    assert not verify_answer("8 GB [EV-9999]", err, "", t.c.evidence)["passed"]
    for key in ("mode", "product_id", "attribute_id", "unit", "value", "evidence_id"):
        with pytest.raises(ValueError):
            check_claims(t.c, [{**item, key: "incorrect"}])


def test_replay():
    from agent.evaluations.recheck import check

    check()
