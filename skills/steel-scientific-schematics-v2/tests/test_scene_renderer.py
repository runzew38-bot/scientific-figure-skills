"""Exercise editable SVG through the public renderer, using frozen and synthetic bundles."""
import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from test_audit_contracts import add_node, node
from test_schema_contracts import CASES, FULL, ROOT, fixture, style_reference
from scene_renderer import RenderError, render_svg, write_svg
from svg_document import SVG
from validate_bundle import validate_bundle

SYNTHETIC = "synthetic-renderer-test"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNQy5gCAAHaASPGiNkSAAAAAElFTkSuQmCC")


def render(bundle, **options):
    return ET.fromstring(render_svg(bundle, **options))


def by_id(root, key):
    result = root.find(f".//*[@id='{key}']")
    if result is None:
        raise AssertionError(f"missing SVG element {key}")
    return result


def reviewed(bundle):
    qa = bundle["qa"]
    qa.update(checked_revision=qa["revision"], unresolved_issues=[])
    qa["scientific"].update(status="pass", findings=["Synthetic test control"],
                            reviewed_by={"reviewer_type": "automated", "reviewed_at": "2026-01-01T00:00:00Z"})


@FULL
class RendererTests(unittest.TestCase):
    def setUp(self):
        self.b = fixture(SYNTHETIC)

    def test_document_namespace_dimensions_ids_and_reproducible_examples(self):
        for case in (*CASES, SYNTHETIC):
            with self.subTest(case=case):
                b = fixture(case)
                original = deepcopy(b)
                data = render_svg(b)
                self.assertEqual(data, render_svg(b))
                self.assertEqual(data, (ROOT / "examples" / case / "diagnostic.svg").read_bytes())
                self.assertEqual(b, original)
                svg = ET.fromstring(data)
                self.assertEqual(svg.tag, f"{{{SVG}}}svg")
                w, h = (b["scene"]["figure_canvas"][k] for k in ("width_mm", "height_mm"))
                self.assertEqual((svg.get("width"), svg.get("height"), svg.get("viewBox")),
                                 (f"{w}mm", f"{h}mm", f"0 0 {w} {h}"))
                ids = [e.get("id") for e in svg.iter() if "id" in e.attrib]
                self.assertEqual(len(ids), len(set(ids)))
                for panel in b["panels"]["panels"]:
                    key = panel["id"]
                    group = by_id(svg, "panel." + key)
                    self.assertEqual(group.get("clip-path"), f"url(#clip.{key})")
                    self.assertIsNotNone(by_id(svg, "clip." + key).find(f"{{{SVG}}}rect"))
                    self.assertEqual([g.get("data-layer") for g in group if "data-layer" in g.attrib],
                                     b["scene"]["layers"])
                    self.assertIn("DIAGNOSTIC PREVIEW", "".join(by_id(svg, "diagnostic." + key).itertext()))

    def test_panel_instances_follow_checked_state_through_merge(self):
        b = fixture(CASES[1])
        states = validate_bundle(b, return_states=True)
        svg = render(b)
        for key, nodes in states.items():
            group = by_id(svg, "panel." + key)
            actual = [el.get("data-node") for el in group.iter() if "data-node" in el.attrib]
            self.assertCountEqual(actual, nodes.keys())
            for name, record in nodes.items():
                tag = by_id(group, "node." + key + "." + name)
                self.assertEqual(tag.get("data-science"), " ".join(record["scientific_ids"]))
                self.assertIn(record["geometry"]["parameters"]["state"], "".join(tag.itertext()))
        self.assertIn("ahead", states["c"])
        self.assertNotIn("ahead", states["d"])
        self.assertIn("new_tip", states["d"])
        lineage = json.loads(by_id(svg, "panel.d").find(f"{{{SVG}}}metadata").text)
        self.assertEqual(lineage["evolution"], b["panels"]["panels"][-1]["evolution"])
        self.assertEqual([by_id(svg, "panel." + k).get("transform") for k in states],
                         ["matrix(0.9 0 0 0.9 4 4)", "matrix(0.9 0 0 0.9 85.5 4)",
                          "matrix(0.9 0 0 0.9 4 63)", "matrix(0.9 0 0 0.9 85.5 63)"])

    def test_modified_transform_keeps_paint_order_and_moves_endpoint(self):
        p = self.b["panels"]["panels"][0]
        p["inherit"].remove("left")
        changed = deepcopy(node(self.b, "left"))
        changed["transform"]["translate"][0] += 5
        p["modify"].append(changed)
        svg = render(self.b)
        self.assertEqual([n.get("data-node") for n in by_id(svg, "layer.a.shapes")], ["left", "right"])
        self.assertTrue(by_id(svg, "node.a.edge").get("d").startswith("M30 30 "))

    def test_split_emits_children_and_retires_parent(self):
        b = fixture(CASES[0])
        model = b["mechanism"]
        panel = b["panels"]["panels"][0]
        panel["inherit"].remove("dc")
        panel["remove"] = ["dc"]
        children = ["child_left", "child_right"]
        for key in children:
            model["objects"][key] = deepcopy(model["objects"]["dc"])
            model["relations"][key] = dict(model["relations"]["slip"], subject="dc", object=key,
                                            predicate="splits_into", relation_type="split")
            panel["add"].append(dict(node(b, "dc"), id=key, scientific_ids=[key]))
        panel["event"]["relation_ids"].extend(children)
        panel["evolution"] = [{"type": "split", "from": ["dc"], "into": children, "relation_ids": children}]
        group = by_id(render(b), "panel.a")
        self.assertIsNone(group.find(".//*[@data-node='dc']"))
        for key in children:
            self.assertEqual(by_id(group, "node.a." + key).get("data-science"), key)

    def test_styles_preserve_physical_points_across_viewports(self):
        b = fixture(CASES[1])
        g = by_id(render(b), "node.a.gb")
        self.assertAlmostEqual(float(g.get("stroke-width")) * .9, .8 * 25.4 / 72)

    def test_synthetic_contains_only_local_references(self):
        svg = render(self.b)
        ids = {el.get("id") for el in svg.iter()}
        for el in svg.iter():
            self.assertNotIn(el.tag, (f"{{{SVG}}}script", f"{{{SVG}}}foreignObject"))
            for name, value in el.attrib.items():
                self.assertFalse(name.lower().startswith("on"))
                if value.startswith("url("):
                    self.assertTrue(value.startswith("url(#") and value.endswith(")"))
                    self.assertIn(value[5:-1], ids)

    def test_path_and_text_are_separately_editable_after_reopening(self):
        svg = render(self.b)
        path = by_id(svg, "node.a.left")
        self.assertEqual(path.tag, f"{{{SVG}}}path")
        self.assertEqual(path.get("d"), node(self.b, "left")["geometry"]["svg_path"])
        self.assertEqual(path.get("transform"), "matrix(0 1.25 -1 0 19 30)")
        self.assertEqual(path.get("data-hierarchy"), "primary")
        by_id(svg, "node.a.heading").text = "修订 κ"
        path.set("d", "M1 1L5 5")
        opened = ET.fromstring(ET.tostring(svg))
        self.assertEqual(by_id(opened, "node.a.heading").text, "修订 κ")
        self.assertEqual(by_id(opened, "node.a.left").get("d"), "M1 1L5 5")
        self.assertEqual(by_id(opened, "node.a.right").get("d"), node(self.b, "right")["geometry"]["svg_path"])

    def test_text_origin_alignment_escape_unicode_and_transform(self):
        n = node(self.b, "heading")
        n["text"]["content"] = '<g title="α">κ & Δ\r中文</g>'
        n["anchors"]["origin"] = [12, 9]
        n["transform"]["translate"] = [3, 5]
        for align in ("start", "middle", "end"):
            n["text"]["align"] = align
            t = by_id(render(self.b), "node.a.heading")
            self.assertEqual((t.get("x"), t.get("y"), t.get("text-anchor")), ("12", "9", align))
            self.assertEqual(t.get("transform"), "matrix(1 0 0 1 3 5)")
            self.assertEqual(t.get("font-family"), "Microsoft YaHei")
            self.assertAlmostEqual(float(t.get("font-size")), 12 * 25.4 / 72)
            self.assertEqual(t.text, n["text"]["content"])
            self.assertEqual(len(t), 0)
        n["anchors"] = {"other": [1, 2]}
        with self.assertRaisesRegex(RenderError, r"\(heading\).*origin"):
            render(self.b)

    def test_all_routes_use_real_transformed_endpoints(self):
        edge = node(self.b, "edge")["connector"]
        for routing, expected in [
            ({"type": "straight"}, "M25 30 L59 30"),
            ({"type": "polyline", "waypoints": [[41, 20]]}, "M25 30 L41 20 L59 30"),
            ({"type": "orthogonal", "waypoints": [[25, 15], [59, 15]]}, "M25 30 L25 15 L59 15 L59 30"),
            ({"type": "cubic_bezier", "control_points": [[32, 13], [51, 14]]}, "M25 30 C32 13 51 14 59 30"),
        ]:
            with self.subTest(route=routing["type"]):
                edge["routing"] = routing
                path = by_id(render(self.b), "node.a.edge")
                self.assertEqual((path.get("d"), path.get("data-relation")), (expected, "link"))

    def test_arrow_forms_and_merge_direction(self):
        edge = node(self.b, "edge")["connector"]
        relation = self.b["mechanism"]["relations"]["link"]
        edge["line_semantics"] = relation["relation_type"] = "interaction"
        for arrow in ("none", "open", "filled", "both"):
            edge["arrow"] = arrow
            svg = render(self.b)
            n = by_id(svg, "node.a.edge")
            self.assertEqual("marker-start" in n.attrib, arrow == "both")
            self.assertEqual("marker-end" in n.attrib, arrow != "none")
            if arrow != "none":
                marker = by_id(svg, "marker.a.edge")
                self.assertEqual(n.get("marker-end"), "url(#marker.a.edge)")
                self.assertEqual(marker[0].get("fill"), "none" if arrow == "open" else n.get("stroke"))
        edge["line_semantics"] = relation["relation_type"] = "merge"
        with self.assertRaisesRegex(ValueError, "arrow"):
            render(self.b)
        edge["arrow"] = "none"
        self.b["mechanism"]["relations"]["layout"] = dict(relation, relation_type="spatial")
        self.b["panels"]["panels"][0]["event"]["relation_ids"] = ["layout"]
        self.assertIsNone(by_id(render(self.b), "node.a.edge").get("marker-end"))

    def test_line_tokens_width_patterns_and_unknown_tokens(self):
        n = node(self.b, "left")
        for pattern in ("solid", "dashed", "dotted"):
            self.b["visual"]["lines"]["strong"]["pattern"] = pattern
            path = by_id(render(self.b), "node.a.left")
            self.assertEqual(path.get("fill"), "none")
            self.assertEqual(path.get("stroke"), "#486B83")
            width = 1.5 * 25.4 / 72
            self.assertAlmostEqual(float(path.get("stroke-width")), width)
            self.assertEqual("stroke-dasharray" in path.attrib, pattern != "solid")
            if pattern == "dotted":
                self.assertEqual(path.get("stroke-linecap"), "round")
        for field in ("stroke", "fill", "line"):
            with self.subTest(field=field), patch.dict(n["style"], {field: "missing"}):
                with self.assertRaisesRegex(ValueError, "left.style"):
                    render(self.b)

    def test_component_exact_version_dtype_anchors_and_diagnostic_only(self):
        b = fixture(CASES[0])
        n = node(b, "db")
        reg, = b["scene"]["component_registry"]
        reg["default_anchors"]["origin"] = [5, 2]
        n["anchors"] = {}
        group = by_id(render(b), "node.a.db")
        self.assertEqual(group.get("data-placeholder"), "non-scientific")
        self.assertEqual(group[0].get("transform"), "translate(5 2)")
        self.assertIn("geometry", group.get("data-local-editable"))
        n["anchors"]["origin"] = [3, 1]
        self.assertEqual(by_id(render(b), "node.a.db")[0].get("transform"), "translate(3 1)")
        with self.assertRaisesRegex(RenderError, "placeholder"):
            render(b, mode="publication")
        reg["component_version"] = "symbol-2"
        for obj in b["scene"]["objects"]:
            if obj["node_type"] == "component":
                obj["geometry"]["component_version"] = "symbol-2"
        with self.assertRaisesRegex(RenderError, "unregistered.*symbol-2"):
            render(b)

    def test_component_parameter_schema_is_checked_first(self):
        from jsonschema.exceptions import ValidationError
        b = fixture(CASES[0])
        node(b, "db")["geometry"]["parameters"]["state"] = 123
        with self.assertRaises(ValidationError):
            render(b)

    def test_publication_scientific_review_evidence_and_rejection(self):
        with self.assertRaisesRegex(RenderError, "scientific review"):
            render(self.b, mode="publication")
        reviewed(self.b)
        svg = render(self.b, mode="publication")
        self.assertEqual(svg.get("data-mode"), "publication")
        self.assertNotIn("DIAGNOSTIC PREVIEW", "".join(svg.itertext()))
        obj = self.b["mechanism"]["objects"]["left"]
        obj["evidence"] = {"status": "unknown", "source_ids": []}
        with self.assertRaisesRegex(RenderError, "evidence for objects.left"):
            render(self.b, mode="publication")

    def test_both_modes_validate_before_rendering_and_write_atomically(self):
        node(self.b, "left")["geometry"]["svg_path"] = "M0?"
        for mode in ("diagnostic", "publication"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, r"left.*svg_path"):
                render(self.b, mode=mode)
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "before.svg"
            out.write_bytes(b"old")
            with self.assertRaises(ValueError):
                write_svg(self.b, out)
            self.assertEqual(out.read_bytes(), b"old")
            self.assertEqual(list(Path(tmp).iterdir()), [out])

    def test_illegal_xml_refused_and_font_not_interpreted_as_css(self):
        node(self.b, "heading")["text"]["content"] = "x\0y"
        with self.assertRaisesRegex(RenderError, "invalid XML"):
            render(self.b)
        node(self.b, "heading")["text"].update(content="test", font_family="url(https://invalid.test/font)")
        with self.assertRaisesRegex(RenderError, "font family"):
            render(self.b)


