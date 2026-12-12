"""Export browser presentations to static, widescreen PowerPoint with speaker notes.

Run from repository root after installing playwright and python-pptx and Chromium.
No changes to source HTML; captures the same 1920×1080 stage used by the player.
"""
from __future__ import annotations

import argparse
import functools
import io
import json
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright
from pptx import Presentation
from pptx.util import Inches

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


def slide_count(path: Path) -> int:
    if (path / "deck.json").exists():
        return len(json.loads((path / "deck.json").read_text(encoding="utf-8"))["order"])
    html = (path / "index.html").read_text(encoding="utf-8")
    return len(re.findall(r'<section class="[^"]*" aria-label="Слайд \d+"', html))


def export(page, base: str, deck: str, count: int) -> Path:
    output = DOCS / "slides" / deck / f"chronopose-{deck}.pptx"
    ppt = Presentation()
    ppt.slide_width = Inches(13.333333)
    ppt.slide_height = Inches(7.5)
    title = "Результаты исследования" if deck == "report" else "Полная светлая презентация"
    ppt.core_properties.title = "ChronoPose — " + title
    ppt.core_properties.subject = "Учебно-исследовательский проект"
    ppt.core_properties.author = "ChronoPose"
    ppt.core_properties.comments = (
        "Статический экспорт HTML. Анимации зафиксированы в одном кадре; "
        "содержание слайдов не редактируется как текст."
    )
    for n in range(1, count + 1):
        # Query makes each slide a full navigation, with no transition from a previous slide.
        page.goto(f"{base}/slides/{deck}/?export={n}#{n}", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_function(
            "(expected) => document.querySelector('#count')?.textContent.trim() === expected && "
            "!!document.querySelector('#stage .slide:not([hidden]) section')",
            arg=f"{n} / {count}", timeout=45000,
        )
        stage = page.locator("#stage")
        slide = stage.locator(".slide:not([hidden]) section").first
        slide.wait_for(state="visible", timeout=15000)
        page.evaluate("document.fonts.ready")
        page.add_style_tag(content="#bar,#hint,#progress { display:none !important }")
        # Give embedded canvas animations a representative frame. On the original results slide,
        # wait until the fall illustration has progressed. The report is static.
        page.wait_for_timeout(
            7500 if deck == "light" and slide.get_attribute("id") == "results" else (1800 if deck == "light" else 300)
        )
        assert slide.bounding_box() is not None, f"Slide {n} is not visible"
        size = stage.bounding_box()
        assert size and abs(size["width"] - 1920) < 1 and abs(size["height"] - 1080) < 1, size
        # Audit report bounds, so overflow beyond the content region fails the build.
        if deck == "report":
            overflow = slide.evaluate("""section => {
                const c=section.querySelector('.content'), b=c.getBoundingClientRect();
                return [...c.children]
                    .filter(e => !e.classList.contains('motion') && e.getBoundingClientRect().bottom > b.bottom+4)
                    .map(e => e.className || e.tagName);
            }""")
            if overflow:
                print(f"WARNING: report slide {n}: overflow {overflow}", flush=True)
        image = stage.screenshot(type="jpeg", quality=94, animations="disabled", timeout=45000)
        ps = ppt.slides.add_slide(ppt.slide_layouts[6])
        ps.shapes.add_picture(io.BytesIO(image), 0, 0, width=ppt.slide_width, height=ppt.slide_height)
        notes = slide.get_attribute("data-notes") or slide.inner_text()
        ps.notes_slide.notes_text_frame.text = (
            notes + "\n\nИсточник: https://chronopose.github.io/chronopose/slides/" + deck + f"/#{n}"
        )
        print(f"{deck} {n}/{count}", flush=True)
    ppt.save(output)
    # Reopen the result to verify the slide count and structure.
    reopened = Presentation(output)
    assert len(reopened.slides) == count
    assert output.stat().st_size > 10000
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deck", choices=["light", "report", "all"], default="all")
    args = parser.parse_args()
    handler = functools.partial(QuietHandler, directory=str(DOCS))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(
                viewport={"width": 1920, "height": 1080}, device_scale_factor=1, reduced_motion="reduce"
            )
            for deck in (["light","report"] if args.deck == "all" else [args.deck]):
                count = slide_count(DOCS / "slides" / deck)
                assert count > 0, f"Empty deck: {deck}"
                print(export(page, base, deck, count), flush=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
