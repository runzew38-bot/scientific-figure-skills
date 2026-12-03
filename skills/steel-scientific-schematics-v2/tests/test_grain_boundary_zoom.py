"""Independent geometry, SVG identity, clipping and migration regressions."""
import base64
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import sys
import unittest
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from geometry_engine import Affine
from grain_boundary_zoom import ZoomMapping, append_grain_boundary_zooms
from svg_document import matrix

SVG = "{http://www.w3.org/2000/svg}"


def layout():
    return dict(id="east", roi_origin=[10, 10], roi_width=10, roi_height=8, zoom_scale=3,
                zoom_viewport=[40, 12, 30, 24], crop_geometry="rect",
                label="3×", label_position=[40, 9])


def scene():
    root = ET.Element("svg", xmlns=SVG[1:-1], width="100", height="80", viewBox="0 0 100 80")
    source = ET.SubElement(root, "g", id="overview", fill="#222", stroke="none",
                           attrib={"data-source-scene-id": "cu", "data-source-revision": "r2"})
    # Crosses both ROI edges; no vertices are inside.
    ET.SubElement(source, "path", id="boundary", d="M0 14 C10 14 20 14 32 14",
                  stroke="blue", fill="none", attrib={"stroke-width": "0.8"})
    for key, x, y, radius, atom in (("p1", 15, 15, 0.45, "site.01"),
                                   ("p2", 9, 12, 2, "site.02"),
                                   ("p3", 9, 9, 1, "site.03"),
                                   ("p4", 30, 65, 2, "site.04"),
                                   ("p5", 19, 17, 0.45, "site.01")):
        ET.SubElement(source, "circle", id=key, cx=str(x), cy=str(y), r=str(radius),
                      fill="red", attrib={"data-atom-id": atom, "data-part": key,
                                          "data-image-offset": "1 0 0" if key == "p5" else "0 0 0"})
    return root, source


def build(root, source, *specs):
    return append_grain_boundary_zooms(root, source, specs, source_scene_id="cu", source_revision="r2")


def by_id(root, ident):
    return root.find(f".//*[@id='{ident}']")


