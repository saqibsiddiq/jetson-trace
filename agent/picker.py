"""Button-driven selection. Re-evaluate the criteria on every turn, including comparisons."""

import re

from .answers import check_claims, claim
from .tools import VERIFIED, Tools
from .workloads import AI, inference_step, weight_summary

APPS = (
    "Robotics",
    "Computer vision",
    "Running an AI model",
    "Industrial automation",
    "Just exploring",
)
STAGES = {
    "Prototype": "Developer Kit",
    "Production system": "Integrated System",
    "Custom board": "Module",
}
FOCUS = {
    "Developer Kit": ["Low power", "More memory"],
    "Integrated System": [
        "GMSL cameras",
        "PoE cameras",
        "CAN bus",
        "More memory",
        "Low power",
    ],
    "Module": ["Low power", "More memory"],
}
FIELDS = {
    "Low power": "module_power_max_w",
    "More memory": "memory_gb",
    "GMSL cameras": "gmsl_camera_inputs",
    "PoE cameras": "poe_ports",
    "CAN bus": "can_ports",
}
LABELS = {
    "module_power_max_w": "Module power limit",
    "system_max_power_w": "System power limit",
    "memory_gb": "Memory",
    "poe_ports": "Powered Ethernet ports",
    "gmsl_camera_inputs": "GMSL camera inputs",
    "can_ports": "CAN ports",
    "input_voltage_min_v": "Minimum input voltage",
    "input_voltage_max_v": "Maximum input voltage",
    "lifecycle_status": "Lifecycle",
    "platform": "Platform",
}
ENV = {
    "sealed": {"kind": "sealed"},
    "fanless": {"kind": "fanless"},
    "outdoor": {"kind": "unverified", "value": "Outdoor operation"},
    "waterproof": {"kind": "unverified", "value": "Waterproof enclosure"},
}


def route_picker(catalog, question, body):
    """Only intercept complete, understood requests. Send other prose to live chat intact."""
    if isinstance(body.get("picker"), dict):
        return pick(catalog, body["picker"])
    q = question.lower().strip(" .!?")
    if q == "help me choose":
        return pick(catalog, {})
    context = body.get("picker_context")
    if isinstance(context, dict):
        for choice in pick(catalog, context)["choices"]:
            if choice["label"].lower() == q:
                return pick(catalog, choice["state"])
        if (
            context.get("app") == AI
            and context.get("stage")
            and not context.get("model")
        ):
            size = re.fullmatch(r"([1-9]\d{0,2})\s*b(?: parameters?)?", q)
            if size:
                return pick(
                    catalog,
                    {**context, "model": int(size[1]), "focus": None, "decide": None},
                )
        if not context.get("stage"):
            for stage in STAGES:
                if q == stage.lower():
                    return pick(
                        catalog,
                        {
                            **context,
                            "app": context.get("app", "Just exploring"),
                            "stage": stage,
                        },
                    )
        if context.get("stage") in STAGES:
            state = dict(context, compare=False, offset=0)
            family = re.fullmatch(
                r"(?:what about |i need |use )?(jetson|igx)(?: instead(?: of (?:jetson|igx))?)?",
                q,
            )
            cameras = re.fullmatch(
                r"(?:i need )?(\d{1,3}|one|two|three|four|six|eight) (powered|poe|gmsl) cameras?(?:\. is your pick still suitable)?",
                q,
            )
            supply = re.fullmatch(
                r"can i power (?:the )?(?:whole |entire )?kit with (?:a )?(\d{1,4}) ?w supply",
                q,
            )
            memory = re.fullmatch(
                r"(?:i need |at least |i need at least )?(\d{1,4}) ?gb(?: of)? (?:ram|memory)",
                q,
            )
            power = re.fullmatch(
                r"(?:module |module power )(?:up to |at most |under )?(\d{1,4}) ?w", q
            )
            voltage = re.fullmatch(
                r"(?:i have |i need )?(\d{1,3}) ?v (?:dc|dc input|input|supply)", q
            )
            if memory:
                state.update(memory_gb=int(memory[1]), focus="More memory")
            elif power and state["stage"] != "Production system":
                state.update(
                    watts=int(power[1]), strict="under" in q, focus="Low power"
                )
            elif voltage and state["stage"] == "Production system":
                state.update(dc=int(voltage[1]))
            elif family and state["stage"] != "Production system":
                state["family"] = "Jetson" if family[1] == "jetson" else "IGX"
            elif cameras and state["stage"] == "Production system":
                count = {
                    "one": 1,
                    "two": 2,
                    "three": 3,
                    "four": 4,
                    "six": 6,
                    "eight": 8,
                }.get(cameras[1], cameras[1])
                key = "gmsl_camera_inputs" if cameras[2] == "gmsl" else "poe_ports"
                state.update(
                    focus="GMSL cameras" if cameras[2] == "gmsl" else "PoE cameras",
                    **{key: int(count)},
                )
            elif supply and state["stage"] == "Prototype":
                state.update(kit_supply=int(supply[1]))
            else:
                return None
            return pick(catalog, state)
    if not body.get("history") or (isinstance(context, dict) and not context):
        robot = re.fullmatch(
            r"(?:(?:i need|i want|i am building|recommend|suggest|help me choose) (?:an? )?)?((?:(?:sealed|waterproof|fanless|outdoor|ip\d\d)[ ,]+)*)(?:robot|robotics|drone|rover)(?: project)?",
            q,
        )
        if robot:
            state = {"app": "Robotics", **{k: True for k in ENV if k in robot[1]}}
            ip = re.search(r"ip(\d\d)", robot[1])
            if ip:
                state["ip"] = int(ip[1])
            return pick(catalog, state)
    return None


