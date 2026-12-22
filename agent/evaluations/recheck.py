"""Replay saved plans locally. Exit nonzero on snapshot or answer drift."""

import json

from ..answers import execute
from .run_demo import HERE, Catalog, Tools, markdown


def check():
    c = Catalog()
    for dataset in ("demo", "adversarial"):
        for query in json.loads((HERE / f"{dataset}_queries.json").read_text()):
            path = HERE / "results" / dataset / (query["id"] + ".json")
            r = json.loads(path.read_text())
            fresh = execute(Tools(c), r["plan"], query["question"])
            if (
                query["question"] != r["question"]
                or any(fresh[k] != r[k] for k in fresh)
                or markdown(fresh, c) not in path.with_suffix(".md").read_text()
            ):
                raise ValueError(f"Stale recording {path}")
            print(path.stem, "OK")


if __name__ == "__main__":
    check()
