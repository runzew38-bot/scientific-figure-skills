"""Synthetic controls for bounded surface matches and two-parent periodic provenance."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

try:
    import numpy as np
    from pymatgen.core import Structure
    from coherent_candidate import generate_coherent_interface_candidates, generate_zsl_matches, _periodic_candidates
except ModuleNotFoundError as exc:
    if exc.name not in {"numpy", "pymatgen", "scipy"}:
        raise
    np = None

from crystal_structure import ideal_lattice


def parent(element, a):
    record = ideal_lattice("fcc", crystal_id=element, revision="1", element=element, a=a,
                           source={"locator": "M3.3.1 synthetic FCC numeric control"})
    sites = record["atomic_sites"]
    structure = Structure(record["lattice_vectors"], [element] * len(sites),
                          [site["fractional_coordinates"] for site in sites],
                          site_properties={"parent_atom": [site["atom_id"] for site in sites]})
    return {"structure": structure, "record": record, "sha256": ("1" if element == "Ni" else "2") * 64}


@unittest.skipIf(np is None, "requires scientific pymatgen environment")
class ZSLControls(unittest.TestCase):
    def test_budget_limits_enumeration_without_discarding_observed_matches(self):
        nets = [[4., 0., 0.], [0., 4., 0.]]
        settings = dict(max_area=65, max_length_tol=.03, max_angle_tol=.002, max_area_ratio_tol=.1)
        bounded = generate_zsl_matches(nets, nets, area_budget=25, **settings)
        smaller = generate_zsl_matches(nets, nets, **dict(settings,max_area=25))
        self.assertTrue(bounded["truncated"])
        self.assertEqual(bounded["search_bounds"]["max_area"],65)
        self.assertEqual(bounded["executed_search_bounds"]["max_area"],25)
        self.assertEqual(bounded["matches"],smaller["matches"])
        self.assertFalse(smaller["truncated"])
        with self.assertRaises(ValueError):
            generate_zsl_matches(nets,nets,area_budget=-1,**settings)

    def test_square_accept_reject_and_reference(self):
        params = dict(max_area=25, max_length_tol=.03, max_angle_tol=.002, max_area_ratio_tol=.1)
        nets = np.eye(3)[:2]
        record = generate_zsl_matches(4.08 * nets, 4.00 * nets, **params)
        json.dumps(record, allow_nan=False)
        self.assertFalse(record["truncated"])
        self.assertEqual(record["match_count"], 1)
        match = record["matches"][0]
        np.testing.assert_allclose(match["natural_mismatch"]["length_fraction"], [.02, .02], atol=1e-12)
        np.testing.assert_allclose(match["required_coherency"]["film_length_change_fraction"],
                                   [4 / 4.08 - 1] * 2, atol=1e-12)
        self.assertAlmostEqual(match["film"]["area_angstrom2"], 4.08**2)
        self.assertAlmostEqual(match["substrate"]["area_angstrom2"], 16.)
        self.assertEqual(match["atom_counts"], {"film": "unknown", "substrate": "unknown"})
        self.assertEqual(match["applied_strain"]["status"], "not_applied")
        self.assertEqual(match["residual_mismatch"]["status"], "not_measured")
        params["max_length_tol"] = .005
        result = generate_zsl_matches(4.08 * nets, 4. * nets, **params)
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["match_count"], 0)

    def test_all_integer_supercells_against_returned_vectors(self):
        nets = np.eye(3)[:2]
        result = generate_zsl_matches(nets, nets, max_area=3.5, max_length_tol=.01,
                                      max_angle_tol=.002, max_area_ratio_tol=.1,
                                      film_atoms_per_cell=3, substrate_atoms_per_cell=2)
        self.assertGreater(len(result["matches"]), 1)
        self.assertEqual(len(result["matches"]), result["match_count"])
        for i, match in enumerate(result["matches"]):
            self.assertEqual(match["match_index"], i)
            for k, n in (("film", 3), ("substrate", 2)):
                mat = np.asarray(match[k]["supercell_matrix"])
                self.assertEqual(mat.dtype.kind, "i")
                self.assertEqual(np.asarray(match[k]["enumeration_matrix"]).dtype.kind, "i")
                np.testing.assert_allclose(mat @ nets, match[k]["vectors_angstrom"])
                self.assertEqual(match["atom_counts"][k], n * abs(round(np.linalg.det(mat))))


@unittest.skipIf(np is None, "requires scientific pymatgen environment")
class CoherentControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parents = {"A": parent("Cu", 4.), "B": parent("Ni", 4.08)}
        cls.output = generate_coherent_interface_candidates(cls.parents["A"], cls.parents["B"],
                                                            interface_id="synthetic", interface_revision="1")

    def test_thickness_termination_gap_vacuum_and_coherency(self):
        record = self.output[0]
        iface = record["structure"]
        info = record["parameters"]
        normal = np.array(record["normal"])
        self.assertAlmostEqual(np.linalg.norm(normal), 1)
        height = {side: [site.coords @ normal for site, row in zip(iface, record["sites"]) if row["side"] == side]
                  for side in ("A", "B")}
        self.assertEqual([len(height[k]) for k in ("A", "B")], [4, 4])
        self.assertAlmostEqual(min(height["B"]) - max(height["A"]), 2)
        self.assertAlmostEqual(iface.lattice.matrix[2] @ normal - max(height["B"]) + min(height["A"]), 10)
        self.assertEqual(info["match_count"] * info["termination_count"], len(self.output))
        self.assertEqual({candidate["parameters"]["match"]["match_index"] for candidate in self.output},
                         set(range(info["match_count"])))
        self.assertEqual((info["film_thickness"], info["substrate_thickness"], info["thickness_unit"]),
                         (2, 2, "unit_planes"))
        match = info["match"]
        self.assertEqual(match["atom_counts"], {"film": 4, "substrate": 4})
        self.assertEqual(match["applied_strain"]["status"], "applied_in_generated_geometry")
        eps = np.asarray(match["applied_strain"]["film_green_lagrange_dimensionless"])
        np.testing.assert_allclose(np.linalg.eigvalsh(eps), [((4 / 4.08)**2 - 1) / 2] * 2 + [0], atol=1e-10)
        np.testing.assert_allclose(match["residual_mismatch"]["vector_difference_angstrom"], 0, atol=1e-10)
        json.dumps({k: v for k, v in record.items() if k != "structure"}, allow_nan=False)

    def test_every_site_can_be_reconstructed_from_registered_parent_image(self):
        saw_disagreement = False
        for candidate in self.output:
            seen = set()
            for output, row in zip(candidate["structure"], candidate["sites"], strict=True):
                side = row["side"]
                self.assertEqual(len(row["candidates"]), 1, row)
                choice = row["candidates"][0]
                source = self.parents[side]["record"]
                by_id = {site["atom_id"]: site for site in source["atomic_sites"]}
                id_ = choice["parent_atom_id"]
                shift = choice["image_shift"]
                self.assertTrue(all(type(v) is int for v in shift))
                saw_disagreement |= row["source_label"] != id_
                frac = np.array(by_id[id_]["fractional_coordinates"]) + shift
                affine = candidate["transforms"][side]
                predicted = np.array(affine["matrix"]) @ (frac @ source["lattice_vectors"]) + affine["translation_angstrom"]
                np.testing.assert_allclose(predicted, output.coords, atol=1e-7)
                key = (side, id_, tuple(shift))
                self.assertNotIn(key, seen)
                seen.add(key)
                rot = np.array(affine["orientation"])
                np.testing.assert_allclose(rot.T @ rot, np.eye(3), atol=1e-10)
                self.assertAlmostEqual(np.linalg.det(rot), 1)
        self.assertTrue(saw_disagreement, "upstream primitive labels cannot substitute for parent/image validation")

    def test_ambiguous_images_and_unresolved_are_retained(self):
        matrix = np.eye(3)
        transform = {"matrix": matrix.tolist(), "translation_angstrom": [0, 0, 0]}
        key = (("Cu", 1),)
        frac = np.array([.2, .3, .4])
        # Coincident records intentionally exercise a non-unique inverse.
        atoms = {"pZ": (frac, key), "pA": (frac + [1, 0, 0], key)}
        rows = [[2, 0, 0], [.7, 2, 0], [0, .3, 1]]
        pos = (frac + [2, -1, 3]) @ rows
        out = _periodic_candidates(pos, key, atoms, rows, transform, 1e-7)
        self.assertEqual([(x["parent_atom_id"], x["image_shift"]) for x in out],
                         [("pA", [1, -1, 3]), ("pZ", [2, -1, 3])])
        self.assertEqual(_periodic_candidates(pos + .01, key, atoms, rows, transform, 1e-7), [])

    def test_rotated_film_axes_and_all_unfiltered_terminations(self):
        a, b = self.parents["A"], parent("Ni", 4.08)
        r = np.array([[1, 0, 0], [0, .8, -.6], [0, .6, .8]])
        rows = np.asarray(b["record"]["lattice_vectors"]) @ r.T
        b["record"]["lattice_vectors"] = rows.tolist()
        for atom in b["record"]["atomic_sites"]:
            atom["cartesian_coordinates"] = (atom["fractional_coordinates"] @ rows).tolist()
        b["structure"] = Structure(rows, b["structure"].species, b["structure"].frac_coords,
                                   site_properties=b["structure"].site_properties)
        result = generate_coherent_interface_candidates(
            a, b, interface_id="rotated", interface_revision="1", max_area=12, filter_out_sym_slabs=False)
        term_pairs = {(c["termination"]["substrate_shift"], c["termination"]["film_shift"]) for c in result}
        self.assertEqual(len(term_pairs), 4)
        self.assertEqual(len(result), 4)
        for c in result:
            self.assertTrue(all(len(row["candidates"]) == 1 for row in c["sites"]))
            self.assertLess(max(row["candidates"][0]["residual_angstrom"] for row in c["sites"]), 1e-7)
            n_in = r @ [0, 0, 1]
            n_out = np.linalg.solve(np.transpose(c["transforms"]["B"]["matrix"]), n_in)
            self.assertAlmostEqual(abs(n_out @ c["normal"]) / np.linalg.norm(n_out), 1.)

    def test_mislabeled_original_source_rejected(self):
        bad = parent("Ni", 4.08)
        labels = bad["structure"].site_properties["parent_atom"][::-1]
        bad["structure"].add_site_property("parent_atom", labels)
        with self.assertRaisesRegex(ValueError, "Source parent label"):
            generate_coherent_interface_candidates(self.parents["A"], bad, interface_id="x", interface_revision="1")


if __name__ == "__main__":
    unittest.main()
