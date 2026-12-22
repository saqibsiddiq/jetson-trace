"""Demo web app (standard library only).

    python -m agent.server            # http://127.0.0.1:8765

Endpoints
  GET  /                      the single-page UI
  GET  /api/meta              catalog size, provider status
  GET  /api/products          product list (for the UI pickers)
  POST /api/ask               {"question": "...", "history": [...]} -> LLM agent answer + decision record
  POST /api/evaluate          {"requirements": [...]} -> deterministic decision record (no LLM)
  GET  /api/evidence?ids=...  evidence rows
  POST /api/catalog/upload|rebuild|remove, GET /api/catalog/documents
                              staff-only catalog changes; 403 unless started with --allow-uploads
  POST /api/feedback          {"note": "...", "tags": [...], "turn": n, "conversation": [...]} -> appended to
                              feedback/reports.jsonl (the Report button only shows in review mode: ?review=1)
"""

from __future__ import annotations

import argparse
import re
import threading
import time
import types
import hashlib
import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .answers import execute, markdown
from .assistant import Assistant, AssistantError, provider as ai_provider
from .catalog import DEFAULT_WORKBOOK, Catalog
from .catalog_chat import catalog_chat
from .discovery import local_plan,resolve
from .evaluations.run_demo import HERE
from .llm import Agent, LLMError, provider_from_env
from .picker import route_picker
from .tools import REQ_KINDS, Tools

STATIC = Path(__file__).parent / "static"
UPLOADS_OFF = "Catalog changes are turned off on this server. Restart it with --allow-uploads to add or remove datasheets."


