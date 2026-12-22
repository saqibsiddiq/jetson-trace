import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from agent.catalog import Catalog
from agent.server import build_handler
from agent.tools import Tools


def _serve(tmp_path, allow):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(Tools(Catalog()), tmp_path / "ds", tmp_path / "out",
                                                              tmp_path / "fb.jsonl", allow_uploads=allow))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _call(port, path, body=None, headers=None):
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_catalog_changes_refused_by_default(tmp_path):
    srv, port = _serve(tmp_path, allow=False)
    try:
        assert _call(port, "/api/meta")[1]["uploads"] is False
        pdf = {"content-type": "application/pdf", "X-Filename": "x.pdf"}
        js = {"content-type": "application/json"}
        assert _call(port, "/api/catalog/upload", b"%PDF-1.4 test", pdf)[0] == 403
        assert _call(port, "/api/catalog/rebuild", {}, js)[0] == 403
        assert _call(port, "/api/catalog/remove", {"file": "x.pdf"}, js)[0] == 403
        assert _call(port, "/api/catalog/documents")[0] == 403
        assert not (tmp_path / "ds").exists()                    # nothing was written
    finally:
        srv.shutdown()


def test_catalog_changes_allowed_with_flag(tmp_path):
    srv, port = _serve(tmp_path, allow=True)
    try:
        assert _call(port, "/api/meta")[1]["uploads"] is True
        status, res = _call(port, "/api/catalog/upload", b"%PDF-1.4 test",
                            {"content-type": "application/pdf", "X-Filename": "x.pdf"})
        assert status == 200 and res["saved"] == "x.pdf"
        assert _call(port, "/api/catalog/documents")[0] == 200
    finally:
        srv.shutdown()
