"""M3.2 character, directed relief and explicit phase-interface site occurrences."""
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from phase_misfit import bind_interface_misfit, ideal_fcc_misfit_definition


class MisfitTests(unittest.TestCase):
    def setUp(self):
        candidate = json.loads((ROOT / "examples/interface-adapter/records/coherent-t0-m5.json").read_bytes())
        self.host = candidate["crystal_a"]
        self.period = 51 * math.sqrt(8)
        self.definition = ideal_fcc_misfit_definition(self.host, spacing_angstrom=self.period)
        self.geometry = dict(interface_id="control", interface_revision="1", normal_lab=[0,0,1],
            plane_point_angstrom=[0,0,0], parent_to_lab=[[1,0,0],[0,1,0],[0,0,1]], translation_angstrom=[0,0,0])

    def bind(self):
        return bind_interface_misfit(self.host, self.definition, **self.geometry)

    def test_recorded_physical_cores_and_parent_identity(self):
        before = deepcopy((self.host, self.definition))
        result = self.bind()
        self.assertEqual(before, (self.host, self.definition))
        self.assertAlmostEqual(result["signed_relief_component_angstrom"], math.sqrt(8))
        self.assertEqual(result["burgers_cartesian_angstrom"], [2,-2,0])
        self.assertEqual(result["dislocation_id"], self.definition["model"]["dislocation_id"])
        self.assertEqual(result["scientific_review"], "pending")
        for i, site in enumerate(result["occurrences"]):
            self.assertEqual(site["dislocation_id"], result["dislocation_id"])
            self.assertAlmostEqual(math.dist(site["core_cartesian_angstrom"], [0,0,0]), i*self.period)
            self.assertAlmostEqual(math.dist(*site["line_endpoints_cartesian_angstrom"]), 12.0)

    def test_oriented_rigid_transform_rotates_vectors_translates_only_points(self):
        self.geometry.update(parent_to_lab=[[0,0,1],[0,1,0],[-1,0,0]], normal_lab=[1,0,0],
                             plane_point_angstrom=[10,-2,5], translation_angstrom=[10,-2,5])
        result = self.bind()
        self.assertEqual(result["burgers_cartesian_angstrom"], [0,-2,-2])
        self.assertEqual(result["core_cartesian_angstrom"], [10,-2,5])
        self.assertAlmostEqual(result["measured_spacings_angstrom"][1], self.period)

    def test_reversed_burgers_preserves_signed_relief(self):
        self.definition["model"]["burgers_vector"]["coefficients"] = [-.5,.5,0]
        self.assertAlmostEqual(self.bind()["signed_relief_component_angstrom"], -math.sqrt(8))

    def test_quasiperiodic_spacing_uses_supplied_cores(self):
        array = self.definition["array_geometry"]
        array.update(mode="quasiperiodic", spacing_angstrom=None)
        array["occurrences"][2]["core_parent_fractional"] = [52,-52,0]
        result = self.bind()
        self.assertEqual(result["spacing_angstrom"], None)
        self.assertGreater(result["measured_spacings_angstrom"][1], result["measured_spacings_angstrom"][0])

    def test_wrong_plane_and_stale_crystal_fail(self):
        self.geometry["normal_lab"] = [0,1,0]
        with self.assertRaisesRegex(ValueError, "outside the boundary plane"):
            self.bind()
        self.geometry["normal_lab"] = [0,0,1]
        self.definition["model"]["crystal_revision"] = "outdated"
        with self.assertRaisesRegex(ValueError, "revision"):
            self.bind()

    def test_periodicity_requires_evidence_and_actual_distinct_cores(self):
        array = self.definition["array_geometry"]
        for error, change in (
            ("unique ID", lambda a: a["occurrences"][1].update(occurrence_id="core-0")),
            ("plane", lambda a: a["occurrences"][1].update(core_parent_fractional=[26,-26,1])),
            ("spacing", lambda a: a.update(spacing_angstrom=120.0)),
            ("evidence", lambda a: a.update(source={})),
        ):
            with self.subTest(error=error):
                self.definition["array_geometry"] = deepcopy(array)
                change(self.definition["array_geometry"])
                with self.assertRaisesRegex(ValueError, error):
                    self.bind()

    def test_pure_screw_cannot_relieve_transverse_length_mismatch(self):
        m = self.definition["model"]
        m.update(dislocation_type="screw", line_direction=[1,-1,0])
        del m["half_plane_indices"]
        for key in ("poisson_ratio", "log_reference_angstrom"):
            del m["displacement_field"][key]
        with self.assertRaisesRegex(ValueError, "no in-plane mismatch relief"):
            self.bind()
