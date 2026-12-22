"""Capture model-selected plans and their evidence-based answers."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from ..answers import markdown
from ..catalog import Catalog
from ..llm import Agent
from ..tools import Tools

HERE = Path(__file__).parent


def save(q, c, result, folder, stamp):
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / q["id"]
    payload = {**q, "run_utc": stamp, **result}
    doc = f"# {q['id']} — {q['type']}\n\n{q['question']}\n\n" + markdown(result, c)
    doc += f"\nGenerated {stamp} · {result['provider']} / {result['model']} · {result['seconds']} s · snapshot {c.snapshot[:12]}\n"
    out.with_suffix(".json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    out.with_suffix(".md").write_text(doc)
    print(q["id"], result["answer"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", type=Path, default=HERE / "demo_queries.json")
    ap.add_argument("--out-name", default="demo")
    ap.add_argument("--only", nargs="+")
    args = ap.parse_args()
    c = Catalog()
    a = Agent(Tools(c))
    for q in json.loads(args.file.read_text()):
        if not args.only or q["id"] in args.only:
            result = a.ask(q["question"])
            save(q, c, result, HERE / "results" / args.out_name, datetime.now(timezone.utc).isoformat())


if __name__ == "__main__":
    main()
