"""Find answer problems automatically.

Replays multi-turn conversations through the live assistant (each turn sees the earlier ones, as in the
app) and runs the rule checks in answer_lint.py on every answer. It can also check the answers saved by
the hidden Report button, without calling the model again.

    python -m agent.evaluations.conversation_check                  # all conversations in conversations.json
    python -m agent.evaluations.conversation_check --only rail,vague
    python -m agent.evaluations.conversation_check --feedback       # check reported answers (no model calls)
    python -m agent.evaluations.conversation_check --feedback --replay   # re-ask reported conversations now

Writes results/conversation_check.json (everything) and results/conversation_check.md (what to read).
Exit code 1 if any answer has an error-level finding, so it can gate a change to the prompt.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import sys
import time
from pathlib import Path

from .answer_lint import classify, lint

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
SEVERITY = {"error": 0, "warning": 1, "info": 2}


def modules_in_catalog(catalog) -> list[str]:
    return [p.name for p in catalog.products.values() if (p.category or "") == "Module"]


def replay(conv: dict, make_assistant, modules: list[str]) -> dict:
    """Ask each turn in order with the conversation so far, like the web app does."""
    history, asked, turns = [], [], []
    for item in conv["turns"]:
        q, qtype = (item, None) if isinstance(item, str) else (item[0], item[1] if len(item) > 1 else None)
        try:
            r = make_assistant().ask(q, history)
        except Exception as e:  # report and stop this conversation; later turns would be meaningless
            turns.append({"question": q, "type": qtype or classify(q), "error": f"{type(e).__name__}: {e}",
                          "findings": [{"rule": "no_answer", "severity": "error", "detail": str(e)[:200]}]})
            break
        findings = lint(q, r, asked, qtype, modules)
        turns.append({"question": q, "type": qtype or classify(q), "answer": r["answer"], "followups": r["followups"],
                      "check": r["check"]["passed"], "seconds": r["seconds"], "tools": r.get("tools_used"), "findings": findings})
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": r["answer"][:3000]}]
        asked.append(q)
    return {"id": conv["id"], "why": conv.get("why", ""), "turns": turns}


def check_saved(report: dict, modules: list[str]) -> dict:
    """Lint the answers exactly as they were shown when the reviewer pressed Report."""
    asked, turns = [], []
    for i, t in enumerate(report["conversation"]):
        q = t.get("question") or ""
        r = {"answer": t.get("answer") or "", "check": t.get("check") or {}, "followups": t.get("followups") or [], "seconds": t.get("seconds")}
        turns.append({"question": q, "type": classify(q), "answer": r["answer"], "followups": r["followups"],
                      "check": (r["check"] or {}).get("passed"), "seconds": r["seconds"], "reported": i == report.get("turn"),
                      "findings": lint(q, r, asked, None, modules)})
        asked.append(q)
    return {"id": report["id"], "why": f"Reported {report.get('at', '')}: {', '.join(report.get('tags') or [])} {report.get('note', '')}".strip(),
            "turns": turns}


def load_reports(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def write_report(results: list[dict], title: str, out_dir: Path) -> tuple[Path, int, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "conversation_check.json").write_text(json.dumps(results, indent=1, ensure_ascii=False))
    answers = [t for c in results for t in c["turns"]]
    flagged = [t for t in answers if t["findings"]]
    errors = sum(1 for t in answers if any(f["severity"] == "error" for f in t["findings"]))
    by_rule: dict[str, int] = {}
    for t in answers:
        for f in t["findings"]:
            by_rule[f["severity"] + " · " + f["rule"]] = by_rule.get(f["severity"] + " · " + f["rule"], 0) + 1
    lines = [f"# {title}", "", f"Generated {time.strftime('%Y-%m-%d %H:%M')}. {len(results)} conversations, {len(answers)} answers, "
             f"{len(flagged)} with findings, {errors} with errors.", "", "## Findings by rule", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(by_rule.items(), key=lambda kv: (SEVERITY[kv[0].split(' · ')[0]], -kv[1]))] or ["- none"]
    lines += ["", "## Answers to read", ""]
    for c in results:
        for i, t in enumerate(c["turns"]):
            if not t["findings"]:
                continue
            fs = sorted(t["findings"], key=lambda f: SEVERITY[f["severity"]])
            lines.append(f"### {c['id']} · turn {i + 1}{' (reported)' if t.get('reported') else ''}: {t['question']}")
            if c.get("why"):
                lines.append(f"_{c['why']}_")
            lines.append("")
            lines += [f"- **{f['severity']}** `{f['rule']}`: {f['detail']}" for f in fs]
            if t.get("answer"):
                lines += ["", "<details><summary>Answer</summary>", "", t["answer"], "", "</details>"]
            lines.append("")
    md = out_dir / "conversation_check.md"
    md.write_text("\n".join(lines), encoding="utf-8")
    return md, len(flagged), errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--conversations", type=Path, default=HERE / "conversations.json")
    ap.add_argument("--only", help="comma-separated conversation ids")
    ap.add_argument("--feedback", nargs="?", const=ROOT / "feedback" / "reports.jsonl", type=Path,
                    help="check reports saved by the Report button (default feedback/reports.jsonl)")
    ap.add_argument("--replay", action="store_true", help="with --feedback: ask the reported questions again now")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    a = ap.parse_args(argv)

    from ..assistant import Assistant
    from ..catalog import Catalog
    from ..tools import Tools
    catalog = Catalog()
    modules = modules_in_catalog(catalog)

    if a.feedback and not a.replay:
        reports = load_reports(a.feedback)
        if not reports:
            print(f"No reports in {a.feedback}. Open the app with ?review=1 and use the Report button under an answer.")
            return 0
        results = [check_saved(r, modules) for r in reports]
        title = f"Reported answers ({len(reports)} reports)"
    else:
        if a.feedback:
            convs = [{"id": r["id"], "why": f"Replay of report: {r.get('note', '')}",
                      "turns": [t["question"] for t in r["conversation"]]} for r in load_reports(a.feedback)]
        else:
            convs = json.loads(a.conversations.read_text())
        if a.only:
            keep = set(a.only.split(","))
            convs = [c for c in convs if c["id"] in keep]
        if not convs:
            print("Nothing to run.")
            return 0
        print(f"Replaying {len(convs)} conversations ({sum(len(c['turns']) for c in convs)} answers) with {a.workers} workers…")
        make = lambda: Assistant(Tools(catalog))
        with cf.ThreadPoolExecutor(a.workers) as ex:
            results = list(ex.map(lambda c: replay(c, make, modules), convs))
        title = "Conversation check"

    md, flagged, errors = write_report(results, title, a.out)
    for c in results:
        for i, t in enumerate(c["turns"]):
            worst = min((SEVERITY[f["severity"]] for f in t["findings"]), default=3)
            mark = ["ERROR", "WARN ", "info ", "ok   "][worst]
            rules = ", ".join(sorted({f["rule"] for f in t["findings"]}))
            print(f"{mark} {c['id'][:22]:22s} t{i + 1} {t['question'][:48]:48s} {rules}")
    total = sum(len(c["turns"]) for c in results)
    print(f"\n{total} answers · {flagged} with findings · {errors} with errors\nReport: {md}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
