"""Trace assistant: Claude answers in plain language using only the deterministic catalog tools.

Claude runs through the Claude Code CLI (`claude -p`) with every built-in tool disabled. The catalog tools
are exposed by `agent/mcp_server.py` over MCP, so the only facts Claude can see come from the workbook.
If ANTHROPIC_API_KEY is set, the Anthropic Messages API is used instead (same prompt, same tools).
After every answer a deterministic check confirms that numbers and citations came from tool output.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from threading import Timer
import urllib.error
import urllib.request
from pathlib import Path

from .llm import compact_for_model
from .tools import TOOL_SPECS, Tools

PROMPT = (Path(__file__).parent / "assistant_prompt.md").read_text()
ROOT = Path(__file__).resolve().parents[1]
MAX_STEPS = 10


class AssistantError(RuntimeError):
    pass


STATUS = {
    "estimate_model_memory": "Estimating model memory against each product…",
    "evaluate_requirements": "Checking every product against your requirements…",
    "compare_products": "Comparing products side by side…",
    "get_product_specs": "Looking up datasheet specs…",
    "search_products": "Finding the product…",
    "catalog_overview": "Scanning the catalog…",
    "get_source_evidence": "Opening the datasheet evidence…",
    "search_specs": "Searching every datasheet for that spec…",
}


FOLLOWUP_MARK = "<<FOLLOWUPS>>"


def split_followups(text: str) -> tuple[str, list[str]]:
    """Separate the answer from the suggested next questions the model appends after <<FOLLOWUPS>>."""
    if FOLLOWUP_MARK not in text:
        return text.strip(), []
    body, tail = text.split(FOLLOWUP_MARK, 1)
    qs = []
    for line in tail.splitlines():
        q = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip('"')
        if 4 <= len(q) <= 140 and q not in qs:
            qs.append(q)
    return body.strip(), qs[:4]


# Suggestion topics -> catalog attributes that could answer them. Used to drop suggestions the catalog
# has no data for (e.g. "camera inputs" for bare modules). Deliberately conservative: unknown topic = keep.
TOPICS = {
    r"camera|gmsl|mipi|csi": {"mipi_camera_inputs", "gmsl_camera_inputs"},
    r"\bpoe\b|power over ethernet": {"poe", "poe_ports", "poe_budget_w", "poe_standard"},
    r"ethernet|\blan\b|network port|\bsfp|qsfp|gbe": {"ethernet_ports", "max_ethernet_speed_gbps", "sfp_qsfp_ports"},
    r"\bcan\b|can bus|can-bus": {"can_bus", "can_ports"},
    r"\busb\b": {"usb_ports"},
    r"serial|rs-?232|rs-?485|com port": {"serial_com", "serial_ports"},
    r"temperature|ambient|outdoor|thermal|\bhot\b|cold|°c|heat": {"operating_temp_min_c", "operating_temp_max_c",
                                                                "module_ttp_max_c", "module_tj_max_c"},
    r"\bip\s?\d\d|ip rating|waterproof|dustproof|ingress": {"ip_rating"},
    r"weigh": {"weight_g"},
    r"\bsize\b|dimension|how big|footprint": {"dim_1_mm"},
    r"certif|en ?50155|\bce\b|\bfcc\b|mil-std": {"certifications"},
    r"\bvolt|\b\d+ ?v\b|dc input|power supply": {"input_voltage_min_v", "input_voltage_max_v"},
    r"power|watt|\bw\b|energy|consum": {"module_power_max_w", "system_max_power_w", "input_voltage_min_v",
                                        "power_without_dgpu_w"},
    r"lifecycle|end.of.life|\beol\b|discontinu": {"lifecycle_status"},
    r"bandwidth|gb/s": {"memory_bandwidth_gbps"},
    r"storage|nvme|emmc|\bssd\b|disk": {"onboard_storage_gb", "drive_bays_2_5in", "m2_slots"},
    r"wi-?fi|wireless|bluetooth|\b5g\b|\blte\b|cellular": {"wifi_bt", "cellular"},
    r"fanless|cooling|\bfan\b": {"cooling"},
    r"jetpack|\bsdk\b|software": {"sdk_support"},
    r"shock|vibration|rugged": {"shock_rating", "vibration_rating"},
    r"hdmi|displayport|display output|monitor": {"hdmi", "displayport"},
    r"\bm\.2\b|mini-?pcie|expansion|\bpcie\b": {"m2_slots", "mpcie_slots", "pcie_max_gen"},
}


def _product_keys(name: str) -> list[str]:
    """Ways a customer might name a product: the full name and its distinctive model token(s)."""
    keys = [name.lower()]
    keys += [t.lower() for t in re.findall(r"[A-Za-z]*\d[\w-]*", name) if len(t) >= 3 and not re.fullmatch(r"\d+gb", t.lower())]
    return keys


def products_mentioned(catalog, text: str) -> set[str]:
    low = text.lower()
    found = set()
    for pid, p in catalog.products.items():
        if any(re.search(r"(?<![\w-])" + re.escape(k) + r"(?![\w-])", low) for k in _product_keys(p.name)):
            found.add(pid)
    return found


def filter_followups(catalog, followups: list[str], answer: str) -> list[str]:
    """Keep only suggestions the catalog can actually answer for the products they're about."""
    focus = products_mentioned(catalog, answer) or set(catalog.products)
    # (product, attribute) pairs the answer already cited — asking about them again would be a repeat.
    cited = {(catalog.evidence[i].product_id, catalog.evidence[i].attribute_id)
             for i in re.findall(r"EV-[0-9A-Za-z]+", answer) if i in catalog.evidence}
    kept = []
    for q in followups:
        if re.search(r"price|cost|stock|deliver|lead time|ship", q, re.I):
            continue
        scope = products_mentioned(catalog, q) or focus
        topics = [attrs for pat, attrs in TOPICS.items() if re.search(pat, q, re.I)]
        if topics and not all(any(catalog.products[pid].facts.get(a) for pid in scope for a in attrs) for attrs in topics):
            continue
        if topics and not re.search(r"compar|\bvs\b|versus|what if|instead|other|else|alternative", q, re.I):
            available = {(pid, a) for attrs in topics for pid in scope for a in attrs if catalog.products[pid].facts.get(a)}
            if available and available <= cited:
                continue  # already answered with a cited value
        kept.append(q)
    return kept


