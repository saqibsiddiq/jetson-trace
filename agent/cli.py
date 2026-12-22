"""Ask the agent from the command line.

python -m agent.cli "What is the max AI performance of the Jetson Orin NX 16GB?"
python -m agent.cli --json out.json "..."
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .answers import markdown
from .catalog import DEFAULT_WORKBOOK, Catalog
from .llm import Agent
from .tools import Tools


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--workbook", type=Path, default=DEFAULT_WORKBOOK)
    ap.add_argument("--json", type=Path, help="Write the full result (answer, plan, checks) to this file")
    a = ap.parse_args(argv)
    agent = Agent(Tools(Catalog(a.workbook)))
    res = agent.ask(a.question)
    print(markdown(res, agent.tools.c))
    print("--- grounding check:", json.dumps(res["grounding_check"]))
    print(f"--- {res['provider']}:{res['model']} in {res['seconds']}s")
    if a.json:
        a.json.write_text(json.dumps({"question": a.question, **res}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
