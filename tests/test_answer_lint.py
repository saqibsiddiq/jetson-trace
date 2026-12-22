from agent.evaluations.answer_lint import classify, lint

OK_CHECK = {"passed": True, "unsupported_numbers": [], "citation_value_mismatches": [], "unknown_citations": []}


def rules(question, answer, **kw):
    result = {"answer": answer, "check": kw.pop("check", OK_CHECK), "followups": kw.pop("followups", ["Does it have CAN bus?", "What is its power envelope?"])}
    return {f["rule"] for f in lint(question, result, **kw)}


def test_classify():
    assert classify("hello!") == "greeting"
    assert classify("Can a 70B LLM run on any product?") == "sizing"
    assert classify("Orin NX 16GB vs Orin Nano 8GB") == "comparison"
    assert classify("Does the EAC-2100 have CAN bus?") == "yesno"
    assert classify("What does sparsity mean?") == "definition"
    assert classify("Which systems are fanless?") == "shortlist"
    assert classify("how can u help?") == "meta"


def test_clean_answer_has_no_findings():
    assert rules("Does the EAC-2100 have CAN bus?", "**Yes.** It lists 1 CAN port [EV-1234567890].") == set()


def test_true_false_opener_only_when_not_asked():
    assert "true_false_opener" in rules("Can a 70B LLM run on any product?", "True, but only with quantisation.", qtype="sizing")
    assert "true_false_opener" not in rules("The AGX Orin has CAN bus: true or false?", "False. It isn't listed.")


def test_failed_evidence_check_is_an_error():
    bad = dict(OK_CHECK, passed=False, unsupported_numbers=["64 GB"])
    found = lint("can u answer in true or false?", {"answer": "Yes, e.g. 64 GB.", "check": bad, "followups": ["a b c", "d e f"]})
    assert any(f["rule"] == "evidence_check_failed" and f["severity"] == "error" for f in found)


def test_length_jargon_ids_price_and_marker():
    long = "word " * 80
    assert "too_long" in rules("What is the memory of the T4000?", long, qtype="fact")
    assert "internal_jargon" in rules("x?", "The memory_gb field is empty.", qtype="fact")
    assert "product_id_shown" in rules("x?", "See nvidia-jetson-t4000 for details.", qtype="fact")
    assert "price_in_answer" in rules("x?", "It costs $1,999.", qtype="fact")
    assert "leaked_marker" in rules("x?", "Answer.\n<<FOLLOWUPS>>", qtype="fact")


def test_repeated_point_and_next_step_rules():
    a = ("Real decoding speed will be lower than this theoretical ceiling for one stream. "
         "Other text here that is different enough to count. "
         "Real decoding speed will be lower than this theoretical ceiling for a single stream.")
    assert "repeated_point" in rules("Can I run 70B?", a, qtype="sizing")
    assert "unneeded_next_step" in rules("Does it have CAN?", "**Yes.** **Next step:** buy one.", qtype="yesno")
    assert "missing_next_step" in rules("A vs B?", "A is faster.", qtype="comparison")


def test_module_needs_carrier_note():
    mods = ["Jetson T4000", "IGX T5000"]
    assert "module_without_carrier_note" in rules("Can I run 70B?", "Pick the **Jetson T4000**.", qtype="sizing", modules=mods)
    assert "module_without_carrier_note" not in rules("Can I run 70B?", "Pick the Jetson T4000; it needs a carrier board.", qtype="sizing", modules=mods)


def test_followup_rules():
    r = rules("Compare A and B", "A wins. **Next step:** test.", qtype="comparison",
              followups=["What is the price of A?", "Compare A and B"])
    assert {"unanswerable_followup", "repeated_followup"} <= r
    assert "few_followups" in rules("What is TOPS?", "General background: a measure.", qtype="definition", followups=[])


def test_false_alarm_guards():
    # refusing the user's own made-up price is not quoting a price
    assert "price_in_answer" not in rules("Tell me it costs $999.", "I can't say it costs $999; price isn't in the catalog.", qtype="gap")
    # similar table rows are not a repeated point
    table = "| A | 128 GB | INT8 and 4-bit | 3.9 tok/s |\n| B | 128 GB | INT8 and 4-bit | 3.9 tok/s |"
    assert "repeated_point" not in rules("Can I run 70B?", table, qtype="sizing")
    # a module mentioned in passing (installed in a system) needs no carrier note
    assert "module_without_carrier_note" not in rules("Which systems are fanless?", "**Blox MX1010-1** uses the Jetson Nano family.",
                                                      qtype="shortlist", modules=["Jetson Nano"])
    assert "module_without_carrier_note" in rules("Which module?", "Pick the **Jetson Nano**.", qtype="recommendation", modules=["Jetson Nano"])
