"""Provider comparisons, rank-sensitive emitted-site evidence and negative controls."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
FIXTURE = ROOT / "examples" / "interface-adapter"
QUALIFIED = all(find_spec(name) is not None for name in ("ase", "numpy", "pymatgen", "spglib", "scipy"))


@unittest.skipUnless(QUALIFIED, "requires the qualified ASE/pymatgen materials Python")
class ProviderVerification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import numpy as np
        import interface_match_provider as provider
        from coherent_candidate import generate_coherent_interface_candidates
        from interface_adapter import normalize_interface_output, read_parent

        cls.np = np
        cls.provider = provider
        cls.report = provider.build_provider_report(FIXTURE / "inputs")
        cls.parents = {k: read_parent(FIXTURE / "inputs" / f"synthetic-{k}.vasp", k, "fixture-1",
                                      origin="synthetic_fixture") for k in ("film", "substrate")}
        a, b = cls.parents["substrate"], cls.parents["film"]
        cls.raw = generate_coherent_interface_candidates(a, b, interface_id="coherent", interface_revision="1")[1]
        cls.fresh = normalize_interface_output(cls.raw, a, b)

    def test_real_source_candidate_identity_and_independent_witnesses(self):
        from interface_adapter import digest

        report = self.report
        json.dumps(report, allow_nan=False)
        index = json.loads((FIXTURE / "records" / "index.json").read_text(encoding="utf8"))
        catalog = {i["candidate_id"]: i for i in index["coherent_candidates"]}
        self.assertEqual(set(catalog), {r["candidate_id"] for r in report["candidates"]})
        self.assertEqual(len(catalog), len(report["candidates"]))
        by_index = {r["match_index"]: r for r in report["candidates"]}
        for item in by_index.values():
            ref = catalog[item["candidate_id"]]
            original = json.loads((FIXTURE / "records" / ref["record"]).read_text(encoding="utf8"))
            self.assertEqual(item["output_sha256"], ref["structure_sha256"])
            self.assertEqual(item["atom_lineage_sha256"], digest(original["atom_lineage"]))
            for key in ("supercell", "natural_mismatch", "independent_recalculation", "applied_strain", "residual_mismatch"):
                self.assertEqual(item[key]["status"], "pass")
            self.assertTrue(all(s["fit_rank"] == 2 for s in item["applied_strain"]["side_witnesses"].values()))
            self.assertLess(item["residual_mismatch"]["max_abs_net_difference_angstrom"], 1e-10)
        probe = by_index[0]["applied_strain"]["side_witnesses"]["B"]
        self.assertEqual((probe["original_rank"], probe["fit_rank"]), (1, 2))
        self.assertEqual(probe["fit_count"], 4 * probe["original_count"])
        for item in by_index.values():
            if item["match_index"] > 0:
                self.assertEqual(item["applied_strain"]["side_witnesses"]["A"]["original_rank"], 2)
        matches = report["substrate_analyzer"]["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["linked_candidate_ids"], [by_index[5]["candidate_id"]])
        link, = by_index[5]["independent_recalculation"]["analyzer_correspondences"]
        self.assertEqual(link["status"], "pass")
        self.assertNotEqual(link["common_reindex"], [[1, 0], [0, 1]])
        self.assertEqual(by_index[0]["independent_recalculation"]["analyzer_correspondences"], [])

    def test_only_square_search_quantities_observed(self):
        accepted, rejected = (self.report["square_searches"][k] for k in ("three_percent", "half_percent"))
        self.assertEqual((accepted["match_count"], rejected["match_count"]), (1, 0))
        record, = accepted["matches"]
        self.assertAlmostEqual(record["natural_mismatch"]["Green_Lagrange_strain"][0][0], (1.02**2 - 1)/2)
        proof = record["independent_recalculation"]
        self.assertAlmostEqual(proof["provider_registered_tensor_3d"][0][0], (1 / 1.02**2 - 1)/2)
        self.assertEqual((record["applied_strain"]["status"], record["residual_mismatch"]["status"]),
                         ("not_applied", "unknown"))

    def test_signed_matrices_and_tampered_reduction(self):
        m = deepcopy(self.fresh["source"]["parameters"]["match"])
        ok = self.provider.validate_supercell_match(m)
        self.assertLess(ok["film"]["signed_determinant"], 0)
        self.assertGreater(ok["film"]["area_index"], 0)
        self.assertEqual(ok["post_build_residual"]["status"], "not_measured")
        for field, value in (("supercell_matrix", [[1, 0], [-2, -1.97]]),
                             ("supercell_matrix", [[1, 0], [0, 0]]),
                             ("enumeration_matrix", [[2, 1], [0, 1]]),
                             ("supercell_matrix", [[1, 0, 0], [0, 1, 0], [0, 0, 1]]),
                             ("area_angstrom2", 18.)):
            damaged = deepcopy(m)
            damaged["film"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.provider.validate_supercell_match(damaged)
        for key in ("supercell_matrix", "vectors_angstrom"):
            m["film"][key][0] = [-v for v in m["film"][key][0]]
        with self.assertRaisesRegex(ValueError, "orientation"):
            self.provider.validate_supercell_match(m)

    def test_analyzer_join_requires_common_integer_relabel_in_both_frames(self):
        np = self.np
        a = np.eye(3)[:2]
        b = np.array([[1.1, .3, 0], [0, 1.1, 0]])
        r = np.array([[0, 1], [-1, 0]])
        sources = {"A": a, "B": b}
        self.assertEqual(self.provider._correspondence(sources, {"A": r@a, "B": r@b}), r.tolist())
        self.assertIsNone(self.provider._correspondence(sources, {"A": r@a, "B": b}))
        self.assertIsNone(self.provider._correspondence(sources, {"A": 2*a, "B": 2*b}))

    def test_directional_shear_in_nontrivial_ieee_frame(self):
        import numpy as np
        from pymatgen.analysis.interfaces.substrate_analyzer import SubstrateMatch
        from pymatgen.analysis.interfaces.zsl import ZSLMatch
        from pymatgen.core import Lattice, Structure
        from pymatgen.core.surface import SlabGenerator

        # This triclinic cell gives an oblique, non-self-inverse IEEE rotation.
        # Define a shear on the actual (111) oriented surface.
        lattice = Lattice.from_parameters(4.3, 3.6, 5.1, 95, 104, 110)
        film = Structure(lattice, ["Ni"], [[0, 0, 0]])
        cut = SlabGenerator(film, (1,1,1), 20, 15, primitive=False).get_slab().oriented_unit_cell
        a, b = cut.lattice.matrix[:2]
        u = a / np.linalg.norm(a)
        normal = np.cross(a, b)
        v = np.cross(normal / np.linalg.norm(normal), u)
        f = np.array([3.*u, .6*u + 2.*v])
        s = np.array([3.12*u + .13*v, .45*u + 1.96*v])
        h = np.eye(2)
        z = ZSLMatch(f, s, f, s, h, h)
        m = SubstrateMatch.from_zsl(z, film, (1,1,1), (1,1,1))
        rows = {"A":s, "B":f}
        frame, rotations, bases = self.provider._basis_setup(rows, s)
        receipt = self.provider._provider_comparison(m, film, bases, frame, rotations["B"])
        self.assertEqual(receipt["status"], "pass")
        self.assertGreater(np.abs(np.asarray(receipt["ieee_rotation_from_match_cartesian"]) - np.eye(3)).max(), .1)
        self.assertGreater(abs(receipt["v2_film_reference_tensor_2d"][0][1]), .005)
        natural = self.provider._natural(frame, rotations, bases)
        self.assertGreater(abs(natural["Green_Lagrange_strain"][0][0] - receipt["v2_film_reference_tensor_2d"][0][0]), .01)
        m.strain = np.asarray(m.strain) + np.diag([.01, 0, 0])
        fail = self.provider._provider_comparison(m, film, bases, frame, rotations["B"])
        self.assertEqual(fail["status"], "blocked")
        self.assertGreater(fail["max_abs_tensor_difference"], fail["tolerance"])

    def test_coordinate_refit_detects_internally_consistent_output_tampering(self):
        case = deepcopy(self.fresh)
        row = next(r for r in case["atom_lineage"] if r["side"] == "B")
        site = next(r for r in case["structure"]["sites"] if r["derived_atom_id"] == row["derived_atom_id"])
        cell = self.np.array(case["structure"]["lattice_vectors"])
        site["fractional_coordinates"][0] += .04
        post = (site["fractional_coordinates"] @ cell).tolist()
        site["cartesian_coordinates"] = post
        row["final_coordinates"] = dict(cartesian=post, fractional=site["fractional_coordinates"])
        result = self.provider._assess_candidate(case, self.raw, self.parents, [])
        self.assertEqual(result["applied_strain"]["status"], "blocked")
        self.assertEqual(result["residual_mismatch"]["status"], "blocked")
        measured = result["applied_strain"]["side_witnesses"]["B"]
        self.assertGreater(measured["max_atom_residual_angstrom"], 1e-3)
        self.assertEqual(result["natural_mismatch"]["status"], "pass")

    def test_disagreement_keeps_alternatives_and_marks_dependent_checks(self):
        from coherent_candidate import generate_coherent_interface_candidates
        import numpy as np

        raw = generate_coherent_interface_candidates(self.parents["substrate"], self.parents["film"],
                                                    interface_id="coherent", interface_revision="1")[:3]
        raw[0]["structure"].interface_properties["strain"] = np.full((3,3), .1)
        raw[1]["parameters"]["match"]["film"]["supercell_matrix"][0][0] += 1
        with patch("coherent_candidate.generate_coherent_interface_candidates", return_value=raw):
            result = self.provider.build_provider_report(FIXTURE / "inputs")
        one, two, three = result["candidates"]
        self.assertEqual(one["independent_recalculation"]["status"], "blocked")
        self.assertGreater(one["independent_recalculation"]["emitted_builder_strain_max_abs_difference"], .01)
        self.assertEqual(two["supercell"]["status"], "blocked")
        self.assertEqual(two["applied_strain"]["status"], "requires_confirmation")
        self.assertEqual(three["independent_recalculation"]["status"], "pass")
        self.assertEqual(result["substrate_analyzer"]["matches"][0]["correspondence_status"],
                         "separately_enumerated_no_verified_coherent_correspondence")


if __name__ == "__main__":
    unittest.main()
