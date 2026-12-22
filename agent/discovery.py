"""Guided discovery, definitions and recovery for underspecified catalog questions."""

import json
import re

GOALS = {
    "overview": "Pick a module for a custom board, a kit to prototype, or an integrated system to evaluate for deployment.",
    "robotics": "For a robot, start with the power budget and how you’ll connect sensors. A developer kit is a good place to prototype. A module lets you design your own carrier.",
    "vision": "For computer vision, start with how the cameras connect. Check the number of inputs and available memory, then benchmark your model at the target frame rate.",
    "rail": "For rail installations, start with camera connections, the vehicle supply and certification. Check cooling and temperature in the actual cabinet.",
    "power": "Check the power ceiling for your design. A module’s power envelope excludes the carrier and peripherals. An integrated system needs a whole-system figure.",
    "prototype": "A developer kit is a practical starting point for testing software. Check the memory you need before choosing a production module.",
    "industrial": "For an industrial build, check the input voltage, ambient range and cooling conditions before choosing a system.",
    "performance": "Start with the memory your workload needs. Compare compute figures only when their units, precision and sparsity match.",
    "compare": "Choose the products you want to compare. You can check memory, power limits and interfaces side by side.",
}

DEFINITIONS = {
    "ai_tops": "TOPS means trillions of operations per second. It describes peak compute capacity. Precision, sparsity and power mode affect comparisons. To predict frames per second, benchmark the actual model.",
    "poe": "Power over Ethernet (PoE) carries power and data on the same Ethernet cable. Check how many powered ports are supplied, their standard and the total power budget.",
    "gmsl_camera_inputs": "GMSL is a serial link for connecting cameras over a cable. Match the camera, link generation and cable length as well as the input count.",
    "can_bus": "CAN is a bus that lets controllers and sensors exchange messages, often in vehicles or industrial equipment. Check the interface and channel count.",
    "module_ttp_max_c": "The thermal transfer plate carries heat out of the module. Its maximum temperature applies to that plate. Check the system’s ambient rating separately.",
    "ai_tops_basis": "The compute basis describes the precision and sparsity behind a performance figure. INT8 uses 8-bit integers. Sparse workloads can skip some operations.",
    "product_category": "A module is the compute board you integrate into a design. A developer kit helps you prototype. An integrated system combines compute with other hardware. Confirm the enclosure and installed options before ordering.",
    "platform": "Jetson is NVIDIA’s embedded computing platform for running AI on devices such as robots and camera systems. This catalog includes compute modules, development hardware and partner systems.",
}


def prior_plan(history):
    for h in reversed(history or []):
        if h.get("role") == "assistant":
            try:
                plan = json.loads(h["content"])
                if isinstance(plan, dict):
                    return plan
            except (TypeError, KeyError, ValueError):
                pass
    return {}


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def matching_products(c, family="", category=""):
    """Filter by product identity. A system containing a module isn't that module."""
    return [
        pid
        for pid, p in c.products.items()
        if (not category or p.category == category)
        and (
            not family
            or any(
                _norm(family) in _norm(s)
                for s in (
                    p.name,
                    pid,
                    p.val("manufacturer") or "",
                    p.val("part_number") or "",
                    p.val("platform") or "",
                    p.val("module_family") or "",
                )
            )
        )
    ]


