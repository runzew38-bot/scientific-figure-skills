"""Regression controls for panel-space connectors and browser-measured text bounds."""
import base64
from copy import deepcopy
import os
from pathlib import Path
import shutil
import unittest

from test_audit_contracts import node
from test_scene_renderer import by_id, render, SYNTHETIC
from test_schema_contracts import CASES, FULL, fixture
from scene_renderer import render_svg
from svg_path import parse_path
from text_bounds import preflight_text_bounds


def two_panels():
    bundle = fixture(SYNTHETIC)
    visual = bundle["visual"]
    visual["composition"].update(columns=2, placement={
        key: {"row": 1, "column": col, "viewport": dict(x_mm=x, y_mm=4, width_mm=42.5, height_mm=30)}
        for col, (key, x) in enumerate([("a", 4), ("b", 51.5)], 1)})
    visual["reading_direction"] = "left_to_right"
    bundle["scene"]["figure_canvas"] = {"width_mm": 98, "height_mm": 38}
    first, = bundle["panels"]["panels"]
    second = deepcopy(first)
    second.update(id="b", parent="a")
    second["inherit"].remove("left")
    changed = deepcopy(node(bundle, "left"))
    changed["transform"].update(translate=[24, 34], rotate_deg=90, scale=[2, .5], pivot=[1, 2])
    second["modify"].append(changed)
    bundle["panels"]["panels"].append(second)
    return bundle


@FULL
class ConnectorCoordinatesTests(unittest.TestCase):
    def check_transform(self, field, value, expected):
        from jsonschema.exceptions import ValidationError
        bundle = fixture(SYNTHETIC)
        source = node(bundle, "left")
        source["anchors"]["edge"] = [2, 3]
        source["transform"].update(translate=[20, 20], rotate_deg=0, scale=[1, 1])
        source["transform"][field] = value
        edge = by_id(render(bundle), "node.a.edge")
        self.assertIsNone(edge.get("transform"))
        move, cubic = parse_path(edge.get("d"))
        self.assertEqual(move.end, expected)
        self.assertEqual(cubic.args, (34, 18, 50, 18, 59, 30))
        self.assertEqual((edge.get("data-relation"), edge.get("marker-end"), edge.get("marker-start")),
                         ("link", "url(#marker.a.edge)", None))
        node(bundle, "edge")["transform"][field] = value
        with self.assertRaises(ValidationError):
            render_svg(bundle)

    def test_translation(self):
        self.check_transform("translate", [23, 26], (25, 29))

    def test_rotation(self):
        self.check_transform("rotate_deg", 90, (17, 22))

    def test_nonuniform_scale(self):
        self.check_transform("scale", [2, 3], (24, 29))

    def test_panel_waypoints_are_independent_of_endpoint_transform(self):
        b = two_panels()
        edge = node(b, "edge")["connector"]
        edge["routing"] = {"type": "polyline", "waypoints": [[38, 19], [46, 27]]}
        root = render(b)
        for panel, start in [("a", (25, 30)), ("b", (29, 34))]:
            path = by_id(root, "node." + panel + ".edge")
            self.assertEqual([seg.end for seg in parse_path(path.get("d"))],
                             [start, (38, 19), (46, 27), (59, 30)])


class UnmeasuredTextTests(unittest.TestCase):
    def test_no_engine_reports_need_for_measurement(self):
        result = preflight_text_bounds()
        self.assertEqual(result["status"], "requires_measurement")
        self.assertEqual(result["items"], [])


