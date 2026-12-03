from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from test_schema_contracts import CASES, FULL, ROOT, fixture
from engine_comparison import probes
from refinement_manifest import refinement_manifest
from scene_renderer import render_svg, write_svg
from svg_document import explicit_heads
from svg_path import parse_path


@FULL
class IllustratorProfileTests(unittest.TestCase):
    def test_default_marker_unchanged(self):
        for case in (*CASES, "synthetic-renderer-test"):
            self.assertEqual(render_svg(fixture(case)), (ROOT/"examples"/case/"diagnostic.svg").read_bytes())

    def test_body_geometry_and_identity_both_profiles(self):
        for case in (CASES[0], "synthetic-renderer-test"):
            b = fixture(case)
            original = ET.fromstring(render_svg(b)).find(".//*[@data-kind='connector']")
            svg = render_svg(b, arrow_mode="explicit")
            root = ET.fromstring(svg)
            body = root.find(".//*[@data-kind='connector']")
            for key in ("id","d","stroke","stroke-width","data-relation","data-start","data-end"):
                self.assertEqual(original.get(key),body.get(key))
            self.assertIsNone(root.find(".//{*}marker"))
            self.assertNotIn("marker-end",body.attrib)
            head = root.find(".//*[@data-arrow-for]")
            self.assertEqual(head.get("data-arrow-for"),body.get("id"))
            self.assertEqual(parse_path(head.get("d"))[1].end,parse_path(body.get("d"))[-1].end)
            trees, features = probes(svg)
            for kind, _, indices in features:
                if kind in ("arrow","connector","text"):
                    sample = ET.fromstring(trees[indices[0]])
                    self.assertEqual(sample.find(".//*[@data-arrow-for]") is not None,kind=="arrow")

    def test_both_start_reversal_and_repeated_handles(self):
        layer = ET.Element("g")
        explicit_heads(layer,{"stroke":"red","id":"edge","data-relation":"r","stroke-width":"2"},
                       [(2,3),(2,3),(20,3),(20,3)],"both")
        a,b = [parse_path(n.get("d")) for n in layer]
        self.assertEqual(a[1].end,(2,3))
        self.assertEqual(b[1].end,(20,3))
        self.assertGreater(a[0].end[0],2)
        self.assertLess(b[0].end[0],20)
        self.assertEqual(a[-1].command,"Z")

    def test_open_arrow_and_directionless_merge(self):
        layer = ET.Element("g")
        style = {"stroke":"blue","id":"edge","data-relation":"r","stroke-width":"2"}
        explicit_heads(layer,style,[(0,0),(0,8)],"none")
        self.assertEqual(len(layer),0)
        explicit_heads(layer,style,[(0,0),(0,8)],"open")
        self.assertEqual(layer[0].get("fill"),"none")
        self.assertEqual(layer[0].get("stroke-width"),"1.5")
        self.assertEqual(parse_path(layer[0].get("d"))[-1].command,"L")

    def test_each_clip_uses_physical_viewport(self):
        b = fixture(CASES[1])
        r = ET.fromstring(render_svg(b,arrow_mode="explicit"))
        for key, placement in b["visual"]["composition"]["placement"].items():
            window = r.find(f".//*[@id='window.{key}']")
            self.assertNotIn("transform",window.attrib)
            self.assertEqual(window[0].get("data-panel"),key)
            self.assertEqual(window.get("clip-path"),f"url(#clip.{key})")
            rect = r.find(f".//*[@id='clip.{key}']")[0]
            for attr in ("x","y","width","height"):
                self.assertEqual(float(rect.get(attr)),placement["viewport"][attr+"_mm"])

    def test_editor_input_cannot_replace_existing_svg(self):
        b = fixture(CASES[0])
        with TemporaryDirectory() as tmp:
            source = write_svg(b,Path(tmp)/"source.svg")
            data = source.read_bytes()
            with self.assertRaises(FileExistsError):
                write_svg(b,source,arrow_mode="explicit")
            self.assertEqual(source.read_bytes(),data)

    def test_manifest_protected_geometry_and_review_invalidation(self):
        b = fixture("synthetic-renderer-test")
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            source = write_svg(b,d/"source.svg")
            editor = write_svg(b,d/"editor.svg",arrow_mode="explicit")
            artifacts = [d/name for name in ("master.ai","final.svg","final.pdf")]
            for file in artifacts:
                file.write_bytes(b"hash-only test fixture")
            inputs = (b,source,editor,*artifacts)
            def record(field, **options):
                return refinement_manifest(*inputs,illustrator_version="30.1.0",
                        edited_objects=[dict(id="node.a.edge",field=field,reason="test")],**options)
            before = deepcopy(b)
            manifest = record("color")
            self.assertIn("arrow.end.node.a.edge",[o["id"] for o in manifest["protected_objects"]])
            self.assertNotEqual(manifest["source_svg_sha256"],manifest["editor_input_sha256"])
            self.assertEqual(set(manifest["review_status"].values()),{"pending"})
            with self.assertRaisesRegex(ValueError,"authorization"):
                record("endpoint")
            with self.assertRaisesRegex(ValueError,"authorization"):
                refinement_manifest(*inputs, illustrator_version="30.1.0", edited_objects=[
                    dict(id="node.a.edge", field="color", changes_science=True, reason="relation recoding")])
            self.assertEqual(record("endpoint",scientific_authorization="test-only request")["review_status"]["scientific"],"pending")
            with self.assertRaisesRegex(ValueError,"separate"):
                refinement_manifest(b,source,source,*artifacts,illustrator_version="30.1.0",edited_objects=[])
            editor.write_bytes(editor.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError,"differs"):
                record("color")
            self.assertEqual(b,before)
