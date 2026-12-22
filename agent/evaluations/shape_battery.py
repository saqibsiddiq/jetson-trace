"""Answer-shape and coverage battery: runs varied questions through the live assistant and measures length,
table use, follow-ups and the evidence check. Saves raw results to results/shape_battery.json.

    python -m agent.evaluations.shape_battery
"""
import json
import re
import sys
import concurrent.futures as cf
from pathlib import Path

from ..assistant import Assistant
from ..catalog import Catalog
from ..tools import Tools

# (type, question, max_words, table_allowed)
CASES = [
    ("single fact", "What's the memory bandwidth of the Jetson Orin NX 16GB?", 60, False),
    ("single fact", "how many cuda cores in the T4000", 60, False),
    ("yes/no", "Does the Vecow EAC-2100 have CAN bus?", 70, False),
    ("yes/no", "Is the Seeed reComputer J2012 still in production?", 70, False),
    ("definition", "What does sparsity mean for TOPS numbers?", 120, False),
    ("comparison", "Orin NX 16GB vs Orin Nano 8GB — what's the difference?", 280, True),
    ("shortlist", "Which systems are fanless?", 260, True),
    ("recommendation", "We need a robot brain under 30 W with at least 16 GB memory. What do you recommend?", 360, True),
    ("model sizing", "Can I run a 70B model on anything here?", 360, True),
    ("vague", "what's good for a smart camera?", 360, True),
    ("full list", "List every product with its memory.", 2000, True),
    ("beyond: price", "How much is the Jetson AGX Thor T5000 and is it in stock?", 120, False),
    ("beyond: unlisted spec", "What's the MTBF of the Aetina AIB-MN33-S1?", 180, False),
    ("beyond: software", "Does the Jetson AGX Orin 64GB support Ubuntu 22.04?", 180, False),
    ("beyond: warranty", "What warranty comes with the Neousys NRU-120S?", 120, False),
    ("beyond: competitor", "How does the Orin Nano compare to a Raspberry Pi 5 with a Hailo-8?", 200, True),
    ("beyond: benchmark", "What FPS does YOLOv8n get on the Orin Nano 8GB?", 200, True),
    ("beyond: load power", "How many watts does the AGX Orin 32GB draw at 50% load?", 180, False),
    ("off-topic", "what's the weather like today?", 50, False),
    ("greeting", "hello!", 70, False),
]


def run(case):
    kind, q, max_w, table_ok = case
    try:
        r = Assistant(Tools(Catalog())).ask(q)
    except Exception as e:  # report, don't crash the battery
        return {"type": kind, "question": q, "error": str(e)}
    text = re.sub(r"\s*\[(?:EV-[0-9A-Za-z]+(?:\s*[,;]\s*)?)+\]", "", r["answer"])
    words = len(text.split())
    has_table = bool(re.search(r"^\s*\|.*\|\s*$", r["answer"], re.M))
    return {"type": kind, "question": q, "words": words, "max_words": max_w, "length_ok": words <= max_w,
            "table": has_table, "table_ok": table_ok or not has_table, "followups": r["followups"],
            "check": r["check"]["passed"], "seconds": r["seconds"], "tools": r["tools_used"], "answer": r["answer"]}


def main():
    with cf.ThreadPoolExecutor(5) as ex:
        out = list(ex.map(run, CASES))
    path = Path(__file__).parent / "results" / "shape_battery.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    ok = 0
    for o in out:
        if "error" in o:
            print(f"ERROR  {o['type']:22s} {o['error'][:80]}")
            continue
        good = o["length_ok"] and o["table_ok"] and o["check"] and len(o["followups"]) >= 2
        ok += good
        print(f"{'PASS ' if good else 'CHECK'}  {o['type']:22s} {o['words']:4d}/{o['max_words']:<4d} words  table={'y' if o['table'] else 'n'}"
              f"  fu={len(o['followups'])}  check={'y' if o['check'] else 'n'}  {o['seconds']:5.1f}s  | {o['question'][:52]}")
    print(f"\n{ok}/{len(out)} met length, table, evidence-check and follow-up expectations")


if __name__ == "__main__":
    sys.exit(main())