@FULL
class ChromeCoordinatesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ModuleNotFoundError:
            raise unittest.SkipTest("Browser measurements require installed Playwright")
        binary = os.getenv("SFD_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
        if not binary:
            binary = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe"
        if not Path(binary).is_file():
            raise unittest.SkipTest("Browser measurements require an existing Chrome binary (SFD_CHROME)")
        driver = sync_playwright().start()
        cls.addClassCleanup(driver.stop)
        browser = driver.chromium.launch(executable_path=str(binary))
        cls.addClassCleanup(browser.close)
        cls.page = browser.new_page()

    def open_bundle(self, bundle):
        data = base64.b64encode(render_svg(bundle)).decode("ascii")
        self.page.goto("data:image/svg+xml;base64," + data)

    def test_cubic_controls_and_live_endpoints_under_two_viewports(self):
        self.open_bundle(two_panels())
        for panel, expected in [
            ("a", [(16.5, 19), (21, 13), (29, 13), (33.5, 19)]),
            ("b", [(66, 21), (68.5, 13), (76.5, 13), (81, 19)]),
        ]:
            edge = self.page.locator(f'[id="node.{panel}.edge"]')
            _, cubic = parse_path(edge.get_attribute("d"))
            self.assertEqual(cubic.command, "C")
            corners = edge.evaluate("""(path, handles) => {
                const figure = document.documentElement.getScreenCTM().inverse().multiply(path.getScreenCTM());
                const points = [path.getPointAtLength(0), new DOMPoint(...handles[0]),
                                new DOMPoint(...handles[1]), path.getPointAtLength(path.getTotalLength())];
                return points.map(p => {const q = p.matrixTransform(figure); return [q.x, q.y]});
            }""", [cubic.args[:2], cubic.args[2:4]])
            for point, target in zip(corners, expected):
                for got, want in zip(point, target):
                    self.assertAlmostEqual(got, want, places=5)
            self.assertEqual(edge.get_attribute("data-start"), "left.edge")
            self.assertEqual(edge.get_attribute("data-end"), "right.edge")

    def test_mb_bounds_with_font_and_size_changes(self):
        bundle = fixture(CASES[0])
        label = node(bundle, "label_mb")
        for family, size in [("Arial", 8), ("Arial", 16), ("Times New Roman", 12), ("Microsoft YaHei", 16)]:
            with self.subTest(font=family, size=size):
                label["text"].update(font_family=family, size_pt=size)
                self.open_bundle(bundle)
                result = preflight_text_bounds(self.page)
                item, = (i for i in result["items"] if i["node"] == "label_mb")
                self.assertEqual(item["status"], "inside")
                self.assertEqual(item["viewport"], [0, 0, 85, 60])
                self.assertGreater(item["bounds"][1], 0)
                self.assertEqual(self.page.locator('text[data-node="label_mb"]').text_content(), "MB")

    def test_old_baseline_and_oversize_are_measured_as_overflow(self):
        b = fixture(CASES[0])
        label = node(b, "label_mb")
        for anchor, size in [([0, 0], 8), ([2, 8], 72), ([64, 8], 12), ([2, 60], 12)]:
            with self.subTest(anchor=anchor, size=size):
                label["anchors"]["origin"] = anchor
                label["text"]["size_pt"] = size
                self.open_bundle(b)
                result = preflight_text_bounds(self.page)
                item, = (i for i in result["items"] if i["node"] == "label_mb")
                self.assertEqual(item["status"], "overflow")
                self.assertEqual(result["status"], "overflow")

    def test_rotated_scaled_text_in_offset_panel_uses_full_box(self):
        b = two_panels()
        label = node(b, "heading")
        label["anchors"]["origin"] = [0, 0]
        label["transform"].update(translate=[40, 3], rotate_deg=-90, scale=[2, 1])
        self.open_bundle(b)
        labels = [i for i in preflight_text_bounds(self.page)["items"] if i["node"] == "heading"]
        self.assertEqual([i["panel"] for i in labels], ["a", "b"])
        for item in labels:
            self.assertEqual(item["status"], "overflow")
            self.assertLess(item["bounds"][1], 0)
        for a, b in zip(labels[0]["bounds"], labels[1]["bounds"]):
            self.assertAlmostEqual(a, b, places=5)

    def test_stroked_text_needs_painted_bounds(self):
        b = fixture(SYNTHETIC)
        node(b, "heading")["style"].update(stroke="ink", line="fine")
        self.open_bundle(b)
        result = preflight_text_bounds(self.page)
        self.assertEqual(result["status"], "requires_measurement")
        self.assertIn("stroke", next(i["reason"] for i in result["items"] if i["node"] == "heading"))
