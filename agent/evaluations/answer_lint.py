"""Rule-based checks for assistant answers. No model calls: every rule is plain code, so a finding is
reproducible and the same answer always gets the same result.

Each rule returns findings {rule, severity, detail}. Severity:
  error    the customer could be misled or the answer breaks a hard rule (failed evidence check, price)
  warning  a quality problem worth fixing (too long, wrong opener, repeated point, jargon)
  info     worth a look, often fine (e.g. a single fact without a citation)

    from agent.evaluations.answer_lint import lint
    lint(question, result, previous_questions=[...], qtype=None, modules=[...])
"""
from __future__ import annotations

import re

# Word limits per question type, from the Format table in agent/assistant_prompt.md, with ~15% slack so
# only clear overruns are flagged.
LIMITS = {"fact": 46, "yesno": 58, "definition": 105, "comparison": 255, "shortlist": 230,
          "recommendation": 345, "sizing": 345, "gap": 175, "offtopic": 50, "greeting": 70, "meta": 230,
          "full": None, "summary": 300}
NO_TABLE = {"fact", "yesno", "definition", "offtopic", "greeting"}
NEEDS_NEXT_STEP = {"comparison", "recommendation", "gap"}
NO_NEXT_STEP = {"fact", "yesno", "definition", "offtopic", "greeting"}

CITES = re.compile(r"\s*\[(?:EV-[0-9A-Za-z]+(?:\s*[,;]\s*)?)+\]")
JARGON = re.compile(
    r"`?\b(?:[a-z]+_[a-z0-9_]+|evaluate_requirements|get_product_specs|search_specs|compare_products|"
    r"estimate_model_memory|catalog_overview|get_source_evidence|search_products)\b`?")
JARGON_WORDS = re.compile(r"\b(?:the catalog'?s field|field is empty|tool (?:call|result|returned)|evidence ID|"
                          r"additional_spec|attribute id|JSON)\b", re.I)
PRODUCT_ID = re.compile(r"\b(?:nvidia|vecow|neousys|aetina|seeed|ai-blox)-[a-z0-9-]{4,}\b")
MONEY = re.compile(r"(?:[$€£]\s?\d|\b\d[\d,.]*\s?(?:USD|EUR|dollars)\b)", re.I)
PRICE_WORDS = re.compile(r"\b(?:price|cost|stock|lead time|in stock|buy|discount|delivery)\b", re.I)


def classify(question: str) -> str:
    """Best-effort question type when a test case doesn't state one."""
    q = question.lower().strip()
    if re.fullmatch(r"(hi|hello|hey|thanks|thank you|ok|okay)[!. ]*", q):
        return "greeting"
    if re.search(r"\b(who are (you|u)|what can (you|u) do|how can (you|u) help)\b", q):
        return "meta"
    if re.search(r"\b(summari[sz]e|recap)\b", q):
        return "summary"
    if re.search(r"\b(list every|all products|full list|full table|every product)\b", q):
        return "full"
    if re.search(r"\b(\d+(\.\d+)?\s?b\b|llm|model fit|run (a|an)? ?\w+ ?(model|llm))", q):
        return "sizing"
    if re.search(r"\b(vs\.?|versus|compare|difference between)\b", q):
        return "comparison"
    if re.search(r"\b(recommend|what should i|which (one|product|system) should|best for|suggest)\b", q):
        return "recommendation"
    if re.search(r"\b(which|what) (products|systems|modules|kits)\b|\bshow me\b|\bfilter\b", q):
        return "shortlist"
    if re.search(r"\b(what is|what does|what are|explain|meaning of)\b", q) and not re.search(r"\b(the|its)\b.*\b(of|on|in) the\b", q):
        return "definition"
    if re.match(r"(does|do|is|are|can|has|have|will)\b", q):
        return "yesno"
    return "fact"


def _sentences(text: str) -> list[str]:
    prose = "\n".join(l for l in CITES.sub("", text).splitlines() if not l.lstrip().startswith("|"))  # table rows are alike by design
    plain = re.sub(r"[*_`#>-]", " ", prose)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", plain) if len(_words(s)) >= 8]


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower())) - {"the", "a", "an", "of", "and", "to", "is", "it", "in", "for", "on", "at"}