def coverage_note(catalog) -> str:
    """Which specs the catalog actually holds per product type — so suggestions stay answerable."""
    by_cat: dict[str, set[str]] = {}
    for p in catalog.products.values():
        by_cat.setdefault(p.category or "Other", set()).update(a for a, evs in p.facts.items() if evs)
    skip = {"product_summary", "product_name", "product_category", "platform", "marketplace_listings",
            "partner_programs", "installed_module_product_id", "part_number"}
    lines = []
    extra_names = set()
    for cat, attrs in sorted(by_cat.items()):
        std = {a for a in attrs - skip if not a.startswith("extra:")}
        extra_names |= {catalog.dictionary.get(a, {}).get("Column name", a) for a in attrs if a.startswith("extra:")}
        names = sorted({catalog.dictionary.get(a, {}).get("Column name", a) for a in std})
        lines.append(f"- {cat}: " + "; ".join(names))
    if extra_names:
        shown = sorted(extra_names)[:60]
        lines.append("- Additional specs (as printed, no standard field; find with search_specs): " + "; ".join(shown)
                     + (" …" if len(extra_names) > 60 else ""))
    products = "\n".join(f"- {p.name}: {p.product_id}" for p in sorted(catalog.products.values(), key=lambda p: p.name))
    return ("\n## Products in the catalog (name: product ID for tool calls, never shown to the customer)\n"
            + products + "\n\n## What the catalog contains (generated from the workbook)\nOnly suggest follow-up questions about "
            "specs listed for the relevant product type:\n" + "\n".join(lines) + "\n")