class GeometryAndIdentity(unittest.TestCase):
    def assertPoint(self, got, expected):
        self.assertLess(math.dist(got, expected), 1e-10)

    def test_rotated_sheared_scaled_panel_forward_inverse(self):
        doc, mother = scene()
        spec = layout()
        # x_page=7−2y+.5x, y_page=−5+1.5x+.25y.
        values = [.5, 1.5, -2, .25, 7, -5]
        spec["panel_transform"] = values
        P = Affine(*values)
        mother.set("transform", matrix(P))
        result, = build(doc, mother, spec)
        m = ZoomMapping.from_spec(spec)
        for src in ((10, 10), (20, 18), (17.3, 12.9), (-55, 22)):
            q = 40 + 3 * (src[0] - 10), 12 + 3 * (src[1] - 10)
            expected = (7 + .5*q[0] - 2*q[1], -5 + 1.5*q[0] + .25*q[1])
            self.assertPoint(m.source_to_zoom_page.apply(src), expected)
            self.assertPoint(m.source_to_zoom_page.inverse().apply(expected), src)
            self.assertPoint(m.page_to_zoom_page.apply(P.apply(src)), expected)
            self.assertPoint(m.page_to_zoom_page.inverse().apply(expected), P.apply(src))
            self.assertPoint(Affine(*result["zoom_page_to_source"]).apply(expected), src)
        a, b = ((11, 10), (17, 15))
        self.assertAlmostEqual(math.dist(*map(m.source_to_zoom_page.apply, [a, b])),
                               3 * math.dist(*map(P.apply, [a, b])))
        self.assertEqual(by_id(doc, "zoom.east").get("transform"), matrix(P))
        for anchor, src, dst in zip(result["connector_anchors"], ((20, 10), (20, 18)),
                                    ((40, 12), (40, 36)), strict=True):
            self.assertPoint(anchor["source_page"], P.apply(src))
            self.assertPoint(anchor["viewport_page"], P.apply(dst))

    def test_actual_source_ids_partial_edge_and_corner(self):
        doc, mother = scene()
        ET.SubElement(mother, "circle", id="stroke-over", cx="8.5", cy="13.5", r="1",
                      stroke="black", attrib={"stroke-width": "1.6", "data-atom-id": "edge"})
        ET.SubElement(mother, "circle", id="turned", cx="6", cy="5", r="1.5",
                      transform="matrix(0,2,-1,0,14,0)", attrib={"data-atom-id": "transformed"})
        original = ET.tostring(mother)
        spec = layout()
        second = {**spec, "id": "north", "zoom_viewport": [71, 0, 30, 24]}
        results = build(doc, mother, spec, second)
        self.assertEqual(ET.tostring(mother), original)
        ids = [n.get("id") for n in doc.iter() if n.get("id")]
        self.assertEqual(len(ids), len(set(ids)))
        for spec, record in zip((spec, second), results, strict=True):
            prefix = "zoom." + spec["id"]
            self.assertEqual(record["intersecting_atom_ids"],
                             ["site.01", "site.02", "site.01", "edge", "transformed"])
            self.assertNotIn("p3", record["source_object_copies"])  # Bounding boxes overlap at the corner only.
            self.assertNotIn("p4", record["source_object_copies"])
            self.assertIn("boundary", record["source_object_copies"])
            self.assertEqual(by_id(doc, prefix + ".window").get("clip-path"), f"url(#{prefix}.clip)")
            self.assertEqual(by_id(doc, prefix + ".clip").get("clipPathUnits"), "userSpaceOnUse")
            geometry = by_id(doc, prefix + ".geometry")
            for clone in geometry:
                source_object = by_id(mother, clone.get("data-source-object-id"))
                self.assertIsNotNone(source_object)
                self.assertEqual(clone.tag, source_object.tag)
                for k, v in source_object.attrib.items():
                    if k not in ("id", "data-part"):
                        self.assertEqual(clone.get(k), v)
            self.assertEqual(by_id(doc, prefix + ".object.p5").get("data-image-offset"), "1 0 0")
            self.assertEqual(record["source_scene_id"], "cu")
            self.assertEqual(record["source_revision"], "r2")
            json.dumps(record, allow_nan=False)
        self.assertEqual(ET.fromstring(ET.tostring(doc)).tag, SVG + "svg")

    def test_annotations_can_be_edited_and_moved_without_changing_atom_geometry(self):
        doc, mother = scene()
        first = {**layout(), "frame_style": {"stroke": "#aabbcc"}, "leader_style": {"stroke-width": .6},
                 "label_style": {"font-size": 5}, "connector_anchors": [["bottom_left", "top_right"]]}
        second = {**first, "id": "plain", "annotation_layers": {"frames": False, "leaders": False, "labels": False}}
        build(doc, mother, first, second)
        self.assertEqual(by_id(doc, "zoom.east.roi-frame").get("stroke"), "#aabbcc")
        self.assertEqual(by_id(doc, "zoom.east.viewport-frame").tag, "rect")
        self.assertEqual(by_id(doc, "zoom.east.label").text, "3×")
        line = by_id(doc, "zoom.east.leader.1")
        self.assertEqual([float(line.get(v)) for v in ("x1", "y1", "x2", "y2")], [10, 18, 70, 12])
        self.assertEqual(line.get("stroke-width"), "0.6")
        for suffix in ("roi-frame", "viewport-frame", "label", "leader.1"):
            self.assertIsNone(by_id(doc, "zoom.plain." + suffix))
        self.assertIsNotNone(by_id(doc, "zoom.plain.object.p2"))
        # Rebuild after moving the ROI; leaders and disk selection follow the new geometry.
        doc, mother = scene()
        record, = build(doc, mother, {**first, "roi_origin": [26, 60]})
        self.assertEqual(record["intersecting_atom_ids"], ["site.04"])
        self.assertPoint(record["connector_anchors"][0]["source_page"], [26, 68])

    def test_native_paths_shapes_namespaces_and_paint(self):
        root = ET.Element(SVG + "svg")
        src = ET.SubElement(root, SVG + "g", id="src", opacity="0.8", stroke="black",
                            attrib={"stroke-width": ".3"})
        fixtures = {
            "polygon": {"points": "1,5 30,5 30,45"},
            "polyline": {"points": "1 12 30 12"},
            "ellipse": {"cx": "10", "cy": "10", "rx": "1.4", "ry": ".4"},
            "rect": {"width": "20", "height": "3"},
            "path": {"d": "M0 0 Q7 30 21 9 A4 2 35 0 1 33 4"},
            "line": {"x2": "24", "y2": "26"},
        }
        for k, attrs in fixtures.items():
            ET.SubElement(src, SVG + k, id=k, **attrs)
        result, = build(root, src, layout())
        group = by_id(root, "zoom.east.geometry")
        self.assertEqual(group.get("opacity"), "0.8")
        self.assertEqual(group.get("stroke-width"), ".3")
        for tag, attrs in fixtures.items():
            copy = by_id(root, result["source_object_copies"][tag])
            self.assertEqual(copy.tag, SVG + tag)
            for k, value in attrs.items():
                self.assertEqual(copy.get(k), value)

    def test_inherited_outline_and_editable_arrow_attachment(self):
        root, mother = scene()
        root.set("stroke", "#ffffff")
        root.set("stroke-width", "2")
        del mother.attrib["stroke"]
        ET.SubElement(mother, "circle", id="rim", cx="8.5", cy="15", r="1",
                      attrib={"data-atom-id": "rim-site"})
        ET.SubElement(mother, "polygon", id="arrow-tip", points="13,14 14,13 14,15",
                      attrib={"data-arrow-for": "boundary"})
        record, = build(root, mother, layout())
        self.assertIn("rim-site", record["intersecting_atom_ids"])
        self.assertEqual(by_id(root, "zoom.east.object.arrow-tip").get("data-arrow-for"),
                         "zoom.east.object.boundary")
        self.assertEqual(by_id(mother, "arrow-tip").get("data-arrow-for"), "boundary")

    def test_invalid_geometry_identity_anchors_and_collisions_leave_root_unchanged(self):
        for changes in ({"id": "east"}, {"id": "x y"}, {"roi_origin": [10, math.inf]},
                        {"roi_width": True}, {"roi_height": 0}, {"zoom_scale": -2},
                        {"zoom_viewport": [40, 12, 31, 24]}, {"crop_geometry": "ellipse"},
                        {"source_revision": "old"}, {"source_scene_id": "other"},
                        {"connector_anchors": [["top", "bottom_left"]]}, {"annotation_layers": {"labels": 1}},
                        {"panel_transform": [1, 2, 2, 4, 0, 0]}, {"panel_transform": [2, 0, 0, 2, 0, 0]},
                        {"foo": 8}, {"frame_style": {"transform": "rotate(3)"}},
                        {"roi_origin": [1e120, 0]}):
            doc, mother = scene()
            old = ET.tostring(doc)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                build(doc, mother, layout(), {**layout(), "id": "second", **changes})
            self.assertEqual(ET.tostring(doc), old)
        for bad_source in ({"id": "p1"}, {"r": "nan"}, {"transform": "matrix(0 0 0 0 0 0)"}):
            doc, mother = scene()
            by_id(mother, "p2").attrib.update(bad_source)
            with self.subTest(bad_source=bad_source), self.assertRaises(ValueError):
                build(doc, mother, layout())
        doc, mother = scene()
        mother.set("data-source-revision", "old")
        with self.assertRaisesRegex(ValueError, "identity"):
            build(doc, mother, layout())

    def test_v1_original_reconstructed_geometry_and_display_symbol_difference(self):
        legacy = ROOT.parent / "steel-scientific-schematics/examples/grain-boundary-zoom.svg"
        src = ET.parse(legacy).getroot()
        overview, detail = (by_id(src, key) for key in ("grain-context", "same-region-detail"))
        roi = by_id(src, "region-and-callouts").find(SVG + "rect")
        x, y, w, h = (float(roi.get(key)) for key in ("x", "y", "width", "height"))
        self.assertEqual((x, y, w, h), (33.3, 27.4, 16, 9.6))
        mapping = ZoomMapping.from_spec({**layout(), "roi_origin": [x, y], "roi_width": w, "roi_height": h,
                                         "zoom_scale": 3.75, "zoom_viewport": [98, 13, 60, 36]})
        old_atoms, new_atoms = (g.findall(SVG + "circle") for g in (overview, detail))
        self.assertEqual(len(old_atoms), 6)
        for old, new in zip(old_atoms, new_atoms, strict=True):
            xy = lambda circle: tuple(float(circle.get(k)) for k in ("cx", "cy"))
            self.assertPoint(mapping.local_zoom.apply(xy(old)), xy(new))
            self.assertAlmostEqual(float(new.get("r")) / float(old.get("r")), .82/.255)
            self.assertNotAlmostEqual(float(new.get("r")) / float(old.get("r")), mapping.zoom_scale)
            self.assertIsNone(old.get("id"))
            self.assertIsNone(new.get("id"))

        def points(poly):
            return [tuple(map(float, pair.split(","))) for pair in poly.get("points").split()]
        def grains(group):
            return [next(p for p in group.findall(SVG + "polygon") if p.get("fill") == color)
                    for color in ("#dce9e9", "#edf2ec")]
        old_sides, new_sides = grains(overview), grains(detail)
        a, b = sorted(set.intersection(*(set(points(poly)) for poly in old_sides)), key=lambda p: p[1])
        actual = sorted(set.intersection(*(set(points(poly)) for poly in new_sides)), key=lambda p: p[1])
        for edge_y, target in zip((y, y + h), actual, strict=True):
            ratio = (edge_y - a[1]) / (b[1] - a[1])
            old_edge = (a[0] + ratio * (b[0] - a[0]), edge_y)
            self.assertLess(math.dist(mapping.local_zoom.apply(old_edge), target), .00005)
        anchor_lines = by_id(src, "region-and-callouts").findall(SVG + "line")
        self.assertEqual([[float(n.get(k)) for k in ("x1", "y1", "x2", "y2")] for n in anchor_lines],
                         [[49.3, 27.4, 98, 13], [49.3, 37, 98, 49]])