def lint(question: str, result: dict, previous_questions: list[str] | None = None,
         qtype: str | None = None, modules: list[str] | None = None) -> list[dict]:
    previous_questions = previous_questions or []
    qtype = qtype or classify(question)
    answer = result.get("answer") or ""
    plain = CITES.sub("", answer)
    words = len(plain.split())
    out = []

    def f(rule, severity, detail):
        out.append({"rule": rule, "severity": severity, "detail": detail})

    if not answer.strip():
        f("empty_answer", "error", "The answer is empty.")
        return out
    check = result.get("check") or {}
    if check and not check.get("passed", True):
        bad = (check.get("unsupported_numbers") or []) + (check.get("citation_value_mismatches") or []) + (check.get("unknown_citations") or [])
        f("evidence_check_failed", "error", f"Figures not matched to the datasheets: {', '.join(map(str, bad))[:200]}")
    if "<<FOLLOW" in answer:
        f("leaked_marker", "error", "The follow-up marker appears in the answer text.")
    quoted = {m.group(0) for m in MONEY.finditer(question)}          # repeating the user's own figure to refuse it is fine
    prices = [m.group(0) for m in MONEY.finditer(plain) if not any(m.group(0) in q for q in quoted)]
    if prices:
        f("price_in_answer", "error", f"Looks like a price: {prices[0]!r}")

    limit = LIMITS.get(qtype)
    if limit and words > limit:
        f("too_long", "warning", f"{words} words for a {qtype} question (guideline about {round(limit / 1.15)}).")
    if qtype in NO_TABLE and re.search(r"^\s*\|.*\|\s*$", answer, re.M):
        f("table_in_short_answer", "warning", f"A table in a {qtype} answer.")

    first = re.sub(r"^[\s*_#>]+", "", plain).lower()
    tf = re.compile(r"\btrue or false\b|\btrue/false\b|\bt/f\b", re.I)
    statement = not question.rstrip().endswith("?")
    asked_tf = tf.search(question) or (statement and any(tf.search(p) for p in previous_questions))
    if re.match(r"(true|false)\b", first) and not asked_tf:
        f("true_false_opener", "warning", "Opens with True/False although the question wasn't a statement to judge.")
    if qtype == "yesno" and not re.match(r"(yes|no|not stated|not listed|partly|it depends|unknown|true|false)\b", first):
        f("yesno_without_direct_answer", "warning", f"Yes/no question, but the answer starts: {first[:60]!r}")

    if JARGON.search(answer) or JARGON_WORDS.search(answer):
        m = JARGON.search(answer) or JARGON_WORDS.search(answer)
        f("internal_jargon", "warning", f"Internal name shown to the customer: {m.group(0)!r}")
    if PRODUCT_ID.search(plain):
        f("product_id_shown", "warning", f"Product ID shown: {PRODUCT_ID.search(plain).group(0)!r}")

    sents = _sentences(answer)
    for i, a in enumerate(sents):
        wa = _words(a)
        for b in sents[i + 1:]:
            wb = _words(b)
            if len(wa & wb) / len(wa | wb) >= 0.7:
                f("repeated_point", "warning", f"Says the same thing twice: {a[:70]!r} / {b[:70]!r}")
                break
        else:
            continue
        break

    has_next = re.search(r"\bnext step\b", plain, re.I)
    if qtype in NEEDS_NEXT_STEP and not has_next:
        f("missing_next_step", "info", f"No 'Next step' in a {qtype} answer.")
    if qtype in NO_NEXT_STEP and has_next:
        f("unneeded_next_step", "warning", f"'Next step' on a {qtype} answer.")

    if modules and qtype in {"recommendation", "shortlist", "sizing"}:
        # only modules put forward as an option (bold, or a table row label), not ones mentioned in passing
        named = [m for m in modules if re.search(r"\*\*[^*\n]*\b" + re.escape(m) + r"\b[^*\n]*\*\*|^\s*\|\s*\**" + re.escape(m) + r"\b",
                                                 CITES.sub("", answer), re.I | re.M)]
        if named and not re.search(r"carrier", plain, re.I):
            f("module_without_carrier_note", "warning", f"Recommends module(s) {', '.join(named[:3])} without saying a carrier board is needed.")

    fus = result.get("followups") or []
    if qtype not in {"greeting", "offtopic"} and len(fus) < 2:
        f("few_followups", "warning", f"Only {len(fus)} suggested question(s).")
    for x in fus:
        if PRICE_WORDS.search(x):
            f("unanswerable_followup", "warning", f"Suggests a question the catalog can't answer: {x!r}")
        if any(len(_words(x) & _words(p)) / max(1, len(_words(x) | _words(p))) >= 0.75 for p in previous_questions + [question]):
            f("repeated_followup", "info", f"Suggests a question already asked: {x!r}")
    if result.get("seconds") and result["seconds"] > 30:
        f("slow", "info", f"Took {result['seconds']} s.")
    return out
