"""Guided inference planning. Capacity estimates never establish runtime support."""

from .tools import VERIFIED

AI = "Running an AI model"
PRECISIONS = {"INT4": "INT4 (4-bit)", "INT8": "FP8/INT8", "FP16": "FP16/BF16"}
GOALS = {
    "Experiment with the model": "For a first test, start with one request and a short context. Measure peak memory as you increase the context.",
    "Run it interactively": "For interactive use, benchmark time to first token and tokens per second at your target context length. Memory alone cannot predict responsiveness.",
    "Maximize output quality": "Compare the same prompts against your reference model. FP16 uses more memory, but the quality difference depends on the model and task.",
    "Minimize power consumption": "Measure total power during inference, including cooling and peripherals. Published power limits cannot predict energy per request.",
    "I'm not sure": "Start with a representative prompt. Check memory, response time and quality before committing to a board.",
}


def weight_summary(estimate):
    weights = estimate["weights_gb_by_precision"]
    size = estimate["model_params_billion"]
    rows = "\n".join(
        f"| {label} | {weights[key]:g} GB |" for label, key in PRECISIONS.items()
    )
    return (
        f"**{size:g}B model · estimated memory for weights**\n\n"
        "| Precision | Weights only |\n|---|---|\n"
        + rows
        + "\n\nLeave space for the operating system, inference runtime and context cache. Longer conversations and simultaneous requests need more memory."
    )


def inference_step(s, pool, records, offer, fact, estimate):
    goal = s.get("goal")
    precision = s.get("precision")
    if goal not in GOALS:
        for label in GOALS:
            offer(label, goal=label)
        answer = weight_summary(estimate) + "\n\n**What are you trying to achieve?**"
    elif precision not in (*PRECISIONS, "Compare"):
        for label in PRECISIONS:
            offer(label, precision=label)
        offer("Compare all three", precision="Compare")
        answer = (
            GOALS[goal] + "\n\n**Which precision will you use?** "
            "INT4 uses the least memory. INT8 is a middle option. FP16 avoids low-bit quantization. "
            "Check which formats your model and runtime support."
        )
    else:
        candidates = [
            p
            for p in pool
            if p.val("memory_gb")
            and (not records or records[p.product_id]["overall"] == VERIFIED)
        ]
        if s.get("validate"):
            offer("Back to comparison", validate=None, offset=s.get("offset"))
            answer = (
                f"**Test your {s['model']}B model on the target hardware**\n\n"
                "- Confirm the inference engine supports your model format and chosen precision.\n"
                "- Load the model with your intended context length and number of simultaneous requests. Include other software that will run alongside it.\n"
                "- Record peak memory during loading and generation. Repeat with the longest prompt you expect.\n"
                "- "
                + GOALS[goal]
                + "\n\nThe catalog has no measured result for this workload."
            )
        else:
            answer = compare_models(s, candidates, offer, fact, estimate)
        offer("Change precision", precision=None)
    if goal in GOALS:
        offer("Change goal", goal=None, precision=None)
    offer(
        "Change model size",
        model=None,
        decide=True,
        goal=None,
        precision=None,
        focus=None,
    )
    offer("Change project stage", stage=None, focus=None)
    return answer


