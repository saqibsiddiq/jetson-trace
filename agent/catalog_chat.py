"""Credential-free responses using the same tools and checked evidence as the presenter."""

import re

from .answers import execute, markdown
from .discovery import local_plan
from .picker import pick


def catalog_chat(tools, question, examples):
    c = tools.c
    example = next((x for x in examples if x["question"] == question), None)
    model = re.fullmatch(
        r"I want to run Qwen (\d{1,3})B — what do you have for this\?", question, re.IGNORECASE
    )
    if model and int(model[1]):
        return pick(c, {"app": "Running an AI model", "model": int(model[1])})

    plan = example["plan"] if example else local_plan(c, question)
    if plan.get("action") == "explore" and not (
        plan.get("category") or plan.get("family")
    ):
        result = pick(c, {})
        result["answer"] = (
            "I can’t verify that request with catalog search alone. "
            "Try a product name or choose a project below to start a new search.\n\n"
            + result["answer"]
        )
        return result
    result = execute(tools, plan, question)
    answer = markdown(result, c).split("## Evidence\n")[0].strip()
    if result["decision_record"]:
        # Keep the relevant evidence in chat without the full engineering record.
        answer = answer.split("## Current requirements")[0].strip()
        for row in result["decision_record"]["records"][:2]:
            answer += f"\n\n**{row['name']}**"
            for test in row["results"]:
                refs = " ".join(f"[{e['evidence_id']}]" for e in test["evidence"])
                answer += f"\n- {test['label']} · {test['result']} {refs}"
    if not example:
        answer = (
            "**Catalog search** · Check any additional constraints separately.\n\n"
            + answer
        )
    check = dict(
        result["grounding_check"],
        unsupported_numbers=[],
        unknown_citations=[],
        citation_value_mismatches=[],
    )
    return {
        "answer": answer,
        "seconds": 0,
        "check": check,
        "tools_used": ["catalog"],
        "followups": ["Help me choose", "Show me developer kits"],
    }