def compact_history(history: list[dict] | None, budget: int = 14000) -> list[dict]:
    """Keep the whole conversation usable without growing the prompt forever.

    Every customer message is kept in full (requirements live there). The last 3 assistant answers are kept
    up to 1,500 characters; older answers are cut to 300 characters. If the total is still over budget, the
    oldest assistant answers are dropped first, then the oldest customer messages beyond the last 30.
    """
    msgs = [{"role": h["role"], "content": str(h["content"])} for h in (history or [])
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str)]
    a_idx = [i for i, m in enumerate(msgs) if m["role"] == "assistant"]
    recent = set(a_idx[-3:])
    for i in a_idx:
        limit = 1500 if i in recent else 300
        if len(msgs[i]["content"]) > limit:
            msgs[i]["content"] = msgs[i]["content"][:limit].rstrip() + " …[earlier answer shortened]"
    size = lambda: sum(len(m["content"]) for m in msgs)  # noqa: E731
    while size() > budget and any(m["role"] == "assistant" for m in msgs[:-6]):
        j = next(i for i, m in enumerate(msgs[:-6]) if m["role"] == "assistant")
        msgs.pop(j)
    users = [i for i, m in enumerate(msgs) if m["role"] == "user"]
    while size() > budget and len(users) > 30:
        msgs.pop(users[0])
        users = [i for i, m in enumerate(msgs) if m["role"] == "user"]
    return msgs