def build_handler(tools: Tools, datasheets: Path, output: Path, feedback: Path | None = None, allow_uploads: bool = False, *, public: bool = False):
    feedback = feedback or Path(__file__).resolve().parents[1] / "feedback" / "reports.jsonl"
    try:
        provider, model = provider_from_env()
        llm_status = {"available": True, "provider": provider, "model": model}
    except LLMError as e:
        llm_status = {"available": False, "reason": str(e)}

    ai = None if public else ai_provider()
    ai_status = {"available": True, "model": ai[1]} if ai else {
        "available": False, "reason": "sign in with `claude auth login` or set ANTHROPIC_API_KEY"}
    state = types.SimpleNamespace(catalog=tools.c, sources={}, examples=[], lock=threading.Lock(), last_rebuild=None)

    def save_report(body: dict) -> dict:
        """Append one reviewer report (the conversation up to the reported answer) to a JSONL file."""
        conv = body.get("conversation")
        if not isinstance(conv, list) or not conv:
            raise ValueError("A report needs the conversation it is about.")
        turns = []
        for t in conv[:40]:
            if not isinstance(t, dict):
                raise ValueError("Each conversation turn must be an object.")
            turns.append({k: t.get(k) for k in ("question", "answer", "check", "followups", "seconds", "tools_used")})
        tags = [str(x)[:40] for x in body.get("tags", []) if isinstance(x, str)][:8] if isinstance(body.get("tags"), list) else []
        turn = body.get("turn")
        report = {
            "id": "R-" + hashlib.sha256(json.dumps(turns, sort_keys=True, default=str).encode() + str(time.time()).encode()).hexdigest()[:8].upper(),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "note": str(body.get("note", ""))[:2000],
            "tags": tags,
            "turn": turn if isinstance(turn, int) and 0 <= turn < len(turns) else len(turns) - 1,
            "catalog_snapshot": state.catalog.snapshot,
            "products": len(state.catalog.products),
            "conversation": turns,
        }
        with state.lock:
            feedback.parent.mkdir(parents=True, exist_ok=True)
            with feedback.open("a", encoding="utf-8") as f:
                f.write(json.dumps(report, ensure_ascii=False, default=str) + "\n")
        return {"saved": report["id"]}

    def refresh():
        """Recompute everything derived from the loaded catalog (after start-up or a rebuild)."""
        catalog = state.catalog = tools.c
        examples = []
        for q in json.loads((HERE / "demo_queries.json").read_text()):
            path = HERE / "results" / "demo" / (q["id"] + ".json")
            if path.is_file():
                record = json.loads(path.read_text())
                if record.get("snapshot") == catalog.snapshot and record.get("question") == q["question"]:
                    examples.append({"id": q["id"], "question": q["question"], "plan": record.get("plan")})
        sources = {}
        for name, digest in catalog.documents.items():
            path = datasheets / name
            if Path(name).name == name and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest:
                sources[name] = path
        state.examples, state.sources = examples, sources

    refresh()

    def rebuild() -> dict:
        """Run the deterministic pipeline over the datasheet folder and hot-swap the catalog if it publishes."""
        from trace_ingest.pipeline import WORKBOOK_NAME, run as run_pipeline
        before = {p.product_id: p.name for p in tools.c.products.values()}
        with state.lock:
            t0 = time.time()
            result = run_pipeline(datasheets, output, quiet=True)
            if result["published"]:
                tools.c = Catalog(output / WORKBOOK_NAME)
                refresh()
        after = {p.product_id: p.name for p in tools.c.products.values()}
        by_file = {p.doc.filename: p for p in result["products"]}
        docs = []
        for d in result["docs"]:
            p = by_file.get(d.filename)
            facts = [f for f in p.facts if f.value is not None] if p else []
            docs.append({
                "file": d.filename, "outcome": result["outcomes"].get(d.filename, ""),
                "layout": d.layout, "product": p.value("product_name") if p else None,
                "product_id": p.product_id if p else None,
                "standard_values": sum(not f.attribute_id.startswith("extra:") for f in facts),
                "additional_specs": sum(f.attribute_id.startswith("extra:") for f in facts),
                "unmapped_labels": sorted({f.raw_label for f in facts if f.attribute_id.startswith("extra:")})[:25],
                "problem": None if p else result["outcomes"].get(d.filename, "not processed"),
            })
        summary = {
            "published": result["published"], "seconds": round(time.time() - t0, 1),
            "products_before": len(before), "products_after": len(after),
            "added": [after[k] for k in after if k not in before],
            "removed": [before[k] for k in before if k not in after],
            "documents": docs,
            "blocking_reason": None if result["published"] else (
                "; ".join(result["problems"][:3]) or "a catalog-level check failed (see output/rejected.json)"),
        }
        state.last_rebuild = summary
        return summary

    class H(BaseHTTPRequestHandler):
        def _send(self, code, payload, ctype="application/json"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload, default=str).encode()
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(body)))
            self.send_header("cache-control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):  # quieter console: log API calls and errors only
            first = str(args[0]) if args else ""
            if "/api/" in first or "code" in fmt:
                super().log_message(fmt, *args)

        def do_HEAD(self):
            self.send_response(200 if urlparse(self.path).path in ("/", "/index.html") else 404)
            self.end_headers()

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/guided":
                return self._send(200, (STATIC / "guided.html").read_bytes(), "text/html; charset=utf-8")
            if u.path in ("/styles.css", "/app.js", "/board.svg", "/icons.svg", "/font.woff2"):
                mime = {
                    ".js": "text/javascript",
                    ".svg": "image/svg+xml",
                    ".css": "text/css",
                    ".woff2": "font/woff2",
                }
                path = STATIC / u.path[1:]
                if path.is_file():
                    return self._send(200, path.read_bytes(), mime[path.suffix])
            if u.path == "/catalog.xlsx":
                return self._send(
                    200,
                    state.catalog.path.read_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            if u.path == "/source":
                ev = state.catalog.evidence.get(parse_qs(u.query).get("id", [""])[0])
                if ev and ev.file in state.sources:
                    return self._send(200, state.sources[ev.file].read_bytes(), "application/pdf")
                return self._send(404, {"error": "Source PDF unavailable"})
            if u.path == "/api/meta":
                return self._send(
                    200,
                    {
                        "products": len(tools.c.products),
                        "evidence": len(tools.c.evidence),
                        "workbook": tools.c.path.name,
                        "llm": llm_status,
                        "ai": ai_status,
                        "requirement_kinds": REQ_KINDS,
                        "snapshot": state.catalog.snapshot,
                        "uploads": allow_uploads,
                        "public": public,
                        "examples": state.examples,
                        "items": tools.catalog_overview()["products"],
                        "fields": {k: d["Column name"] for k, d in state.catalog.dictionary.items()},
                    },
                )
            if u.path == "/api/catalog/documents":
                if not allow_uploads:
                    return self._send(403, {"error": UPLOADS_OFF})
                files = sorted(p.name for p in datasheets.glob("*.pdf"))
                by_file = {}
                for pr in state.catalog.products.values():
                    srcs = {e.file for evs in pr.facts.values() for e in evs}
                    for f in srcs:
                        by_file[f] = pr.name
                return self._send(200, {"documents": [{"file": f, "product": by_file.get(f)} for f in files],
                                        "products": len(state.catalog.products), "last_rebuild": state.last_rebuild})
            if u.path == "/api/products":
                return self._send(200, tools.catalog_overview())
            if u.path == "/api/evidence":
                ids = parse_qs(u.query).get("ids", [""])[0].split(",")
                result = tools.get_source_evidence([i for i in ids if i])
                for e in result["evidence"]:
                    e["available"] = e.get("file") in state.sources
                return self._send(200, result)
            if u.path == "/api/search":
                return self._send(200, tools.search_products(parse_qs(u.query).get("q", [""])[0]))
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urlparse(self.path).path
            if path.startswith("/api/catalog/") and not allow_uploads:
                # Changing the catalog is a staff action: refused unless the server was started with --allow-uploads.
                return self._send(403, {"error": UPLOADS_OFF})
            if path == "/api/catalog/upload":
                return self._upload()
            return self._post_json()

        def _upload(self):
            """Save one PDF (raw body) into the datasheet folder. Nothing is parsed here."""
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return self._send(403, {"error": "Origin mismatch"})
            n = int(self.headers.get("content-length", 0) or 0)
            if not 0 < n <= 30_000_000:
                return self._send(413, {"error": "Each PDF must be under 30 MB."})
            name = unquote(self.headers.get("X-Filename", "") or "upload.pdf")
            name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._") or "upload"
            if not name.lower().endswith(".pdf"):
                name += ".pdf"
            data = self.rfile.read(n)
            if not data.startswith(b"%PDF-"):
                return self._send(415, {"error": f"{name} is not a PDF."})
            datasheets.mkdir(parents=True, exist_ok=True)
            target = datasheets / name
            replaced = target.exists()
            target.write_bytes(data)
            return self._send(200, {"saved": name, "replaced": replaced, "bytes": n})

        def _post_json(self):
            # Browsers must send JSON from this local application.
            if self.headers.get_content_type() != "application/json":
                return self._send(415, {"error": "Expected application/json"})
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).netloc != self.headers.get("Host"):
                return self._send(403, {"error": "Origin mismatch"})
            u = urlparse(self.path)
            try:
                n = int(self.headers.get("content-length", 0))
                if n > 1_000_000 or n < 0:
                    return self._send(413, {"error": "Request too large"})
                body = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                return self._send(400, {"error": "invalid JSON"})
            try:
                if not isinstance(body, dict):
                    raise ValueError("Expected JSON object")
                if u.path == "/api/catalog/rebuild":
                    return self._send(200, rebuild())
                if u.path == "/api/catalog/remove":
                    name = Path(str(body.get("file", ""))).name
                    src = datasheets / name
                    if not name.lower().endswith(".pdf") or not src.is_file():
                        return self._send(404, {"error": "No such datasheet."})
                    trash = datasheets / ".removed"
                    trash.mkdir(exist_ok=True)
                    src.replace(trash / name)      # kept, not deleted, so it can be restored
                    return self._send(200, dict(rebuild(), removed_file=name))
                if public and u.path == "/api/feedback":
                    return self._send(403, {"error": "Reports are disabled on the public demo."})
                if u.path == "/api/feedback":
                    return self._send(200, save_report(body))
                if u.path == "/api/run":
                    result = execute(tools, body["plan"])
                    return self._send(200, dict(result, export=markdown(result, state.catalog)))
                if u.path == "/api/evaluate":
                    return self._send(
                        200,
                        tools.evaluate_requirements(
                            body.get("requirements", []), body.get("product_ids"), body.get("categories")
                        ),
                    )
                if u.path == "/api/guide":
                    q = str(body.get("question", "")).strip()[:2000]
                    hist = body.get("history", [])[-6:]
                    try:
                        if public:
                            raise LLMError("Public catalog mode")
                        result = Agent(tools).ask(q, hist)
                    except LLMError:
                        plan = resolve(tools.c, local_plan(tools.c, q, hist), q, hist)
                        result = execute(tools, plan, q)
                        result["provider"] = "local"
                        result["notice"] = "Using local search. Check the selected products and filters."
                    return self._send(200, dict(result, export=markdown(result, tools.c)))
                if u.path == "/api/ask":
                    q = str(body.get("question", "")).strip()[:2000]
                    if not q:
                        return self._send(400, {"error": "Please type a question."})
                    hist = body.get("history", []) if isinstance(body.get("history"), list) else []
                    def answer(on_event=None):
                        local = route_picker(tools.c, q, body)
                        if local is not None:
                            return local
                        if not ai:
                            return catalog_chat(tools, q, state.examples)
                        return Assistant(tools).ask(q, hist, on_event=on_event)

                    if body.get("stream"):
                        # Newline-delimited JSON: status / delta / reset events, then one final result.
                        self.send_response(200)
                        self.send_header("content-type", "application/x-ndjson")
                        self.send_header("cache-control", "no-store")
                        self.send_header("connection", "close")
                        self.end_headers()

                        def emit(kind, data):
                            try:
                                self.wfile.write((json.dumps({"t": kind, "d": data}, default=str) + "\n").encode())
                                self.wfile.flush()
                            except (BrokenPipeError, ConnectionResetError):
                                pass

                        try:
                            emit("final", answer(emit))
                        except AssistantError as e:
                            emit("error", str(e))
                        except Exception as e:  # never leak a stack trace to the page
                            traceback.print_exc()
                            emit("error", f"{type(e).__name__}: {e}")
                        self.close_connection = True
                        return None
                    try:
                        return self._send(200, answer())
                    except AssistantError as e:
                        return self._send(503, {"error": str(e)})
            except LLMError as e:
                return self._send(
                    502,
                    {
                        "error": f"Language model unavailable: {e}. The deterministic Decision "
                        "Record still works."
                    },
                )
            except (KeyError, TypeError, ValueError, AttributeError) as e:
                return self._send(400, {"error": str(e)})
            except Exception as e:  # never leak a stack trace to the page
                traceback.print_exc()
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})
            return self._send(404, {"error": "not found"})

    return H


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasheets", type=Path, default=root / "datasheets", help="Folder of datasheet PDFs")
    ap.add_argument("--output", type=Path, default=root / "output", help="Folder for the generated workbook")
    ap.add_argument("--workbook", type=Path, default=None, help="Workbook to load (default: <output>/catalog)")
    ap.add_argument("--feedback", type=Path, default=root / "feedback" / "reports.jsonl", help="Where Report-button reports are appended")
    ap.add_argument("--allow-uploads", action="store_true",
                    help="Allow adding and removing datasheets from the app (staff only; off by default)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
    a = ap.parse_args(argv)
    from trace_ingest.pipeline import WORKBOOK_NAME
    workbook = a.workbook or a.output / WORKBOOK_NAME
    tools = Tools(Catalog(workbook))
    srv = ThreadingHTTPServer((a.host, a.port), build_handler(tools, a.datasheets, a.output, a.feedback, a.allow_uploads))
    print(f"Project Trace agent on http://{a.host}:{a.port}  ({len(tools.c.products)} products from {workbook})"
          f"  · catalog uploads {'ON' if a.allow_uploads else 'off (start with --allow-uploads to enable)'}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
