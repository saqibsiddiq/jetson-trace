import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DATASHEETS = ROOT / "datasheets"


@pytest.fixture(scope="session")
def run_result(tmp_path_factory):
    if not DATASHEETS.is_dir():
        pytest.skip("datasheets/ folder not present")
    from trace_ingest.pipeline import run

    out = tmp_path_factory.mktemp("out")
    return run(DATASHEETS, out, quiet=True)


@pytest.fixture(scope="session")
def reference():
    return json.loads((ROOT / "tests/fixtures/reference_values.json").read_text())["values"]