def log(msg: str) -> None:
    print(f"[trace {time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def provider() -> tuple[str, str] | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic", os.environ.get("TRACE_LLM_MODEL", "claude-sonnet-5-5")
    if shutil.which(os.environ.get("TRACE_CLAUDE_BIN", "claude")):
        return "claude-cli", os.environ.get("TRACE_LLM_MODEL", "sonnet")
    return None


class Assistant:
    def __init__(self, tools: Tools):
        self.tools = tools
        p = provider()
        if p is None:
            raise AssistantError("No AI provider: sign in with `claude auth login` or set ANTHROPIC_API_KEY.")
        self.provider, self.model = p
        self.prompt = PROMPT + coverage_note(tools.c)

    # ------------------------------------------------------------------------------------ public
    def ask(self, question: str, history: list[dict] | None = None, on_event=None) -> dict:
        t0 = time.time()
        emit = on_event or (lambda kind, data: None)
        history = compact_history(history)
        trace: list[dict] = []
        text = cite_range_ends(self._run(question, history, trace, emit), trace, self.tools.c.evidence)
        earlier = "\n".join(str(h.get("content", "")) for h in history if h.get("role") == "assistant")
        check = verify(split_followups(text)[0], trace, question, self.tools.c.evidence, earlier)
        if not check["passed"]:
            emit("status", "Double-checking the figures against the datasheets…")
            emit("reset", "")
            log(f"evidence check failed ({check}); asking for one revision")
            fix = ("Your previous answer failed the automatic evidence check: "
                   + json.dumps({k: v for k, v in check.items() if v and k not in ("passed", "numbers_checked", "citations")})
                   + ". Rewrite the full answer. Use only numbers from tool results, cite only evidence IDs the tools "
                     "returned, right after the value they support. Do not mention this check.")
            trace2: list[dict] = []
            text2 = self._run(fix, history + [{"role": "user", "content": question},
                                              {"role": "assistant", "content": text}], trace2, emit)
            trace += trace2
            text2 = cite_range_ends(text2, trace, self.tools.c.evidence)
            check2 = verify(split_followups(text2)[0], trace, question, self.tools.c.evidence, earlier)
            if check2["passed"] or sum(len(v) for v in check2.values() if isinstance(v,list)) < sum(len(v) for v in check.values() if isinstance(v,list)):
                text, check = text2, check2
        text, followups = split_followups(text)
        followups = filter_followups(self.tools.c, followups, text)[:3]
        record = next((t["result"] for t in reversed(trace)
                       if t["tool"] == "evaluate_requirements" and "records" in t["result"]), None)
        req_args = next((t["args"] for t in reversed(trace) if t["tool"] == "evaluate_requirements"), None)
        return {"answer": text, "followups": followups, "decision_record": record, "requirements": (req_args or {}).get("requirements"),
                "tools_used": [t["tool"] for t in trace], "check": check,
                "model": self.model, "seconds": round(time.time() - t0, 1)}

    # ------------------------------------------------------------------------------------ providers
    def _tool(self, name: str, args: dict, trace: list[dict]) -> dict:
        fn = getattr(self.tools, name, None)
        if fn is None or name not in {t["name"] for t in TOOL_SPECS}:
            out = {"error": f"unknown tool {name}"}
        else:
            try:
                out = self.tools.for_chat(name, fn(**(args or {})))
            except (TypeError, KeyError, ValueError) as e:
                out = {"error": f"bad arguments: {e}"}
        trace.append({"tool": name, "args": args, "result": out})
        return compact_for_model(name, out)

    def _run(self, question, history, trace, emit=lambda k, d: None) -> str:
        if self.provider == "anthropic":
            return self._anthropic(question, history, trace)
        return self._claude_cli(question, history, trace, emit)

    def _claude_cli(self, question, history, trace, emit=lambda k, d: None) -> str:
        mcp = {"mcpServers": {"trace": {"command": sys.executable, "args": ["-m", "agent.mcp_server"],
                                        "env": {"PYTHONPATH": str(ROOT),
                                                "TRACE_WORKBOOK": str(self.tools.c.path)}}}}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(mcp, f)
            mcp_path = f.name
        prompt = question
        if history:
            convo = "\n\n".join(f"{h['role'].upper()}: {h['content']}" for h in history)
            prompt = (f"Conversation so far (every customer message is included; older assistant answers are "
                      f"shortened):\n{convo}\n\nUSER (latest — answer this): {question}")
        cmd = [os.environ.get("TRACE_CLAUDE_BIN", "claude"), "-p", prompt, "--output-format", "stream-json",
               "--verbose", "--include-partial-messages", "--model", self.model,
               "--effort", os.environ.get("TRACE_EFFORT", "medium"), "--system-prompt", self.prompt, "--tools", "",
               "--mcp-config", mcp_path, "--strict-mcp-config", "--allowedTools", "mcp__trace",
               "--permission-mode", "dontAsk", "--no-session-persistence", "--setting-sources", ""]
        # Don't pass a parent Claude Code session's variables (host-managed auth) to the child.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK", "CLAUDECODE")) and k != "AI_AGENT"}
        t0 = time.time()
        final, calls, err_tail = None, [], ""
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                cwd=tempfile.gettempdir(), env=env, stdin=subprocess.DEVNULL)
        # A silent provider never reaches a deadline check inside the read loop.
        deadline = Timer(45, proc.kill)
        deadline.start()
        try:
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                typ = ev.get("type")
                if typ == "stream_event":
                    se = ev.get("event", {})
                    if se.get("type") == "message_start":
                        emit("reset", "")          # a new model turn starts: drop interim "let me check" text
                    elif se.get("type") == "content_block_delta" and se.get("delta", {}).get("type") == "text_delta":
                        emit("delta", se["delta"]["text"])
                elif typ == "system" and ev.get("mcp_servers"):
                    status = {m["name"]: m["status"] for m in ev["mcp_servers"]}
                    if status.get("trace") != "connected":
                        raise AssistantError(f"Catalog tools did not start ({status}).")
                elif typ == "assistant":
                    for c in ev.get("message", {}).get("content", []):
                        if c.get("type") == "tool_use":
                            name = c["name"].split("__")[-1]
                            calls.append((name, c.get("input") or {}))
                            emit("status", STATUS.get(name, "Checking the catalog…"))
                elif typ == "user":
                    emit("status", progress_note(ev))
                elif typ == "result":
                    if ev.get("is_error"):
                        msg = str(ev.get("result"))
                        if "auth" in msg.lower() or "login" in msg.lower():
                            raise AssistantError("Claude is signed out. Run `claude auth login` in a terminal.")
                        raise AssistantError(f"AI error: {msg[:200]}")
                    final = ev.get("result")
                    self.model = ",".join((ev.get("modelUsage") or {}).keys()) or self.model
            proc.wait(timeout=10)
            err_tail = (proc.stderr.read() or "")[-300:]
        finally:
            deadline.cancel()
            if proc.poll() is None:
                proc.kill()
            os.unlink(mcp_path)
        if final is None and time.time() - t0 >= 45:
            raise AssistantError("The AI took too long. Retry or use the local catalog guide.")
        if final is None:
            raise AssistantError(f"No answer from the AI (exit {proc.returncode}). {err_tail}")
        for name, args in calls:  # tools are deterministic: re-run locally for the full trace
            self._tool(name, args, trace)
        log(f"answered in {time.time() - t0:.1f}s, tools: {[c[0] for c in calls]}")
        return final.strip()

    def _anthropic(self, question, history, trace) -> str:
        tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                 for t in TOOL_SPECS]
        msgs = [{"role": h["role"], "content": h["content"]} for h in history] + [{"role": "user", "content": question}]
        for _ in range(MAX_STEPS):
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=json.dumps({"model": self.model, "max_tokens": 3000, "system": self.prompt, "tools": tools,
                                 "messages": msgs}).encode(),
                headers={"content-type": "application/json", "x-api-key": os.environ["ANTHROPIC_API_KEY"],
                         "anthropic-version": "2023-06-01"})
            try:
                with urllib.request.urlopen(req, timeout=45) as r:
                    resp = json.load(r)
            except (urllib.error.URLError, TimeoutError) as e:
                raise AssistantError(f"AI request failed: {e}")
            msgs.append({"role": "assistant", "content": resp["content"]})
            uses = [c for c in resp["content"] if c["type"] == "tool_use"]
            if not uses:
                return "".join(c.get("text", "") for c in resp["content"] if c["type"] == "text").strip()
            msgs.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": u["id"],
                 "content": json.dumps(self._tool(u["name"], u["input"], trace), default=str)} for u in uses]})
        raise AssistantError("The AI did not finish.")


