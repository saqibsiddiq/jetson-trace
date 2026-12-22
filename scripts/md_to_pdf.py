"""Render the sales pack to A4 with working links and fail on overflow."""

import re
import shutil
from pathlib import Path

import markdown
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/demo_pack/NVIDIA_Marketplace_Demo_Pack.md"

CSS = """
@page{size:A4;margin:0}
*{box-sizing:border-box}
body{margin:0;color:#1d2923;font:10.2pt/1.45 Arial,'Liberation Sans',Helvetica,sans-serif}
section{width:210mm;height:296.8mm;padding:15mm 17mm;position:relative;break-after:page}
section:last-child{break-after:auto}
header,footer{display:flex;justify-content:space-between;align-items:center;font-size:9pt;color:#53635a}
header{padding-bottom:4mm;border-bottom:1px solid #c6d3c6}
header b{font-size:14pt;color:#17231c}
header b:before{content:'///';font-style:italic;color:#5b901b;margin-right:8px}
footer{position:absolute;bottom:11mm;left:17mm;right:17mm;border-top:1px solid #c6d3c6;padding-top:3mm}
h1,h2,h3{line-height:1.2;margin:5mm 0 2.5mm;color:#13231b}
h1{font-size:26pt} h2{font-size:15pt} h3{font-size:12pt;line-height:1.33;border-top:1px solid #d2ddd3;padding-top:4mm;margin-top:4.5mm}
p,ol,ul{margin:2.1mm 0} ul,ol{padding-left:5mm} li{padding-left:1mm;margin:1.2mm 0}
a{color:#376809;font-weight:700;text-underline-offset:2px}
h3 a{text-decoration:none}
blockquote{background:#eff8de;border-left:3px solid #97ce44;margin:5mm 0;padding:2mm 5mm}
table{border-collapse:collapse;font:inherit;font-size:9.7pt;line-height:1.4;width:100%}
td,th{text-align:left;vertical-align:top;padding:2.1mm 2.7mm;border-bottom:1px solid #d6dfd8}
th{background:#223228;color:white;font-weight:700}
thead:has(th:first-child:empty){display:none}
td:first-child{font-weight:700;min-width:24mm}
section:nth-child(4) td:first-child{width:43mm}
section:nth-child(4) td:last-child{width:31mm}
img{display:block;width:100%;margin:4mm 0;border:1px solid #c6d3c6;border-radius:2mm}
em{font-size:9.1pt;color:#51675a;font-style:normal}
section:nth-child(3){font-size:10.2pt;line-height:1.42}
"""


def main():
    # Arial (or its same-width stand-in) embeds as TrueType. A variable web font becomes
    # Type 3 glyphs, which many PDF viewers draw blurred. Units stay with their number.
    text = re.sub(r"(?<=\d) (?=(?:°C|W|V|GB|TOPS|FPS)\b)", "\u00a0", SOURCE.read_text())
    pages = text.split("\n---\n")
    html = (
        "<!doctype html><meta charset=utf-8><title>NVIDIA Marketplace | Sales demo pack</title><style>"
        + CSS
        + "</style><body>"
    )
    for i, text in enumerate(pages, 1):
        html += f"""<section><header><b>Trace</b>Rapidflare &nbsp; / &nbsp; NVIDIA Marketplace</header>
        <article>{markdown.markdown(text, extensions=["tables"])}</article>
        <footer>Sales demo pack<span>0{i} &nbsp; / &nbsp; 0{len(pages)}</span></footer></section>"""
    html = html.replace('src="', f'src="{SOURCE.parent.as_uri()}/')
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=shutil.which("chromium") or shutil.which("google-chrome")
        )
        page = browser.new_page()
        page.goto(SOURCE.as_uri())
        page.set_content(html)
        page.emulate_media(media="print")
        page.evaluate("document.fonts.ready")
        page.wait_for_function("Array.from(document.images).every(i => i.complete)")
        if not page.evaluate("Array.from(document.images).every(i => i.naturalWidth)"):
            raise ValueError("An image in the pack did not load")
        gaps = page.evaluate(
            """Array.from(document.querySelectorAll('section'),s=>s.querySelector('footer').getBoundingClientRect().top-s.querySelector('article').getBoundingClientRect().bottom)"""
        )
        if min(gaps) < 8:
            raise ValueError(f"Content too tall. Footer clearance in pixels {gaps}")
        page.pdf(path=SOURCE.with_suffix(".pdf"), print_background=True, prefer_css_page_size=True)
        browser.close()


if __name__ == "__main__":
    main()