def compare_models(s, products, offer, fact, estimate):
    goal = s["goal"]
    precision = s["precision"]
    labels = list(PRECISIONS) if precision == "Compare" else [precision]
    weights = estimate["weights_gb_by_precision"]
    rows = {r["product_id"]: r for r in estimate["products"]}
    if not products:
        return "**No confirmed match.** No product with listed memory meets all the current requirements. Review the constraints before choosing hardware."

    systems = s["stage"] == "Production system"
    power = "system_max_power_w" if systems else "module_power_max_w"
    low_power = goal == "Minimize power consumption"
    # Prefer smaller viable configurations for testing. Never hide a kit's
    # shortfall when the other kit has a much larger memory capacity.
    minimum = min(weights[PRECISIONS[k]] for k in labels)

    def order(p):
        ram = p.val("memory_gb")
        return (
            ram <= minimum,
            (p.val(power) or float("inf")) if low_power else ram,
            ram,
        )

    if len(products) > 2:
        products.sort(key=order)
    else:
        products.sort(key=lambda p: p.val("memory_gb"))
    offset = s.get("offset", 0)
    if type(offset) is not int or not 0 <= offset < len(products):
        offset = 0
    shown = products[offset : offset + 2]
    if offset + 2 < len(products):
        offer("More options", offset=offset + 2)
    if offset:
        offer("Back to first options", offset=0)
    if s["stage"] == "Custom board" and len(products) > 2 and not s.get("family"):
        offer("Jetson only", family="Jetson")

    def remaining(p, label):
        return rows[p.product_id]["remaining_after_weights_gb"].get(PRECISIONS[label])

    def cell(p, label):
        value = remaining(p, label)
        if value is None:
            return "Too small"
        if not value:
            return "No room left"
        return f"{value:g} GB left"

    size = s["model"]
    header = (
        "Precision comparison"
        if precision == "Compare"
        else f"{precision} · {minimum:g} GB of weights"
    )
    parts = [f"**{size}B model · {header}**"]
    if precision != "Compare":
        offer("Compare all three", precision="Compare")
    if any(p.val("memory_gb") > minimum for p in shown):
        offer("How to validate", validate=True, offset=offset)
    if size > 7 and any(p.val("memory_gb") * 0.75 < minimum for p in shown):
        smaller = max(n for n in (7, 13, 27, 32) if n < size)
        if any(p.val("memory_gb") > minimum * smaller / size for p in shown):
            offer(f"Try {smaller}B instead", model=smaller)

    if all(p.val("memory_gb") <= minimum for p in shown):
        parts.append(
            "**No room for inference on these options.** The weights alone use all the listed memory or exceed it."
        )
    elif len(labels) == 1:
        tight = [
            p
            for p in shown
            if 0 < (remaining(p, precision) or 0) < p.val("memory_gb") / 4
        ]
        roomy = [
            p for p in shown if (remaining(p, precision) or 0) >= p.val("memory_gb") / 4
        ]
        if tight:
            parts.append(
                (
                    "**Both options are a tight fit.** "
                    if len(tight) > 1
                    else f"**{tight[0].name} is a tight fit.** "
                )
                + (
                    f"Only {remaining(tight[0], precision):g} GB would remain before loading the operating system, runtime and context cache."
                    if len(tight) == 1
                    else "Each would have less than a quarter of its memory left for the operating system, runtime and context cache."
                )
            )
        if roomy:
            best = roomy[0]
            if len(roomy) > 1 and roomy[0].val("memory_gb") == roomy[1].val(
                "memory_gb"
            ):
                parts.append(
                    "Both options leave the same estimated space. Check the required platform and interfaces before choosing."
                )
            elif tight and low_power:
                parts.append(
                    f"{best.name} leaves more memory, but check its power limit against your budget before switching."
                )
            elif tight:
                parts.append(
                    f"{best.name} leaves more room for testing. "
                    + (
                        "These are the two kit sizes in the catalog. Your workload may need far less than the larger kit offers."
                        if s["stage"] == "Prototype" and len(products) == 2
                        else "Check peak memory before choosing a capacity."
                    )
                )
            elif len(roomy) > 1:
                parts.append(
                    f"Start testing with {min(roomy, key=lambda p: p.val('memory_gb')).name} for a smaller memory configuration. The larger option gives you more space for longer contexts or concurrent requests."
                )
            else:
                parts.append(
                    f"{best.name} leaves room beyond the weights. Verify the complete workload on hardware."
                )
        elif tight:
            parts.append(
                "Test with a short context first. The complete workload may still exceed memory."
            )
    else:
        parts.append(
            "Each row shows the estimated space left after loading just the weights. Allow for the runtime, operating system and context cache."
        )
        for label in labels:
            offer(label, precision=label)
    lines = [
        "| Specification | " + " | ".join(p.name for p in shown) + " |",
        "|" + "---|" * (len(shown) + 1),
    ]

    def add_row(label, values):
        lines.append("| " + label + " | " + " | ".join(values) + " |")

    add_row("Memory", [fact(p, "memory_gb") for p in shown])
    for label in labels:
        add_row(label, [cell(p, label) for p in shown])
    add_row(
        "System limit" if systems else "Module limit", [fact(p, power) for p in shown]
    )
    parts.append("\n".join(lines))
    if len(labels) == 1 and any(p.val("memory_gb") > minimum for p in shown):
        parts.append(GOALS[goal])
    if low_power and any(not p.fact(power) for p in shown):
        parts.append("A missing power limit prevents a complete power comparison.")
    if systems:
        parts.append(
            "Confirm enclosure, cooling and the installed module with the vendor."
        )
    else:
        parts.append("Module power excludes the carrier and peripherals.")
    return "\n\n".join(parts)