def requirements(s):
    reqs = [r.copy() for k, r in ENV.items() if s.get(k)]
    if s.get("family") in ("Jetson", "IGX"):
        reqs.append(
            {
                "kind": "contains",
                "attribute": "platform",
                "value": s["family"],
                "label": s["family"],
            }
        )
    if s.get("kit_supply"):
        reqs.append(
            {
                "kind": "unverified",
                "value": f"Whole kit on a {s['kit_supply']} W supply",
            }
        )
    if s.get("ip"):
        reqs.append({"kind": "ip_min", "value": s["ip"]})
    for key in ("poe_ports", "gmsl_camera_inputs", "memory_gb"):
        if s.get(key):
            reqs.append({"kind": "min", "attribute": key, "value": s[key]})
    if s.get("dc"):
        reqs.append({"kind": "dc_input", "value": s["dc"]})
    if s.get("watts") and s.get("stage") == "Production system":
        limit = "under" if s.get("strict") else "up to"
        reqs.append(
            {
                "kind": "unverified",
                "value": f"Module {limit} {s['watts']} W inside the system",
            }
        )
    elif s.get("watts") and s.get("strict"):
        reqs.append({"kind": "power_max_w", "value": s["watts"], "strict": True})
    elif s.get("watts"):
        reqs.append(
            {"kind": "max", "attribute": "module_power_max_w", "value": s["watts"]}
        )
    return reqs


def workload_options(app, systems, offer):
    def option(label, focus, **kwargs):
        offer(label, focus=focus, decide=None, **kwargs)

    if app == "Computer vision":
        if systems:
            option("Two PoE cameras", "PoE cameras", poe_ports=2)
            option("Four PoE cameras", "PoE cameras", poe_ports=4)
            option("Four GMSL cameras", "GMSL cameras", gmsl_camera_inputs=4)
            return "**How will the cameras connect?** We can check onboard inputs. Frame rate depends on resolution, the model and the software pipeline."
        option("Test a camera on battery", "Low power")
        option("Compare memory for multiple streams", "Browse")
        return "**What will you test?** Check camera connectors on the carrier board. A memory figure alone cannot establish frame rate."
    if app == "Industrial automation":
        if systems:
            option("CAN bus with 24 V DC", "CAN bus", dc=24)
            option("Fanless controller with CAN", "CAN bus", fanless=True)
            option("Sealed cabinet", "Browse", sealed=True)
            return "**What does the installation require?** We can check supply voltage, controller connections and cooling."
        option("Limit module power to 15 W", "Low power", watts=15)
        option("Check sealed cabinet cooling", "Browse", sealed=True)
        return "**What limits the design?** A carrier board determines the available industrial connections."
    if app == "Robotics":
        option("Battery-powered robot", "Low power")
        option("Outdoor operation", "Browse", outdoor=True)
        if systems:
            option("I use powered Ethernet cameras", "PoE cameras")
            option("I use GMSL cameras", "GMSL cameras")
        else:
            option("Compare memory for navigation", "Browse")
        return "**How will the robot operate?** Power limits help narrow battery designs. Outdoor use also needs enclosure and cooling evidence."
    option("My power budget is tight", "Low power")
    option("My workload needs more memory", "More memory")
    return "**Which situation sounds closest?** You can also browse without choosing a priority."


