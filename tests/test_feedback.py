import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from agent.catalog import Catalog
from agent.evaluations.conversation_check import check_saved, load_reports
from agent.server import build_handler
from agent.tools import Tools


def _post(port, body, origin=None):
    headers = {"content-type": "application/json"}
    if origin:
        headers["Origin"] = origin
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/feedback", data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_report_is_saved_and_checkable(tmp_path):
    path = tmp_path / "fb" / "reports.jsonl"
    srv = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(Tools(Catalog()), tmp_path / "ds", tmp_path / "out", path))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        conv = [{"question": "Can a 70B LLM run on any product?", "answer": "True, but only with quantisation.",
                 "check": {"passed": True}, "followups": ["a b", "c d"], "seconds": 8, "secret": "dropped"}]
        status, res = _post(port, {"note": "odd opener", "tags": ["Confusing wording"], "turn": 0, "conversation": conv})
        assert status == 200 and res["saved"].startswith("R-")
        assert _post(port, {"note": "x", "conversation": []})[0] == 400
        assert _post(port, {"note": "x", "conversation": conv}, origin="http://evil.example")[0] == 403
    finally:
        srv.shutdown()
    reports = load_reports(path)
    assert len(reports) == 1 and reports[0]["note"] == "odd opener"
    assert "secret" not in reports[0]["conversation"][0]          # only known fields are stored
    checked = check_saved(reports[0], [])
    assert {f["rule"] for f in checked["turns"][0]["findings"]} == {"true_false_opener"}