class ZoomRasterTests(unittest.TestCase):
    def test_browser_clips_actual_painted_disks_and_crossing_curve(self):
        chrome = os.getenv("SFD_CHROME") or shutil.which("google-chrome") or shutil.which("chrome")
        chrome = chrome or str(Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe")
        if not importlib.util.find_spec("playwright") or not Path(chrome).is_file():
            self.skipTest("Requires installed Chrome and Playwright for the rendered crop control")
        from backend_adapters import chrome_session
        doc, mother = scene()
        spec = {**layout(), "annotation_layers": {"frames": False, "leaders": False, "labels": False}}
        build(doc, mother, spec)
        data = "data:image/svg+xml;base64," + base64.b64encode(ET.tostring(doc)).decode()
        # Same disk and crossing curved path: pixels just inside, then just outside the clip.
        with chrome_session() as (page, _):
            pixels = page.evaluate("""async (uri) => {
                const image = new Image(); image.src = uri; await image.decode();
                const canvas = document.createElement('canvas');
                canvas.width = 1000; canvas.height = 800;
                const ctx = canvas.getContext('2d'); ctx.drawImage(image, 0, 0, 1000, 800);
                return [[40.3,18],[39.7,18],[69.5,24],[70.5,24],[44,11.5]].map(([x,y]) =>
                    [...ctx.getImageData(Math.floor(10*x), Math.floor(10*y), 1, 1).data]);
            }""", data)
        self.assertEqual(pixels, [[255, 0, 0, 255], [0, 0, 0, 0], [0, 0, 255, 255],
                                  [0, 0, 0, 0], [0, 0, 0, 0]])


if __name__ == "__main__":
    unittest.main()
