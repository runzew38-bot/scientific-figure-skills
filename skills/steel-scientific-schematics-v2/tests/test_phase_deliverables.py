"""Exercise the archived cases through their normal bundle and renderer entry points."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from crystal_structure import cartesian
from phase_components import COMPONENTS, descriptor
from publication_export import png_info
from scene_renderer import render_svg

EXAMPLE = ROOT / "examples/phase-precipitates"
OUTPUT = EXAMPLE / "output"
FIGURES = OUTPUT / "diagnostics"
module = spec_from_file_location("phase_delivery_generator", EXAMPLE / "generate.py")
generate = module_from_spec(module)
module.loader.exec_module(generate)


def read(path):
    return json.loads(path.read_bytes())


class PhaseDeliveryTests(unittest.TestCase):
    def test_all_registered_interfaces_and_schemas(self):
        registry = read(ROOT / "components/phase-precipitates/registry.json")
        self.assertEqual(registry, [descriptor(name) for name in COMPONENTS])
        self.assertEqual(len({r["component_id"] for r in registry}), 8)
        for record in registry:
            Draft202012Validator.check_schema(record["parameter_schema"])
        for name in ("sphere", "plate", "coherent", "semicoherent", "incoherent"):
            particle = name in ("sphere", "plate")
            schema = "precipitate" if particle else "phase-interface"
            contract = read(ROOT / f"contracts/{schema}-v1.schema.json")
            Draft202012Validator.check_schema(contract)
            spec, resources = generate.read_case(OUTPUT, name)
            Draft202012Validator(contract).validate(spec)
            self.assertTrue(resources)
            self.assertEqual(spec["qa"]["scientific_acceptance" if particle else "scientific_review"], "pending")

    def test_six_sources_match_renderer_both_rasters_and_editor(self):
        raster = read(FIGURES / "render-qa.json")
        editor = read(FIGURES / "illustrator-qa.json")
        self.assertTrue(editor["passed"])
        self.assertEqual(set(generate.CASE_COMPONENTS), set(raster["views"]))
        self.assertEqual(set(raster["views"]), set(editor["views"]))
        for name, view in raster["views"].items():
            with self.subTest(name=name):
                svg = (FIGURES / f"{name}.svg").read_bytes()
                self.assertEqual(svg, render_svg(generate.bundle_for(OUTPUT, name), mode="diagnostic", arrow_mode="explicit"))
                self.assertEqual(sha256(svg).hexdigest(), view["sha256"]["svg"])
                for tool in ("chrome", "sharp"):
                    data = (FIGURES / f"{name}-{tool}.png").read_bytes()
                    self.assertEqual(sha256(data).hexdigest(), view["sha256"][tool])
                    self.assertEqual(png_info(data)["pixels"], view["raster"]["pixels"])
                self.assertGreaterEqual(view["cross_engine"]["iou"], .80)
                self.assertLessEqual(view["cross_engine"]["ink_mae"], .15)
                native = editor["views"][name]
                self.assertEqual(native["svg_sha256"], view["sha256"]["svg"])
                self.assertTrue(native["passed"])
                self.assertEqual(native["import"], native["reopen"])
                self.assertTrue(native["reopen"]["source_labels_matched"])
                self.assertEqual(native["reopen"]["missing_marked_vectors"], [])
                self.assertEqual(native["reopen"]["raster_items"], 0)

    def test_atom_identity_and_periodic_images_on_both_sides(self):
        spec, resources = generate.read_case(OUTPUT, "coherent")
        candidate = resources[spec["candidate_reference"]["id"]]["data"]
        lineage = {r["derived_atom_id"]: r for r in candidate["atom_lineage"]}
        seen = set()
        for node in ET.parse(FIGURES / "coherent.svg").iter():
            if not node.get("data-atom-id"):
                continue
            row = lineage[node.attrib["data-atom-id"]]
            side = row["side"]
            seen.add(side)
            self.assertEqual(node.get("data-side"), side)
            self.assertEqual(node.get("data-scientific-id"), row["atom_lineage_id"])
            self.assertEqual(node.get("data-parent-revision"), row["crystal_revision"])
            shift = [int(x) for x in node.attrib["data-output-image-shift"].split()]
            crystal = candidate["crystal_" + side.lower()]
            site, = [s for s in crystal["atomic_sites"] if s["atom_id"] == node.get("data-parent-atom-id")]
            self.assertEqual([{k: atom[k] for k in ("element", "occupancy")} for atom in site["species"]], row["original_species"])
            image = [int(s) for s in node.attrib["data-parent-image-shift"].split()]
            source = cartesian([a+b for a,b in zip(site["fractional_coordinates"],image)], crystal["lattice_vectors"])
            transform = candidate["transformation_" + side.lower()]
            from_parent = [sum(x*y for x,y in zip(axis,source)) + offset for axis,offset in
                           zip(transform["matrix"], transform["translation_angstrom"])]
            delta = cartesian(shift, candidate["structure"]["lattice_vectors"])
            xyz = [float(x) for x in node.attrib["data-xyz-angstrom"].split()]
            for actual, parent, start, displacement in zip(xyz, from_parent, row["final_coordinates"]["cartesian"], delta, strict=True):
                self.assertAlmostEqual(actual, start + displacement, places=6)
                self.assertAlmostEqual(actual, parent, places=6)
        self.assertEqual(seen, {"A","B"})
        for name in ("sphere","plate","semicoherent","incoherent","misfit-overlay"):
            self.assertFalse(any(n.get("data-atom-id") for n in ET.parse(FIGURES / f"{name}.svg").iter()))

    def test_archived_controls_keep_positive_evidence_and_scope(self):
        names = {"coherent":"coherent_candidate","semicoherent":"semi_coherent_candidate","incoherent":"incoherent_candidate"}
        for name, classification in names.items():
            spec, _ = generate.read_case(OUTPUT, name)
            self.assertEqual(spec["qa"]["classification"], classification)
            self.assertEqual(spec["qa"]["geometry_status"], "pass")
            self.assertEqual(spec["qa"]["status"], "requires_confirmation")
            if name == "coherent":
                self.assertTrue(spec["atom_lineage_reference"])
                self.assertEqual(spec["qa"]["checks"]["cross_interface_geometry"]["pairs_evaluated"], 64)
            else:
                self.assertIsNone(spec["candidate_reference"])
                self.assertIsNone(spec["atom_lineage_reference"])
        sphere, _ = generate.read_case(OUTPUT, "sphere")
        plate, _ = generate.read_case(OUTPUT, "plate")
        self.assertEqual(sphere["crystal_structure_reference"], plate["crystal_structure_reference"])
        self.assertNotEqual(sphere["dimensions"], plate["dimensions"])