def local_plan(c, question, history=None):
    """Recover useful local actions when a model is unavailable or asks for clarification."""
    q = question.lower().strip()
    previous = prior_plan(history)
    terms = {
        r"\btops\b": "ai_tops",
        r"\bpoe\b": "poe",
        r"\bgmsl\b": "gmsl_camera_inputs",
        r"\bcan bus\b": "can_bus",
        r"\bttp\b": "module_ttp_max_c",
        r"\b(int8|sparsity)\b": "ai_tops_basis",
        r"\b(ram|memory)\b": "memory_gb",
        r"\bcuda\b": "gpu_cuda_cores",
        r"\b(power|wattage)\b": "module_power_max_w",
        r"\btemperature\b": "operating_temp_max_c",
    }
    attr = next((a for pattern, a in terms.items() if re.search(pattern, q)), None)
    if re.search(r"\b(price|pricing|cost|cheapest|in stock|how much does .* cost)\b", q):
        return {"action": "commercial"}
    normalized = _norm(q)
    hits = []
    for pid, p in c.products.items():
        keys = {p.name, p.name.removeprefix("Jetson "), p.val("part_number") or ""}
        if any(s and _norm(s) in normalized for s in keys):
            hits.append(pid)
    if (
        not hits
        and attr
        and previous.get("action") in ("lookup", "compare", "benchmark")
        and re.search(r"\b(its|their|that|them|it|these|what about|how about)\b", q)
    ):
        hits = previous.get("products", [])
    if hits:
        if re.search(r"\b(fps|frames per second)\b", q):
            return dict(action="benchmark", products=hits)
        fields = {
            "module_power_max_w": ["module_power_min_w", "module_power_max_w", "system_max_power_w"],
            "operating_temp_max_c": ["operating_temp_min_c", "operating_temp_max_c", "module_ttp_max_c"],
            "poe": ["poe", "poe_ports", "poe_standard", "poe_budget_w"],
        }.get(attr, [attr] if attr else [])
        return dict(action="lookup" if len(hits) == 1 else "compare", products=hits, attributes=fields)
    if attr and re.search(r"(what (is|are|does)|define|explain|meaning|mean\b)", q) and len(q.split()) < 9:
        return dict(action="explain", attribute=attr)
    if re.fullmatch(r"(?:what is|explain|what's) (?:nvidia )?jetson[?!. ]*", q):
        return dict(action="explain", attribute="platform")
    if re.search(r"\borin\s*nx\s*8\s*gb\b", q):
        return dict(action="unlisted")
    goal = next(
        (
            g
            for pattern, g in [
                ("robot|drone|rover", "robotics"),
                ("rail|train car", "rail"),
                ("camera|vision|detect|video|yolo", "vision"),
                ("low.power|battery|efficient", "power"),
                ("prototype|beginner|learning|starter", "prototype"),
                ("industrial|factory", "industrial"),
                ("fastest|powerful|performance", "performance"),
                ("compar|difference", "compare"),
            ]
            if re.search(pattern, q)
        ),
        "overview",
    )
    category = next(
        (
            v
            for k, v in [
                (r"\b(?:dev(?:eloper)?|development) kits?\b", "Developer Kit"),
                (r"\bboard kits?\b", "Board Kit"),
                (r"\bmodules?\b", "Module"),
                (r"\b(?:systems?|box|boxes)\b", "Integrated System"),
            ]
            if re.search(k, q)
        ),
        "",
    )
    family = next(
        (
            f
            for f in (
                "AGX Orin",
                "Orin NX",
                "Orin Nano",
                "AGX Xavier",
                "Xavier NX",
                "Orin",
                "Xavier",
                "Thor",
                "Nano",
                "Vecow",
                "Aetina",
                "Neousys",
                "Seeed",
                "Jetson",
                "IGX",
            )
            if f.lower() in q
        ),
        "",
    )
    if previous.get("action") == "explore" and not re.search(
        r"\b(all products|whole catalog|start over)\b", q
    ):
        if goal == "overview":
            goal = previous.get("goal", "overview")
        if not family:
            family = previous.get("family", "")
        if not category:
            category = previous.get("category", "")
    rules = []
    if re.search(r"\bfanless\b", q):
        rules.append(dict(kind="fanless"))
    if re.search(r"\bcan bus\b", q):
        rules.append(dict(kind="present", attribute="can_bus"))
    for pattern, key in [
        (r"(\d+)\s*gb\b", "memory_gb"),
        (r"(\d+)\s*poe\b", "poe_ports"),
        (r"(\d+)\s*gmsl\b", "gmsl_camera_inputs"),
    ]:
        if m := re.search(pattern, q):
            rules.append(dict(kind="min", attribute=key, value=int(m[1])))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*w(?:atts?)?\b", q):
        rules.append(
            dict(
                kind="power_max_w",
                value=float(m[1]),
                strict=bool(re.search(r"under|below|less than|<(?!=)", q)),
            )
        )
    if rules:
        if category:
            rules.insert(0, dict(kind="category", value=[category]))
        result = dict(action="evaluate", requirements=rules)
        if family and (ids := matching_products(c, family)):
            result["products"] = ids
        return result
    return dict(action="explore", goal=goal, category=category, family=family)


def resolve(c, plan, question, history=None):
    """Translate an underspecified action into a concrete, replayable catalog view."""
    previous = prior_plan(history)
    if plan.get("action") == "clarify":
        plan = local_plan(c, question, history)
    if plan.get("action") == "explore":
        goal = plan.get("goal", "overview")
        if goal not in GOALS:
            goal = "overview"
        family = plan.get("family") or ""
        category = plan.get("category") or ""
        if category not in {p.category for p in c.products.values()}:
            category = ""
        if not isinstance(family, str) or (family and not _norm(family)):
            family = ""
        return dict(action="explore", goal=goal, category=category, family=family)
    if (
        plan.get("action") == "evaluate"
        and previous.get("action") == "evaluate"
        and re.search(
            r"^(?:and |also |add |with |what if |how about |make (?:it|that) |change |\d+\s*(?:gb|w)\b)",
            question.lower().strip(),
        )
    ):

        def key(r):
            return r["kind"], r.get("attribute")

        incoming = plan["requirements"]
        preserved = [r for r in previous["requirements"] if key(r) not in {key(n) for n in incoming}]
        plan = dict(plan, requirements=preserved + incoming)
        if "products" in previous and "products" not in plan:
            plan["products"] = previous["products"]
    return plan
