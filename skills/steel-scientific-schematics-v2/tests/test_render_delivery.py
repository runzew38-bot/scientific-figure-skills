"""Live adapters are optional. A detected backend must actually render successfully."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_audit_contracts import add_node, node
from test_scene_renderer import PNG, SYNTHETIC, reviewed
from test_schema_contracts import CASES, FULL, ROOT, fixture
from backend_adapters import capability, invoke
from engine_comparison import compare_engines
from publication_export import digest, export, png_info
from publication_preflight import preflight, renderer_stamp
from render_delivery import audit
from render_qa import geometry_report, measure
from scene_renderer import write_svg


@FULL
class LiveBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("chrome","sharp"):
            status = capability(name)
            if status["status"]!="available":
                raise unittest.SkipTest(status["reason"])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.b = fixture(SYNTHETIC)
        self.svg = self.root/"figure.svg"

    def test_two_engines_three_figures_at_second_density(self):
        for case in (*CASES,SYNTHETIC):
            with self.subTest(case=case):
                directory = ROOT/"examples"/case
                evidence = audit(fixture(case),directory/"diagnostic.svg",self.root/case,96)
                pixels = [627,457] if case==CASES[1] else [351,257]
                for backend in ("chrome","sharp"):
                    self.assertEqual(png_info((self.root/case/(backend+".png")).read_bytes())["pixels"],pixels)
                self.assertEqual(evidence["geometry"]["text_bounds"]["status"],"inside")
                self.assertEqual(evidence["preflight"]["human_review"],"pending")
                self.assertFalse(any("cross_engine_requires_measurement" in r for r in evidence["preflight"]["reasons"]))

    def test_explicit_pixel_size_both_backends(self):
        write_svg(self.b,self.svg)
        for name in ("chrome","sharp"):
            receipt = export(self.b,self.svg,self.root/(name+".png"),backend=name,pixels=(186,136))
            self.assertEqual(receipt["inspection"]["pixels"],[186,136])
            self.assertAlmostEqual(receipt["plan"]["dpi"],50.8)

    def test_image_geometry_and_raster_ink(self):
        (self.root/"sample.png").write_bytes(PNG)
        grant = dict(path="sample.png",sha256=digest(PNG),origin="provided",role="decorative_texture")
        image = deepcopy(node(self.b,"heading"))
        del image["text"]
        image.update(id="sample",node_type="image",image=dict(grant,width_mm=7,height_mm=4),editable=["image","transform"])
        image["transform"]["translate"]=[25,10]
        add_node(self.b,image)
        options = dict(asset_root=self.root,asset_grants=[grant])
        write_svg(self.b,self.svg,**options)
        qa = measure(self.b,self.svg,**options)
        item = next(n for n in qa["geometry"] if n["kind"]=="image")
        self.assertEqual(item["bitmap"]["pixels"],[1,1])
        self.assertAlmostEqual(item["bitmap"]["dpi_xy"][0],6.35,places=4)
        result = compare_engines(self.b,self.svg,dpi=150,**options)
        metric = next(r for r in result["results"] if r["feature"]=="image")
        self.assertGreater(metric["iou"],.8)

    def test_label_overflow_and_real_font_fallback(self):
        text = node(self.b,"heading")
        text["anchors"]["origin"]=[0,0]
        text["text"]["font_family"]="MissingFontSFD, Arial"
        write_svg(self.b,self.svg)
        qa = measure(self.b,self.svg)
        self.assertEqual(qa["text_bounds"]["status"],"overflow")
        self.assertIn("page_geometry",[f["check"] for f in qa["findings"]])
        usage = next(n["font_usage"] for n in qa["geometry"] if n["kind"]=="text")
        self.assertIn(usage["status"],("fallback","requires_measurement"))
        if usage["status"]=="fallback":
            self.assertTrue(usage["actual"])

    def test_label_occlusion_and_connector_mismatch(self):
        node(self.b,"heading")["anchors"]["origin"]=[19,30]
        write_svg(self.b,self.svg)
        qa = measure(self.b,self.svg)
        self.assertIn("label_overlap",[f["check"] for f in qa["findings"]])
        edge = next(n for n in qa["geometry"] if n["kind"]=="connector")
        edge["endpoints_mm"][0][0] += 1
        findings = geometry_report(self.b,qa["geometry"])
        self.assertTrue(any(f["check"]=="endpoint_offset" and f["status"]=="fail" for f in findings))

    def test_crossing_polylines_and_ambiguous_curves(self):
        edge = node(self.b,"edge")
        edge["connector"]["routing"]={"type":"polyline","waypoints":[[34,22],[50,38]]}
        second = deepcopy(edge)
        second["id"]="edge2"
        second["connector"]["routing"]["waypoints"]=[[34,38],[50,22]]
        add_node(self.b,second)
        for route,expected in ((second["connector"]["routing"],"crossing"),
                               ({"type":"cubic_bezier","control_points":[[34,38],[50,22]]},"requires_measurement")):
            second["connector"]["routing"]=route
            write_svg(self.b,self.svg)
            qa = measure(self.b,self.svg)
            self.assertIn(expected,[f["status"] for f in qa["findings"] if f["check"]=="arrow_crossing"])

    def test_publication_requires_signoff_bound_to_actual_bytes(self):
        reviewed(self.b)
        node(self.b,"left")["transform"]["scale"]=[1,1]
        node(self.b,"edge")["connector"]["routing"]={"type":"straight"}
        options = {"mode":"publication"}
        write_svg(self.b,self.svg,**options)
        dest = self.root/"checked.png"
        receipt = export(self.b,self.svg,dest,backend="chrome",dpi=150,**options)
        geometry = measure(self.b,self.svg,**options)
        comparison = compare_engines(self.b,self.svg,dpi=150,**options)
        def check():
            return preflight(self.b,self.svg,self.root,[receipt],measurement=geometry,comparison=comparison,**options)
        self.assertIn("human_signoff",check()["reasons"])
        qa = self.b["qa"]
        stamp = {"reviewer_type":"human","reviewed_at":"2026-01-01T00:00:00Z"}
        for section in ("visual","publication"):
            qa[section].update(status="pass",findings=["Synthetic signoff control"],reviewed_by=stamp)
        fields = ("path","sha256","format","width_mm","height_mm","revision","editable_objects")
        record = {key:receipt[key] for key in fields}
        record["renderer"] = renderer_stamp("chrome",receipt["versions"])
        qa.update(outputs=[record],decision="pass",human_review="approved",human_signoff=stamp)
        self.assertEqual(check()["reasons"],[])
        record["sha256"] = "a"*64
        self.assertIn("output_not_signed_as_measured:checked.png",check()["reasons"])

    def test_graphviz_proposal_if_installed(self):
        status = capability("graphviz-wasm")
        if status["status"]!="available":
            self.skipTest(status["reason"])
        result = invoke("graphviz-wasm","layout_dot",dot="digraph { a -> b }")
        self.assertEqual(result["versions"],status["versions"])
        self.assertEqual(len(result["output"]["objects"]),2)
        self.assertTrue(all("pos" in n for n in result["output"]["objects"]))
