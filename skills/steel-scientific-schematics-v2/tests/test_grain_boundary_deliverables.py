"""Verify archived renderer evidence against the independent M3.3.1 atom lineage."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from crystal_structure import cartesian
from pdf_inspection import inspect_pdf
from publication_export import png_info

EXAMPLE = ROOT / "examples/grain-boundaries/output"
RECORDS = EXAMPLE / "records"
FIGURES = EXAMPLE / "diagnostics"
NS = "{http://www.w3.org/2000/svg}"


def read(path):
    return json.loads(path.read_bytes())


class GrainBoundaryDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = read(FIGURES / "render-qa.json")
        cls.index = read(RECORDS / "index.json")

    def test_published_registry_matches_seven_runtime_parameter_schemas(self):
        from jsonschema import Draft202012Validator
        from grain_boundary_components import COMPONENTS, descriptor
        records = read(ROOT / "components/grain-boundaries/registry.json")
        self.assertEqual(records, [descriptor(name) for name in COMPONENTS])
        self.assertEqual(len({r["component_id"] for r in records}), 7)
        for record in records:
            Draft202012Validator.check_schema(record["parameter_schema"])

    def test_six_views_both_rasters_and_checked_svg(self):
        self.assertEqual(len(self.report["views"]), 6)
        for name, result in self.report["views"].items():
            with self.subTest(view=name):
                for tool in ("sharp", "chrome", "svg"):
                    filename = name + (".svg" if tool == "svg" else "-" + tool + ".png")
                    data = (FIGURES / filename).read_bytes()
                    self.assertEqual(sha256(data).hexdigest(), result["sha256"][tool])
                    if tool != "svg":
                        self.assertEqual(png_info(data)["pixels"], result["raster"]["pixels"])
                self.assertGreaterEqual(result["cross_engine"]["iou"], .80)
                self.assertLessEqual(result["cross_engine"]["ink_mae"], .15)

    def test_every_drawn_atom_returns_to_archived_side_parent_and_periodic_image(self):
        candidates = {}
        for entry in self.index.values():
            ref = entry["candidate"]
            parent = ROOT / "examples/interface-adapter/records" if ref["base"] == "interface-adapter" else RECORDS
            raw = (parent / ref["file"]).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), entry["candidate_file_sha256"])
            c = json.loads(raw)
            candidates[c["candidate_id"]] = c
        for name, result in self.report["views"].items():
            with self.subTest(view=name):
                candidate = candidates[result["candidate_id"]]
                lineage = {a["derived_atom_id"]: a for a in candidate["atom_lineage"]}
                xml = ET.parse(FIGURES / (name + ".svg"))
                ids = [n.get("id") for n in xml.iter() if "id" in n.attrib]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertFalse(list(xml.iter(NS + "marker")))
                sides = set()
                for node in xml.iter(NS + "circle"):
                    atom_id = node.get("data-atom-id")
                    if not atom_id:
                        continue
                    row = lineage[atom_id]
                    side = row["side"]
                    sides.add(side)
                    self.assertEqual(node.get("data-side"), side)
                    self.assertEqual(node.get("data-parent-atom-id"), row["parent_atom_id"])
                    self.assertEqual(node.get("data-scientific-id"), row["atom_lineage_id"])
                    shift = list(map(int, node.attrib["data-output-image-shift"].split()))
                    target_delta = cartesian(shift, candidate["structure"]["lattice_vectors"])
                    parent_delta = cartesian(shift, candidate["transformation_" + side.lower()]["full_period_matrix"])
                    for tag, start, delta in (
                        ("data-xyz-angstrom", row["final_coordinates"]["cartesian"], target_delta),
                        ("data-parent-image-shift", row["image_shift"], parent_delta),
                    ):
                        xyz = list(map(float, node.attrib[tag].split()))
                        for value, x, dx in zip(xyz, start, delta, strict=True):
                            self.assertAlmostEqual(value, x + dx, places=8)
                self.assertEqual(sides, {"A", "B"})

    def test_zoom_pdf_contains_vector_paints_and_text(self):
        raw = (FIGURES / "boundary-local-zoom.pdf").read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), self.report["zoom_pdf"]["sha256"])
        info = inspect_pdf(raw)
        self.assertEqual(info["images"], [])
        self.assertEqual(len(info["pages_mm"]), 1)
        self.assertGreater(info["text_runs"], 0)
        self.assertGreater(info["vector_paints"], 0)

    def test_editor_roundtrips_tied_to_six_source_hashes(self):
        actual = read(FIGURES / "illustrator-qa.json")
        self.assertEqual(set(actual["views"]), set(self.report["views"]))
        self.assertTrue(actual["passed"])
        for name, record in actual["views"].items():
            with self.subTest(view=name):
                self.assertEqual(record["svg_sha256"], self.report["views"][name]["sha256"]["svg"])
                self.assertTrue(record["passed"])
                self.assertGreater(record["reopen"]["editable_native_atom_paths"], 0)
                self.assertEqual(record["reopen"]["missing_arrow_parts"], [])
