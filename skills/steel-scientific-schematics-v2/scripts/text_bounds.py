"""Check panel text in the currently open standalone renderer SVG.

Pass a synchronous Playwright Page for live font metrics. This module does not
open files, launch a browser, change the page or estimate glyph dimensions.
"""
from pathlib import Path


def preflight_text_bounds(page=None):
    if page is None:
        return {"status": "requires_measurement", "reason": "Open the SVG in a browser to measure text.",
                "items": []}
    source = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    return page.evaluate(source)