@FULL
class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "assets"
        self.root.mkdir()
        (self.root / "sample.png").write_bytes(PNG)
        self.b = fixture(SYNTHETIC)
        self.n = deepcopy(node(self.b, "heading"))
        self.n.pop("text")
        self.image = dict(path="sample.png", sha256=hashlib.sha256(PNG).hexdigest(),
                          origin="provided", role="decorative_texture", width_mm=7, height_mm=4)
        self.n.update(id="sample", image=self.image, node_type="image", editable=["image", "transform"])
        add_node(self.b, self.n)

    def draw(self, **overrides):
        grant = {k: self.image[k] for k in ("path", "sha256", "origin", "role")}
        grant.update(overrides)
        return render(self.b, asset_root=self.root, asset_grants=[grant])

    def test_image_embedded_as_independent_authorized_object(self):
        el = by_id(self.draw(), "node.a.sample")
        self.assertEqual(el.tag, f"{{{SVG}}}image")
        self.assertEqual((el.get("width"), el.get("height")), ("7", "4"))
        self.assertEqual(el.get("href"), "data:image/png;base64," + base64.b64encode(PNG).decode())
        with self.assertRaisesRegex(RenderError, "no asset grant"):
            render(self.b, asset_root=self.root)

    def test_sha256_type_and_external_resource_rejected(self):
        self.image["sha256"] = "a" * 64
        with self.assertRaisesRegex(RenderError, "SHA-256"):
            self.draw()
        raster = self.root / "sample.png"
        raster.write_bytes(b"<svg/>")
        self.image["sha256"] = hashlib.sha256(raster.read_bytes()).hexdigest()
        with self.assertRaisesRegex(RenderError, "PNG or JPEG"):
            self.draw()
        for path in ("../sample.png", "/sample.png", "https://example.org/sample.png", "file:///sample.png"):
            self.image["path"] = path
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "relative path"):
                self.draw()

    def test_link_cannot_escape_trusted_root(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "sample.png").write_bytes(PNG)
        link = self.root / "link"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.image["path"] = "link/sample.png"
        with self.assertRaisesRegex(RenderError, "link or reparse point"):
            self.draw()

    def test_reference_permission_and_same_asset_identity(self):
        ref = style_reference()
        self.b["visual"]["style_references"] = [ref]
        self.image["origin"] = "reference"
        self.n["reference_id"] = ref["reference_id"]
        with self.assertRaisesRegex(ValueError, "not cleared"):
            self.draw(reference_id=ref["reference_id"])
        ref.update(use="asset_use", permission="asset_use_permitted", purposes=[], features=[])
        with self.assertRaisesRegex(RenderError, "no asset grant"):
            self.draw()
        self.assertIsNotNone(by_id(self.draw(reference_id=ref["reference_id"]), "node.a.sample"))

    def test_ai_image_cannot_become_scientific_evidence(self):
        from jsonschema.exceptions import ValidationError
        self.image.update(origin="ai_generated", role="non_scientific_background")
        with self.assertRaisesRegex(ValueError, "AI asset forbidden"):
            self.draw()
        self.b["visual"]["ai_assets"]["allowed"] = ["non_scientific_background"]
        self.assertIsNotNone(by_id(self.draw(), "node.a.sample"))
        self.image["role"] = "scientific_content"
        self.n.update(semantic_role="scientific", scientific_ids=["left"])
        with self.assertRaises(ValidationError):
            self.draw()