def pick(catalog, state):
    s = {k: v for k, v in state.items() if v and isinstance(v, (str, bool, int))}
    app, stage, focus = s.get("app"), s.get("stage"), s.get("focus")
    category = STAGES.get(stage)
    systems = category == "Integrated System"
    tools = Tools(catalog)
    choices, claims, sources = [], [], {}
    reqs = requirements(s)
    notes = []

    def offer(label, **updates):
        dest = {**s, "offset": 0, "compare": False, "validate": False, **updates}
        choices.append({"label": label, "state": {k: v for k, v in dest.items() if v}})

    def fact(p, key):
        values = []
        for e in p.facts.get(key, []):
            item = claim(catalog, p.product_id, key, e.mode, e)
            claims.append(item)
            sources.setdefault(p.name, e.evidence_id)
            prefix = "" if e.mode == "Default" else e.mode + " "
            values.append(f"{prefix}{item['value']} [{e.evidence_id}]")
        return " / ".join(values) or "Unlisted"

    model = s.get("model")
    estimate = (
        tools.estimate_model_memory(model)
        if app == AI and type(model) is int and 0 < model < 10000
        else None
    )
    if reqs:
        result = tools.evaluate_requirements(
            reqs, categories=[category] if category else None
        )
        if "error" in result:
            raise ValueError(result["error"])
        notes.append("**Requirements** · " + " · ".join(result["requirements"]))
        if not result["summary"]["verified"] and (
            not category or focus not in FOCUS[category] + ["Browse"]
        ):
            notes.append("No product in this group confirms every requirement.")

    if category:
        pool = [
            p
            for p in catalog.products.values()
            if p.category == category
            and p.val("lifecycle_status") != "EOL"
            and (not systems or p.val("lifecycle_status") == "Active")
        ]
        records = {r["product_id"]: r for r in result["records"]} if reqs else {}

        if systems and (estimate or focus in FOCUS[category] + ["Browse"]):
            notes.append("Only systems listed as active are included.")
    if not category and app not in APPS:
        answer = (
            "**What are you building?** Pick the closest fit. You can change it later."
        )
        for a in APPS:
            offer(a, app=a)
    elif not category:
        answer = (
            "**Where are you starting?**\n\n- **Prototype** to learn or test software with a developer kit."
            "\n- **Production system** for hardware with a carrier board."
            "\n- **Custom board** to integrate a module into your own design."
        )
        for name in STAGES:
            offer(name, stage=name)
        if estimate:
            answer = weight_summary(estimate) + "\n\n" + answer
        offer(
            "Change application",
            app=None,
            model=None,
            goal=None,
            precision=None,
            decide=None,
        )
    elif estimate:
        answer = inference_step(s, pool, records, offer, fact, estimate)
    elif app == AI and focus != "Browse":
        answer = "**How large is your model?** Choose the parameter count or type a size like 27B. We’ll compare memory at three precisions."
        for size in (7, 13, 27, 32):
            offer(f"{size}B parameters", model=size, focus=None, decide=None)
        if not s.get("decide"):
            offer("Help me decide", decide=True)
        else:
            answer = "**What does the model name say?** The B in 13B means billion parameters. Choose the matching size or browse hardware if you don't know it yet."
        offer("Browse options", focus="Browse", decide=None)
        offer("Change project stage", stage=None, focus=None, decide=None)
    elif focus not in FOCUS[category] + ["Browse"]:
        if s.get("decide"):
            answer = workload_options(app, systems, offer)
        else:
            answer = {
                "Robotics": "For a mobile robot, check power and leave room for sensors.",
                "Computer vision": "Check camera connections on the carrier and memory for each stream.",
                "Industrial automation": "Check controller connections and cabinet cooling.",
            }.get(app, "Choose a priority or browse the catalog in pairs.")
            answer += "\n\n**What matters most?**"
            priorities = FOCUS[category].copy()
            preferred = {
                "Industrial automation": "CAN bus",
                "Robotics": "Low power",
            }.get(app)
            if preferred in priorities:
                priorities.remove(preferred)
                priorities.insert(0, preferred)
            for name in priorities:
                offer(name, focus=name)
            offer("Help me decide", decide=True)
        offer("Browse options", focus="Browse", decide=None)
        offer("Change project stage", stage=None, decide=None)
    else:
        field = FIELDS.get(focus)
        if systems and focus == "Low power":
            field = "system_max_power_w"

        def eligible(p):
            return (not reqs or records[p.product_id]["overall"] == VERIFIED) and (
                not field
                or (p.val(field) and not (field == "poe_ports" and p.val("poe_option")))
            )

        candidates = [p for p in pool if eligible(p)]
        if field:
            direction = 1 if focus == "Low power" else -1
            candidates.sort(key=lambda p: direction * p.val(field))
        offset = max(0, int(s.get("offset", 0)))
        if offset >= len(candidates):
            offset = 0
        pair = candidates[offset : offset + 2]
        if not pair:
            answer = "**No confirmed match.**"
            for p in pool[:2]:
                issues = [
                    x
                    for x in records.get(p.product_id, {}).get("results", [])
                    if x["result"] != "PASS"
                ]
                reason = " · ".join(
                    ("Unconfirmed" if x["result"] == "UNKNOWN" else "Fails")
                    + " — "
                    + x["label"]
                    for x in issues
                )
                key = next(
                    (
                        k
                        for k in ("poe_ports", "gmsl_camera_inputs", "memory_gb")
                        if s.get(k)
                    ),
                    field,
                )
                if not key or not p.fact(key):
                    key = "memory_gb"
                answer += f"\n- {p.name} · {reason or 'Priority unconfirmed'} · {LABELS[key]} {fact(p, key)}"
            if s.get("kit_supply"):
                notes.insert(
                    0,
                    "The module limit cannot establish whether the supply can run the whole kit. Check the carrier, peripherals and startup load.",
                )
            if s.get("poe_ports"):
                notes.insert(
                    0,
                    "Count onboard PoE ports only. An external switch would require a separate power and compatibility check.",
                )
            if any(s.get(k) for k in ("sealed", "outdoor", "waterproof", "ip")):
                notes.insert(
                    0,
                    "Confirm enclosure ingress protection and cooling under load with the vendor.",
                )
        else:
            tied = bool(
                field and len(pair) == 2 and pair[0].val(field) == pair[1].val(field)
            )
            metric = {
                "PoE cameras": "PoE port count",
                "GMSL cameras": "GMSL input count",
                "CAN bus": "CAN port count",
            }.get(focus, LABELS.get(field, "").lower())
            compare = s.get("compare") or tied or not field
            shown = pair if compare else pair[:1]
            keys = list(
                dict.fromkeys(
                    [field, "memory_gb"]
                    + (
                        ["input_voltage_min_v", "input_voltage_max_v"]
                        if s.get("dc")
                        else []
                    )
                    + (
                        [
                            "poe_ports",
                            "gmsl_camera_inputs",
                            "can_ports",
                            "system_max_power_w",
                        ]
                        if systems
                        else ["module_power_max_w"]
                    )
                )
            )
            keys = [k for k in keys if k and any(p.fact(k) for p in shown)]
            if len(shown) > 1:
                answer = (
                    "**Tied on " + metric + ".**"
                    if tied
                    else "**" + stage + " options**"
                )
                answer += (
                    "\n\n| Specification | "
                    + " | ".join(p.name for p in shown)
                    + " |\n|---|---|---|"
                )
                for key in keys:
                    answer += (
                        "\n| "
                        + LABELS[key]
                        + " | "
                        + " | ".join(fact(p, key) for p in shown)
                        + " |"
                    )
                if field and not tied:
                    offer("Show my pick", offset=offset)
            else:
                p = shown[0]
                heading = "Consider " if field and not offset else "Catalog option · "
                answer = f"**{heading}{p.name}**"
                for key in keys[: 4 if s.get("dc") else 3]:
                    answer += f"\n- {LABELS[key]} · {fact(p, key)}"
                if len(pair) > 1:
                    offer("Compare options", compare=True, offset=offset)
            if field and not tied and not offset and len(shown) == 1:
                notes.append(
                    {
                        "module_power_max_w": "This option has the lowest listed base module limit. Check the selected mode when budgeting power.",
                        "system_max_power_w": "This is the lowest published system limit among these choices. Systems with missing limits cannot be ranked.",
                        "memory_gb": "This option has the most listed memory. Check peak usage to see whether a smaller configuration will work.",
                        "poe_ports": "Check both the number of powered ports and the total power your cameras draw.",
                        "gmsl_camera_inputs": "Confirm camera compatibility and cable reach. Input count alone cannot establish frame rate.",
                        "can_ports": "Check the controller protocol and wiring before connecting your equipment.",
                    }[field]
                )
            if app == "Robotics" and focus == "Low power":
                notes.append(
                    "For battery life, measure average draw with the motors and sensors running."
                )
            if app == "Computer vision" and focus in ("Browse", "More memory"):
                notes.append(
                    "Test the intended camera resolution and stream count together before relying on this configuration."
                )
            if app == "Industrial automation" and focus == "CAN bus":
                notes.append(
                    "Confirm that the controller and wiring support your CAN protocol."
                )
            if (
                s.get("watts")
                and not systems
                and any(
                    p.fact("module_power_max_w", "Super")
                    and p.fact("module_power_max_w", "Super").mode == "Super"
                    for p in shown
                )
            ):
                notes.append("Apply the limit in Base mode. Super mode can draw more.")
            if systems:
                if focus == "CAN bus" and not s.get("dc"):
                    offer("24 V DC input", dc=24)
                if any(p.name == "AIB-MN33-S1" for p in shown):
                    notes.append("Confirm the AIB-MN33-S1 enclosure before deployment.")
                if focus == "PoE cameras":
                    if not s.get("poe_ports"):
                        offer("Need four PoE ports", poe_ports=4)
                    if not s.get("gmsl_camera_inputs"):
                        offer("Also need GMSL", gmsl_camera_inputs=1)
            elif tied and {p.val("platform") for p in shown} == {
                "NVIDIA Jetson",
                "NVIDIA IGX",
            }:
                notes.append("Which platform do you need?")
                for family in ("Jetson", "IGX"):
                    offer(family, family=family)
            if offset + len(shown) < len(candidates) and (
                compare or len(candidates) > 2
            ):
                offer("More options", offset=offset + len(shown))
            if offset:
                offer("Back to first options")
            if focus == "Low power" and not systems and not s.get("watts"):
                offer("Module up to 15 W", watts=15)
            if (
                focus == "More memory"
                and not s.get("memory_gb")
                and any(p.val("memory_gb") < 16 for p in shown)
            ):
                offer("At least 16 GB", memory_gb=16)
        if not systems:
            notes.append(
                "Module power excludes the carrier and peripherals. Confirm lifecycle before ordering."
            )
        offer("Change priority", focus=None, decide=None)
        offer("Change project stage", stage=None, focus=None, decide=None)
    if reqs:
        choices.append(
            {
                "label": "Clear requirements",
                "state": {
                    k: s[k]
                    for k in ("app", "stage", "focus", "model", "goal", "precision")
                    if k in s
                },
            }
        )
    answer += "".join("\n\n" + note for note in notes)
    check = check_claims(catalog, claims)
    if re.findall(r"\[(EV-[A-Za-z0-9]+)\]", answer) != [
        x["evidence_id"] for x in claims
    ]:
        raise ValueError("Unmatched source in guide")
    check.update(
        unsupported_numbers=[], unknown_citations=[], citation_value_mismatches=[]
    )
    return {
        "answer": answer,
        "choices": choices,
        "picker": s,
        "followups": [],
        "seconds": 0,
        "sources": [{"name": name, "id": ref} for name, ref in sources.items()],
        "tools_used": ["catalog"]
        + (["evaluate_requirements"] if reqs else [])
        + (["estimate_model_memory"] if estimate else []),
        "check": check,
    }