# ---------------------------------------------------------------------------------------- check
UNIT_NUM = re.compile(r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?)\s*(?:(?:INT4|INT8|FP4|FP8|FP16|FP32)\s+)?"
                      r"(TOPS|TFLOPS|GFLOPS|GB/s|GB|W|V|°C|mm|GbE|Gbps|tokens/s)\b")
CITE = re.compile(r"\[((?:EV-[0-9A-Za-z]+)(?:\s*[,;]\s*EV-[0-9A-Za-z]+)*)\]")
# Takes every citation in a row: a range is often cited as "-20 to 65 °C [EV-min][EV-max]".
BEFORE_CITE = re.compile(r"(?<![A-Za-z\d.])(-?\d[\d,]*(?:\.\d+)?)\s*(?:(?:INT4|INT8|FP4|FP8|FP16|FP32)\s+)?"
                         r"(?:TOPS|TFLOPS|GFLOPS|GB/s|GB|W|V|°C|g|mm|GbE|Gbps)?\**\s*"
                         r"((?:\[EV-[0-9A-Za-z]+(?:\s*[,;]\s*EV-[0-9A-Za-z]+)*\]\s*)+)")
RANGE_TAIL = re.compile(r"(-?\d[\d,]*(?:\.\d+)?)\s*(?:TOPS|TFLOPS|GB/s|GB|W|V|°C|mm)?\s*(?:–|—|-|to|…)\s*$")


def _norm(s: str) -> str:
    s = s.replace("−", "-").replace(" ", " ").replace(" ", " ")
    return re.sub(r"(^|[\s(|:])[–—](?=\d)", r"\1-", s)


def _nums(s: str) -> set[str]:
    out = set()
    for m in re.finditer(r"-?\d[\d,]*(?:\.\d+)?", s):
        try:
            v = float(m.group(0).replace(",", ""))
        except ValueError:
            continue
        out.add(str(int(v)) if v.is_integer() else str(v))
    return out


