"""Language models choose a typed catalog action. Product claims are rendered locally."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from .discovery import resolve
from .tools import REQ_KINDS, Tools

SYSTEM_PROMPT = (Path(__file__).parent / "system_prompt.md").read_text()


class LLMError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(f"[agent {time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def _post(url: str, body: dict, headers: dict, timeout: int = 60, attempts: int = 3) -> dict:
    data = json.dumps(body).encode()
    last = None
    for attempt in range(attempts):
        t0 = time.time()
        req = urllib.request.Request(url, data=data, headers={"content-type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                out = json.load(r)
            log(f"{url.split('/')[-1][:40]} ok in {time.time() - t0:.1f}s ({len(data) // 1024} KB sent)")
            return out
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:500]
            last = LLMError(f"HTTP {e.code}: {msg}")
            log(f"{url.split('/')[-1][:40]} HTTP {e.code} after {time.time() - t0:.1f}s")
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2 * (attempt + 1))
                continue
            raise last
        except (urllib.error.URLError, TimeoutError) as e:
            last = LLMError(f"network error: {e}")
            log(f"{url.split('/')[-1][:40]} network error after {time.time() - t0:.1f}s: {e}")
            time.sleep(2 * (attempt + 1))
    raise last  # type: ignore[misc]


def provider_from_env() -> tuple[str, str]:
    p = os.environ.get("TRACE_LLM_PROVIDER")
    if (
        p == "claude"
        and not shutil.which(os.environ.get("TRACE_CLAUDE_BIN", "claude"))
        or p in {"anthropic", "gemini"}
        and not os.environ.get(p.upper() + "_API_KEY")
    ):
        raise LLMError("Requested provider is not configured.")
    if p == "claude" or (
        not p
        and shutil.which(os.environ.get("TRACE_CLAUDE_BIN", "claude"))
        and not os.environ.get("ANTHROPIC_API_KEY")
    ):
        return "claude", os.environ.get("TRACE_LLM_MODEL", "sonnet")
    if p == "anthropic" or (not p and os.environ.get("ANTHROPIC_API_KEY")):
        return "anthropic", os.environ.get("TRACE_LLM_MODEL", "claude-sonnet-5-5")
    if p == "gemini" or (not p and os.environ.get("GEMINI_API_KEY")):
        return "gemini", os.environ.get(
            "TRACE_LLM_MODEL", "gemini-3-flash-preview,gemini-3.5-flash,gemini-3.5-flash-lite"
        )
    raise LLMError("No LLM credentials: set ANTHROPIC_API_KEY or GEMINI_API_KEY (see README).")


class Agent:
    def __init__(self, tools: Tools, provider: str | None = None, model: str | None = None):
        self.tools = tools
        if provider is None:
            provider, model = provider_from_env()
        self.provider, self.model = provider, model

    def plan(self, question, history=None):
        catalog = self.tools.c
        context = {
            "catalog": self.tools.catalog_overview()["products"],
            "fields": {k: v["Column name"] for k, v in catalog.dictionary.items() if k != "product_summary"},
            "requirements": REQ_KINDS,
            "previous": (history or [])[-2:],
            "question": question,
        }
        prompt = json.dumps(context, ensure_ascii=False)
        if self.provider == "claude":
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK", "CLAUDECODE"))
            }
            cmd = [
                os.environ.get("TRACE_CLAUDE_BIN", "claude"),
                "-p",
                prompt,
                "--model",
                self.model,
                "--system-prompt",
                SYSTEM_PROMPT,
                "--tools",
                "",
                "--strict-mcp-config",
                "--permission-mode",
                "dontAsk",
                "--no-session-persistence",
                "--setting-sources",
                "",
                "--output-format",
                "json",
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    cwd=tempfile.gettempdir(),
                    timeout=50,
                    stdin=subprocess.DEVNULL,
                    env=env,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise LLMError("Claude CLI unavailable or timed out") from exc
            if proc.returncode:
                raise LLMError("Check Claude CLI login and capacity")
            response = json.loads(proc.stdout)
            if response.get("is_error"):
                raise LLMError("Model refused the request")
            raw = response["result"]
            self.used_model = ",".join((response.get("modelUsage") or {}).keys()) or self.model
        elif self.provider == "anthropic":
            result = _post(
                "https://api.anthropic.com/v1/messages",
                {
                    "model": self.model,
                    "max_tokens": 1200,
                    "system": SYSTEM_PROMPT,
                    "messages": [{"role": "user", "content": prompt}],
                },
                {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                attempts=1,
            )
            raw = result["content"][0]["text"]
        else:
            for m in self.model.split(","):
                try:
                    result = _post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                        {
                            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                            "generationConfig": {"responseMimeType": "application/json"},
                        },
                        {"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                        attempts=1,
                        timeout=15,
                    )
                    raw = result["candidates"][0]["content"]["parts"][0]["text"]
                    self.used_model = m
                    break
                except (LLMError, KeyError, IndexError):
                    continue
            else:
                raise LLMError("Gemini is unavailable")
        plan = json.loads(raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```"))
        if not isinstance(plan, dict):
            raise LLMError("Expected one query plan")
        return plan

    def ask(self, question, history=None):
        from .answers import execute

        start = time.monotonic()
        try:
            plan = resolve(self.tools.c, self.plan(question, history), question, history)
            result = execute(self.tools, plan, question)
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            raise LLMError("Could not validate the model's query. Please rephrase.") from exc
        return dict(
            result,
            provider=self.provider,
            model=getattr(self, "used_model", self.model),
            seconds=round(time.monotonic() - start, 1),
        )


# -------------------------------------------------------------------- compact tool views
def compact_for_model(name: str, out: dict) -> dict:
    """Shrink large tool results for the model without changing any value: evidence is kept as IDs."""
    if name == "evaluate_requirements" and "records" in out:
        recs = []
        for r in out["records"]:

            def slim(x):
                d = {
                    "requirement": x["label"],
                    "result": x["result"],
                    "value": x["value"],
                    "evidence_ids": [e["evidence_id"] for e in x["evidence"]],
                }
                if x.get("note"):
                    d["note"] = x["note"]
                if x.get("caveats"):
                    d["caveats"] = x["caveats"]
                return d

            base = {
                "product_id": r["product_id"],
                "name": r["name"],
                "category": r["category"],
                "overall": r["overall"],
                "evaluated_mode": r["evaluated_mode"],
                "lifecycle": r["lifecycle"],
            }
            if r["overall"] == "Excluded":
                base["failed"] = [slim(x) for x in r["results"] if x["result"] == "FAIL"]
            else:
                base["results"] = [slim(x) for x in r["results"]]
                base["confirm_before_ordering"] = r.get("confirm_before_ordering", [])
                if "key_specs" in r:
                    base["key_specs"] = r["key_specs"]
            recs.append(base)
        return {k: v for k, v in out.items() if k != "records"} | {"records": recs}
    if name == "get_product_specs" and "specs" in out:
        specs = [
            {
                k: s[k]
                for k in (
                    "attribute",
                    "mode",
                    "value",
                    "evidence_id",
                    "qualifiers",
                    "review_status",
                    "method",
                )
            }
            for s in out["specs"]
        ]
        return out | {"specs": specs}
    return out


def verify_answer(answer: str, trace: list[dict], question: str, evidence=None):
    """Conservative import check for legacy, standalone quantity citations.

    Free-form statements cannot be certified. The live path uses typed claims instead.
    """
    from .tools import _fmt

    evidence = evidence or {}
    returned = set()

    def visit(v):
        if isinstance(v, dict) and "error" not in v:
            if "evidence_id" in v:
                returned.add(v["evidence_id"])
            for item in v.values():
                visit(item)
        elif isinstance(v, list):
            for item in v:
                visit(item)

    visit([t["result"] for t in trace])
    ids = re.findall(r"EV-[a-zA-Z0-9]+", answer)
    bad = [i for i in ids if i not in returned or i not in evidence]
    missing = []
    wrong = []
    pattern = r"(-?[\d,]+(?:\.\d+)?\s*(?:GB/s|GB|TOPS|TFLOPS|W|V|°C|g|mm|Gbps))\b(?:\s*\[(EV-[A-Z0-9]+)\])?"
    pairs = re.findall(pattern, answer)
    for text, i in pairs:
        e = evidence.get(i)
        if not i:
            missing.append(text)
        elif not e or _fmt(e.value, e.unit) != text:
            wrong.append(text)
    residue = re.sub(pattern, "", answer).strip(" .\n")
    return dict(
        numbers_checked=len(pairs),
        citations=len(ids),
        unsupported_numbers=missing,
        unknown_citations=bad,
        citation_value_mismatches=wrong,
        passed=bool(pairs) and not any([bad, wrong, missing, residue]),
    )
