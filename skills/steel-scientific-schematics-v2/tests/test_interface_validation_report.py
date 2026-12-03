"""Check the committed diagnostics against analytic controls and the immutable archive."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(ROOT / "scripts"))
from interface_adapter import digest


class DiagnosticReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((EXAMPLES / "interface-validation/diagnostic.json").read_bytes())
        cls.provider = cls.report["provider"]
        cls.records = EXAMPLES / "interface-adapter/records"
        cls.archive = json.loads((cls.records / "index.json").read_bytes())

    def test_generated_observations_and_archived_lineage_are_bijective(self):
        lookup = {r["candidate_id"]: r for r in self.archive["coherent_candidates"]}
        cases = self.provider["candidates"]
        self.assertCountEqual([c["candidate_id"] for c in cases], lookup.keys())
        for case in cases:
            filename = lookup[case["candidate_id"]]["record"]
            content = (self.records / filename).read_bytes()
            self.assertEqual(sha256(content).hexdigest(), case["archived_record"]["sha256"])
            record = json.loads(content)
            self.assertEqual(digest(record["atom_lineage"]), case["atom_lineage_sha256"])
            self.assertEqual(record["output_sha256"], case["output_sha256"])
            self.assertEqual(case["qa"]["source_status"], "pass")

    def test_analytical_square_shear_and_distinct_planned_strains(self):
        controls = self.report["controls"]
        square = controls["synthetic_tensor_controls"]["square"]
        self.assertAlmostEqual(square["area_ratio"], 1.0404)
        self.assertAlmostEqual(square["principal_strains"][0], .0202)
        shear = controls["synthetic_tensor_controls"]["isochoric_simple_shear"]
        self.assertAlmostEqual(shear["area_ratio"], 1.)
        self.assertAlmostEqual(shear["Green_Lagrange_strain"][0][1], .125)
        self.assertAlmostEqual(shear["Green_Lagrange_strain"][1][1], .03125)
        shared = controls["square_net_plans"]["geometric_shared"]
        elastic = controls["separate_synthetic_elastic_control"]
        self.assertAlmostEqual(shared["target_basis_angstrom"][0][0], 4 * 1.02 ** .5)
        self.assertAlmostEqual(elastic["target_basis_angstrom"][0][0], 4.016)
        self.assertTrue(all(s["status"] == "planned" for s in controls["square_net_plans"].values()))

    def test_search_only_results_have_bounds_and_no_observed_residual(self):
        searches = self.provider["square_searches"]
        self.assertEqual(searches["three_percent"]["match_count"], 1)
        self.assertEqual(searches["half_percent"]["matches"], [])
        for result in searches.values():
            self.assertEqual(result["search_bounds"]["max_area"], 25)
            self.assertFalse(result["truncated"])
            for match in result["matches"]:
                self.assertEqual(match["qa"]["natural_mismatch_status"], "pass")
                self.assertEqual(match["qa"]["residual_mismatch_status"], "requires_confirmation")
                self.assertEqual(match["qa"]["scientific_review"], "pending")

    def test_fitted_and_provider_evidence_remain_distinct_from_scientific_review(self):
        for case in self.provider["candidates"]:
            qa = case["qa"]
            self.assertEqual(qa["match_status"], "requires_confirmation")
            self.assertEqual(qa["scientific_review"], "pending")
            self.assertEqual(qa["reference_distance_status"], "requires_confirmation")
            self.assertEqual(qa["independent_recalculation_status"], "pass")
            self.assertLess(case["independent_recalculation"]["max_abs_tensor_difference"], 1e-9)
            self.assertLess(case["residual_mismatch"]["max_abs_net_difference_angstrom"], 1e-7)
            for side in ("A", "B"):
                witness = case["applied_strain"]["side_witnesses"][side]
                self.assertEqual(witness["fit_rank"], 2)
                self.assertLess(witness["max_original_atom_residual_angstrom"], 1e-7)
        for name, expected in (("sigma3", "pass"), ("sigma5", "blocked")):
            control = self.report["grain_boundary_controls"][name]
            self.assertTrue(control["legacy_reproduced"])
            self.assertEqual(control["distance_verification"]["status"], expected)
            self.assertEqual(control["scientific_review"], "pending")


if __name__ == "__main__":
    unittest.main()