# "AGX Orin 64GB", "Orin NX 16GB": a capacity glued to a capitalised name word is part of a product name.
NAME_NUM = re.compile(r"\b[A-Z][\w-]*\s+\d+GB$")


def progress_note(event: dict) -> str:
    """Status line once a lookup returns. The counts come from the tool result itself."""
    try:
        for block in event["message"]["content"]:
            content = block["content"]
            s = json.loads(content if isinstance(content, str) else content[0]["text"])["summary"]
            return f"Checked {s['evaluated']} products, ruled out {s['excluded']}. Writing your answer…"
    except (KeyError, TypeError, IndexError, ValueError):
        pass
    return "Writing your answer…"


def cite_range_ends(answer: str, trace: list[dict], evidence: dict) -> str:
    """When a range cites only one end ("-20 to 65 °C [EV-min]"), add the source of the other end.

    Adds a citation only if a tool returned that evidence this turn and it is the same product, mode, unit and
    min/max pair with exactly the stated value. Numbers are never changed; anything else is left for verify()."""
    returned = set(re.findall(r"EV-[0-9A-Za-z]+", json.dumps([t["result"] for t in trace], default=str)))
    out, end = [], 0
    for m in BEFORE_CITE.finditer(answer):
        tail = RANGE_TAIL.search(_norm(answer[max(0, m.start() - 30):m.start()]))
        refs = [evidence[i] for i in re.findall(r"EV-[0-9A-Za-z]+", m[2]) if i in evidence]
        if not tail or len(refs) != 1:
            continue
        ref, ends = refs[0], {float(x.replace(",", "")) for x in (_norm(m[1]), tail[1])}
        parts = ref.attribute_id.split("_")
        swap = {"min": "max", "max": "min"}
        if type(ref.value) not in (int, float) or not swap.keys() & set(parts) or float(ref.value) not in ends:
            continue
        other = "_".join(swap.get(x, x) for x in parts)
        pair = next((i for i in sorted(returned & evidence.keys()) if evidence[i].attribute_id == other
                     and (evidence[i].product_id, evidence[i].mode, evidence[i].unit)
                     == (ref.product_id, ref.mode, ref.unit)
                     and {float(ref.value), float(evidence[i].value)} == ends), None)
        if pair:
            at = m.start(2) + len(m[2].rstrip())
            out += [answer[end:at], f"[{pair}]"]
            end = at
    return "".join(out) + answer[end:]


