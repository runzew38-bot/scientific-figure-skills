"""Overlay an explicit M3.2 defect without changing the archived M3.3.1 candidate."""
import copy
import importlib.util
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from jsonschema import ValidationError
from crystal_structure import dot
from grain_boundary_overlay import bind_boundary_defect

loader = importlib.util.spec_from_file_location("gb_overlay_control", ROOT / "examples/grain-boundaries/controls.py")
controls = importlib.util.module_from_spec(loader)
loader.loader.exec_module(controls)


class GrainBoundaryOverlayTests(unittest.TestCase):
    def setUp(self):
        self.candidate = json.loads((ROOT / "examples/interface-adapter/records/sigma3.json").read_text("utf-8"))
        self.point = [8, 8, 8]  # selected plane for these analytic controls, in laboratory angstrom
        self.definition = controls.twin_screw_definition(self.candidate, self.point)

    def bind(self, definition=None):
        return bind_boundary_defect(self.candidate, definition or self.definition, plane_point_angstrom=self.point)

    def test_source_identity_coordinates_and_atoms_unchanged(self):
        original = copy.deepcopy((self.definition, self.candidate))
        overlay = self.bind()
        self.assertEqual(overlay["dislocation_id"], self.definition["model"]["dislocation_id"])
        self.assertEqual(overlay["crystal_revision"], self.candidate["crystal_a"]["revision"])
        self.assertEqual(overlay["burgers_cartesian_angstrom"], [2, -2, 0])
        self.assertEqual(overlay["core_cartesian_angstrom"], self.point)
        self.assertAlmostEqual(math.dist(*overlay["line_endpoints_cartesian_angstrom"]), 4.0)
        self.assertEqual(overlay["scientific_review"], "pending")
        self.assertEqual(original, (self.definition, self.candidate))

    def test_side_b_uses_its_own_rotation_and_translation(self):
        d = controls.twin_screw_definition(self.candidate, self.point, side="B")
        result = self.bind(d)
        expected = [dot(row, [2, -2, 0]) for row in self.candidate["transformation_b"]["matrix"]]
        self.assertEqual(result["burgers_cartesian_angstrom"], expected)
        self.assertNotEqual(expected, [2, -2, 0])
        for a, b in zip(result["core_cartesian_angstrom"], self.point, strict=True):
            self.assertAlmostEqual(a, b)

    def test_stale_host_revision_rejected(self):
        self.definition["model"]["crystal_revision"] += "-stale"
        with self.assertRaisesRegex(ValueError, "revision"):
            self.bind()

    def test_line_outside_plane_and_offset_core_rejected(self):
        self.candidate["interface_normal"] = [1, 0, 0]
        with self.assertRaisesRegex(ValueError, "line is outside"):
            self.bind()
        self.candidate["interface_normal"] = [1, 1, 1]
        self.point = [8, 8, 9]
        with self.assertRaisesRegex(ValueError, "core misses"):
            self.bind()

    def test_strained_host_or_nonpositive_interval_rejected(self):
        self.definition["line_length_angstrom"] = 0
        with self.assertRaisesRegex(ValueError, "positive"):
            self.bind()
        self.definition["line_length_angstrom"] = 4
        self.candidate["transformation_a"]["matrix"][0][0] = 1.02
        with self.assertRaisesRegex(ValueError, "proper rigid"):
            self.bind()

    def test_ideal_cannot_claim_observed_evidence(self):
        self.definition["model"]["evidence_status"] = "provided_characterization"
        with self.assertRaises(ValidationError):
            self.bind()
