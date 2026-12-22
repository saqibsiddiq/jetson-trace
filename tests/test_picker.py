"""Regressions for the catalog guide, independent of any model credentials."""

import pytest

from agent.assistant import verify
from agent.catalog import Catalog
from agent.picker import APPS, STAGES, pick, route_picker


@pytest.fixture(scope="module")
def catalog():
    return Catalog()


def walk(catalog, *labels):
    result = route_picker(catalog, labels[0], {})
    for label in labels[1:]:
        context = result["picker"]
        choices = {c["label"]: c["state"] for c in result["choices"]}
        result = route_picker(catalog, label, {"picker_context": context})
        assert result is not None, label
        if label in choices:
            assert result == pick(catalog, choices[label])
    return result


def test_explore_and_decide_are_neutral(catalog):
    root = walk(catalog, "Help me choose")
    assert [c["label"] for c in root["choices"]] == list(APPS)
    for stage in STAGES:
        r = walk(catalog, "Help me choose", "Just exploring", stage, "Help me decide")
        assert "focus" not in r["picker"]
        assert not r["sources"]
        assert "Browse options" in [c["label"] for c in r["choices"]]


def test_environment_survives_navigation(catalog):
    path = [
        "I need a sealed waterproof outdoor robot",
        "Production system",
        "Help me decide",
    ]
    r = walk(catalog, *path)
    assert "No product" in r["answer"]
    r = walk(
        catalog,
        *path,
        "I use powered Ethernet cameras",
        "Change project stage",
        "Prototype",
        "Low power",
    )
    assert "No confirmed match" in r["answer"]
    for term in ["sealed", "waterproof", "outdoor"]:
        assert term in r["answer"].lower()
    assert "Consider" not in r["answer"]
    assert route_picker(catalog, "I need a radiation hardened robot", {}) is None


def test_tie_and_platform(catalog):
    path = ["Help me choose", "Robotics", "Custom board", "More memory"]
    r = walk(catalog, *path)
    assert [s["name"] for s in r["sources"]] == ["IGX T5000", "Jetson AGX Thor T5000"]
    assert "Tied" in r["answer"]
    assert walk(catalog, *path, "What about Jetson instead of IGX?") == walk(
        catalog, *path, "Jetson"
    )
    assert "Consider Jetson AGX Thor T5000" in walk(catalog, *path, "Jetson")["answer"]


def test_camera_eligibility(catalog):
    path = ["Help me choose", "Computer vision", "Production system"]
    r = walk(catalog, *path, "GMSL cameras")
    assert "EAC-2100" in r["answer"] and "AIB" not in r["answer"]
    assert "Compare options" not in [c["label"] for c in r["choices"]]
    r = walk(catalog, *path, "PoE cameras")
    assert "Tied" in r["answer"] and "enclosure" in r["answer"]
    assert len(r["sources"]) == 2
    r = walk(
        catalog,
        *path,
        "PoE cameras",
        "I need four powered cameras. Is your pick still suitable?",
    )
    assert (
        "No confirmed match" in r["answer"]
        and r["answer"].count("Powered Ethernet ports 2") == 2
    )


def test_kit_supply_and_model_estimates(catalog):
    r = walk(
        catalog,
        "Help me choose",
        "Robotics",
        "Prototype",
        "Low power",
        "Can I power the whole kit with a 15 W supply?",
    )
    assert "No confirmed match" in r["answer"] and "Whole kit" in r["answer"]
    r = walk(
        catalog,
        "Help me choose",
        "Running an AI model",
        "Prototype",
        "Help me decide",
        "13B parameters",
    )
    assert "6.5 GB" in r["answer"] and "INT4" in r["answer"]


def test_neutral_browse_reaches_eligible_inventory(catalog):
    seen = set()
    for stage in STAGES:
        r = walk(catalog, "Help me choose", "Just exploring", stage, "Browse options")
        while True:
            assert r["check"]["passed"]
            for source in r["sources"]:
                assert source["name"] not in seen
                seen.add(source["name"])
            more = next((x for x in r["choices"] if x["label"] == "More options"), None)
            if not more:
                break
            r = pick(catalog, more["state"])
    assert seen == {
        p.name
        for p in catalog.products.values()
        if p.category in STAGES.values()
        and p.val("lifecycle_status") != "EOL"
        and (p.category != "Integrated System" or p.val("lifecycle_status") == "Active")
    }


