"""Exercise the local demo in Chromium without using a model or credentials."""

import json
import shutil
from pathlib import Path
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from agent.catalog import Catalog
from agent.server import build_handler
from agent.tools import Tools


def check(page, base):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(5000)
    page.goto(base)
    find = page.locator
    # Feed a saved rail decision into the streaming chat, ensuring only the answer and follow-ups are shown.
    rail = json.loads(Path("agent/evaluations/results/demo/Q4.json").read_text())
    rail["answer"] += "\n\n" + "Check the cabinet temperature. " * 28 + "Final condition."
    rail.update(
        requirements=rail["plan"]["requirements"],
        followups=[],
        check=dict(passed=True, unsupported_numbers=[], unknown_citations=[], citation_value_mismatches=[]),
    )
    page.route("**/api/ask", lambda route: route.fulfill(body=json.dumps({"t": "final", "d": rail}) + "\n"))
    find("#q").fill(rail["question"])
    find("#q").press("Enter")
    expect(find(".fu").first).to_be_visible()
    expect(find(".answer details, canvas")).to_have_count(0)
    expect(find(".answer")).to_contain_text("Final condition.")
    expect(find(".record, .qualification, .rerun")).to_have_count(0)
    expect(page.get_by_text("Check requirements",exact=False)).to_have_count(0)
    expect(find(".answer")).to_contain_text("EAC-2100")
    find("#newchat").click()
    page.unroute("**/api/ask")
    assert not find('a[href="/guided"]').count()
    find(".pickstart").click()
    def choose(label):
        page.get_by_role("button", name=label, exact=True).last.click()
    choose("Robotics")
    choose("Prototype")
    find("#q").fill("draft budget")
    choose("Low power")
    expect(find(".answer").last).to_contain_text("Jetson Orin Nano Super Developer Kit")
    expect(find("#q")).to_have_value("draft budget")
    citation = find("button.cite").first
    citation.press("Enter")
    expect(find("#drawer .evcard")).to_be_visible()
    page.keyboard.press("Escape")
    expect(citation).to_be_focused()
    choose("View datasheet")
    expect(find("#drawer .evcard").first).to_be_visible()
    find("#dclose").click()
    choose("Compare options")
    expect(find(".answer table")).to_be_visible()
    expect(find(".choices [data-ev]")).to_have_count(2)
    find(".choices [data-ev]").last.click()
    expect(find("#dbody")).to_contain_text("IGX Thor")
    find("#dclose").click()
    choose("Change priority")
    choose("More memory")
    expect(find(".answer").last).to_contain_text("IGX Thor Developer Kit Mini")
    find("#newchat").click()
    page.set_viewport_size({"width": 320, "height": 568})
    find("#q").fill("I need a sealed waterproof outdoor robot")
    find("#q").press("Enter")
    choose("Production system")
    choose("Help me decide")
    expect(find(".answer").last).to_contain_text("Waterproof enclosure")
    choose("I use powered Ethernet cameras")
    expect(find(".answer").last).to_contain_text("No confirmed match")
    choose("Clear requirements")
    expect(find(".answer").last).to_contain_text("Tied")
    assert find(".tablewrap").last.evaluate("x => x.scrollWidth <= x.clientWidth")
    expect(find(".answer").last.locator("strong").first).to_be_in_viewport()
    find("#q").fill("I need four powered cameras. Is your pick still suitable?")
    find("#q").press("Enter")
    expect(find(".answer").last).to_contain_text("No confirmed match")
    page.set_viewport_size({"width": 1280, "height": 720})
    page.goto(base + "/guided")
    find(".launchers button").first.click()
    find(".hardware-choice").first.click()
    find(".browse-head").wait_for()
    find('[data-do^="product:"]').first.click()
    expect(find(".specs")).to_be_visible()
    expect(find("canvas")).to_have_count(0)
    find('[data-do="home"]:visible').first.click()
    find = page.locator

    def click(action):
        find(f'[data-do="{action}"]:visible').first.click()

    for i, answer in enumerate(
        ["157 TOPS", "higher plate temperature", "AIB-MN33-S1", "EAC-2100", "cannot confirm"]
    ):
        click(f"example:{i}")
        expect(find("h1.summary")).to_contain_text(answer)
        if i == 0:
            find(".source").first.click()
            expect(find("#drawer")).to_contain_text("datasheet.pdf · p. 1")
            link = find("#drawer a")
            if link.count():
                href = link.first.get_attribute("href")
                assert href.startswith("/source?id=") and href.endswith("#page=1")
                assert page.request.get(base + href).body().startswith(b"%PDF")
            click("close")
        if i == 2:
            expect(find(".counts")).to_contain_text("18 excluded")
            click("more")
            expect(find(".matrix th")).to_have_count(21)
        if i == 3:
            expect(find(".counts")).to_contain_text("3 to confirm")
            find('.criterion input[data-key="max_c"]').fill("70")
            expect(find("[data-do=export]")).to_be_disabled()
            expect(find("#matrix")).to_be_hidden()
            find("#criteria button[type=submit]").click()
            expect(find(".counts")).to_contain_text("19 excluded")
            with page.expect_download() as download:
                click("export")
            doc = download.value.path().read_text()
            assert "EAC-2100 — Excluded" in doc and "Ambient -20…70 °C" in doc
            assert "EAC-2100 leads" not in doc
        if i == 4:
            expect(find("#matrix")).to_have_count(0)
        click("home")
    click("catalog")
    find("#search").fill("900-23834-0080-000")
    expect(find(".products tbody tr")).to_have_count(1)
    click("compare")
    for n in range(2):
        find("input[data-id]").nth(n).check()
    click("runcompare")
    expect(find(".specs th")).to_have_count(3)
    click("filter")
    click("add")
    find("#add input").fill("8")
    find("#add button").click()
    expect(find(".matrix")).to_contain_text("Memory (GB) ≥ 8")
    for el in find(".criterion input[type=checkbox]").all():
        el.uncheck()
    find("#criteria button[type=submit]").click()
    expect(find("#validation")).to_contain_text("at least one")
    click("home")
    page.set_viewport_size({"width": 390, "height": 844})
    click("example:3")
    expect(find(".matrix")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    find(".matrix .cell").first.click()
    expect(find("#drawer blockquote").first).to_be_visible()
    click("close")
    find("#toggle").click()
    click("clear")
    expect(find("#recent")).to_have_text("No questions yet")
    assert not errors, errors


if __name__ == "__main__":
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), build_handler(Tools(Catalog()), Path("datasheets"), Path("output"))
    ) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=shutil.which("chromium") or shutil.which("google-chrome")
                )
                check(browser.new_page(reduced_motion="reduce"), f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
    print("Browser checks passed.")