def verify(answer: str, trace: list[dict], question: str, evidence: dict, earlier: str = "") -> dict:
    """Numbers with units must come from tool output, the question or an earlier (already checked) answer in
    this conversation; citations must be real evidence IDs returned this turn or shown earlier, and (for a
    number written right before them) carry that number."""
    answer = _norm(answer)
    seen = json.dumps([t["result"] for t in trace if not t["result"].get("error")], default=str)
    earlier = _norm(earlier or "")
    # Ignore arbitrary numbers in IDs, filenames, and failed tool messages.
    ids = set(re.findall(r"EV-[0-9A-Za-z]+",seen+" "+earlier)) & evidence.keys()
    quantities = {(float(evidence[i].value), evidence[i].unit) for i in ids
                  if type(evidence[i].value) in (int,float)}
    quantities.update((float(m[1].replace(",","")),m[2]) for m in UNIT_NUM.finditer(_norm(question)))
    for t in trace:
        r=t["result"]
        if t.get("tool")=="estimate_model_memory" and not r.get("error"):
            quantities.update((v,"GB") for v in r.get("weights_gb_by_precision",{}).values())
            for row in r.get("products",[]):
                quantities.update((v,"GB") for v in row.get("remaining_after_weights_gb",{}).values())
                quantities.update((v,"tokens/s") for v in (row.get("decode_ceiling_tokens_per_s") or {}).values())

    unsupported = []
    for m in UNIT_NUM.finditer(answer):
        if NAME_NUM.search(answer[max(0,m.start()-30):m.start()+len(m[1])+2]):
            continue
        val = float(m[1].replace(",",""))
        if (val,m[2]) not in quantities and not (m[2]=="GbE" and (val,"Gbps") in quantities):
            unsupported.append(m[0])
    cited = [i for g in CITE.findall(answer) for i in re.findall(r"EV-[0-9A-Za-z]+", g)]
    returned = set(re.findall(r"EV-[0-9A-Za-z]+", seen)) | {i for i in re.findall(r"EV-[0-9A-Za-z]+", earlier) if i in evidence}
    unknown = sorted({c for c in cited if c not in returned or c not in evidence}
                     | {m for m in re.findall(r"EV-[0-9A-Za-z]+", answer) if not re.fullmatch(r"EV-[0-9A-Za-z]{4,}", m)})
    mismatched = []
    for m in BEFORE_CITE.finditer(answer):
        has_unit = bool(re.search(r"\d\s*(?:(?:INT4|INT8|FP4|FP8|FP16|FP32)\s+)?(?:TOPS|TFLOPS|GFLOPS|GB/s|GB|W|V|°C|g|mm|GbE|Gbps)", m.group(0)))
        before = answer[max(0, m.start() - 25):m.start()]
        if NAME_NUM.search(answer[max(0, m.start() - 30):m.start() + len(m.group(1)) + 2]):
            continue
        # A bare number right after a capitalised word is part of a product name ("IGX Orin 700", "Jetson T4000").
        if not has_unit and re.search(r"\b[A-Z][\w-]*\s*$", before):
            continue
        wanted = [float(m.group(1).replace(",", ""))]
        tail = RANGE_TAIL.search(answer[max(0, m.start() - 30):m.start()])
        if tail:
            wanted.append(float(tail.group(1).replace(",", "")))
        refs = [evidence[i] for i in re.findall(r"EV-[0-9A-Za-z]+", m.group(2)) if i in evidence]
        unit_match = UNIT_NUM.match(m.group(0))
        unit = unit_match.group(2) if unit_match else None
        vals = [float(e.value) for e in refs if type(e.value) in (int,float) and
                (not unit or e.unit == unit or (unit=="GbE" and e.unit=="Gbps"))]
        if refs and (unit or vals) and any(all(abs(v - w) > 1e-9 for v in vals) for w in wanted):
            mismatched.append(m.group(0))
    # Counts have no unit in the workbook. Bind them to the interface, including
    # references that follow the noun rather than the number.
    counts = list(re.finditer(
        r"\b(\d+)\s+(PoE|powered Ethernet|GMSL|CAN)\s+(?:camera\s+)?(?:ports?|inputs?)\b"
        r"(?:\**\s*\[(EV-[a-z0-9]+)\])?", answer, re.I))
    for m in counts:
        attr = {"gmsl": "gmsl_camera_inputs", "can": "can_ports"}.get(m[2].lower(), "poe_ports")
        matches = {i for i in ids if evidence[i].attribute_id == attr and evidence[i].value == int(m[1])}
        if m[3] and m[3] not in matches:
            mismatched.append(m[0])
        elif not matches and m[0].lower() not in question.lower():
            unsupported.append(m[0])
    # Flag conflicting advice about whether an external switch is required.
    switch = r"(?:an? |the )?(?:external )?(?:poe )?switch"
    if (re.search(switch + r" (?:is )?(?:required|necessary|needed)\b", answer, re.I) and
            re.search(r"\bno " + switch + "|" + switch + r" (?:is )?(?:optional|unnecessary|not required|not needed)", answer, re.I)):
        mismatched.append("Conflicting external switch requirements")
    return {"numbers_checked": len(UNIT_NUM.findall(answer)) + len(counts), "citations": len(cited),
            "unsupported_numbers": unsupported, "unknown_citations": unknown, "citation_value_mismatches": mismatched,
            "passed": not (unsupported or unknown or mismatched)}