def test_counts_and_conflicting_switch_advice(catalog):
    ref = next(
        k
        for k, e in catalog.evidence.items()
        if e.attribute_id == "poe_ports" and e.value == 2
    )

    def check(text):
        return verify(text, [{"result": {"evidence_id": ref}}], "", catalog.evidence)

    assert check(f"2 PoE ports [{ref}]")["numbers_checked"] == 1
    assert check(f"2 PoE ports [{ref}]")["passed"]
    assert not check(f"4 PoE ports [{ref}]")["passed"]
    assert not check(f"2 CAN ports [{ref}]")["passed"]
    assert not check("An external switch is required. No external switch is needed.")[
        "passed"
    ]


def test_evidence_mismatch_fails_closed(catalog, monkeypatch):
    product = next(p for p in catalog.products.values() if p.name == "EAC-2100")
    monkeypatch.delitem(
        catalog.evidence, product.fact("gmsl_camera_inputs").evidence_id
    )
    with pytest.raises(ValueError, match="Evidence mismatch"):
        pick(catalog, {"stage": "Production system", "focus": "GMSL cameras"})


def test_model_goals_before_hardware(catalog):
    path = [
        "Help me choose",
        "Running an AI model",
        "Prototype",
        "Help me decide",
        "13B parameters",
    ]
    r = walk(catalog, *path)
    assert not r["sources"] and "precision" not in r["picker"]
    for value in ["6.5 GB", "13 GB", "26 GB", "What are you trying to achieve?"]:
        assert value in r["answer"]
    assert "≥ 7" not in r["answer"]
    path.append("Experiment with the model")
    assert not walk(catalog, *path)["sources"]
    r = walk(catalog, *path, "INT4")
    assert len(r["sources"]) == 2
    for text in [
        "1.5 GB left",
        "121.5 GB left",
        "tight fit",
        "Jetson Orin Nano Super Developer Kit",
        "IGX Thor Developer Kit Mini",
    ]:
        assert text in r["answer"]
    assert "At least 16 GB" not in [x["label"] for x in r["choices"]]
    assert walk(catalog, *path, "INT4", "How to validate", "Back to comparison") == r
    assert (
        "Too small"
        in walk(catalog, *path, "INT4", "Change precision", "FP16")["answer"]
    )
    assert "4.5 GB left" in walk(catalog, *path, "INT4", "Try 7B instead")["answer"]


def test_all_model_paths(catalog):
    from agent.workloads import GOALS, PRECISIONS

    for stage in STAGES:
        for size in (7, 13, 27, 32, 70):
            for goal in GOALS:
                for precision in (*PRECISIONS, "Compare"):
                    r = pick(
                        catalog,
                        {
                            "app": "Running an AI model",
                            "stage": stage,
                            "model": size,
                            "goal": goal,
                            "precision": precision,
                        },
                    )
                    assert r["check"]["passed"] and len(r["sources"]) == 2
                    assert not any(x["state"] == r["picker"] for x in r["choices"])
                    if stage == "Production system" and size >= 27:
                        assert "No room for inference" in r["answer"]
                        assert "How to validate" not in {
                            x["label"] for x in r["choices"]
                        }
                    if stage == "Prototype" and size == 13 and precision == "Compare":
                        assert r["answer"].count("Too small") == 2
                        assert "102 GB left" in r["answer"]


def test_workload_constraints_and_examples(catalog):
    from agent.catalog_chat import catalog_chat
    from agent.tools import Tools

    r = catalog_chat(
        Tools(catalog), "I want to run Qwen 27B — what do you have for this?", []
    )
    assert r["picker"]["model"] == 27
    assert "13.5 GB" in r["answer"]
    r = walk(
        catalog,
        "Help me choose",
        "Running an AI model",
        "Prototype",
        "70B",
        "Run it interactively",
        "FP16",
    )
    assert "No room for inference" in r["answer"]
    for app, choice, expected in [
        ("Industrial automation", "CAN bus with 24 V DC", "24 V"),
        ("Computer vision", "Four PoE cameras", "No confirmed match"),
        ("Robotics", "Outdoor operation", "No confirmed match"),
    ]:
        r = walk(
            catalog,
            "Help me choose",
            app,
            "Production system",
            "Help me decide",
            choice,
        )
        assert expected in r["answer"]
