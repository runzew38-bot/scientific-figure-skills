"""Signed OR examples, independently computable rotation checks and bad-index controls."""
from copy import deepcopy
import importlib.util
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from crystal_structure import cartesian, ideal_lattice, record
from phase_orientation import IDENTITY, evaluate_orientation_relationship as evaluate, exemplar_relationship


def parent(kind):
    return ideal_lattice(kind, crystal_id=kind, revision="1", element="Fe", a=4 if kind == "fcc" else 3,
                         source={"locator": "defined cubic motif"})


def b1():
    a = parent("fcc")
    extra = []
    for s in a["atomic_sites"]:
        f = [(s["fractional_coordinates"][0] + .5) % 1, *s["fractional_coordinates"][1:]]
        extra.append(dict(s, atom_id=s["atom_id"] + "C", fractional_coordinates=f,
                          species=[dict(element="C", occupancy=1)], cartesian_coordinates=cartesian(f, a["lattice_vectors"])))
    return record("B1", "1", "ideal", {"origin": "ideal_definition", "locator": "ordered B1 motif"},
                  a["lattice_vectors"], a["pbc"], a["atomic_sites"] + extra, system="cubic", group="Fm-3m")


def custom():
    return dict(name="custom", variant_id="signed-1", source="explicit reference frame",
                matrix=dict(role="matrix", plane=[0, 0, 1], direction=[1, 0, 0]),
                precipitate=dict(role="precipitate", plane=[0, 0, 1], direction=[1, 0, 0]))


class IndexedOrientationTests(unittest.TestCase):
    def test_ks_nw_defined_variants_and_inversion(self):
        a, b = parent("fcc"), parent("bcc")
        for name in ("K-S", "N-W"):
            with self.subTest(name=name):
                rel = exemplar_relationship(name, matrix_role="fcc")
                expected = evaluate(rel, a, b, None)
                self.assertEqual(expected["status"], "requires_confirmation")
                rot = expected["ideal_rotation_matrix"]
                self.assertEqual(evaluate(rel, a, b, rot)["status"], "pass")
                self.assertEqual(evaluate(exemplar_relationship(name, matrix_role="bcc"), b, a,
                                         [list(col) for col in zip(*rot)])["status"], "pass")
        self.assertNotEqual(exemplar_relationship("K-S", matrix_role="fcc"), exemplar_relationship("N-W", matrix_role="fcc"))

    def test_baker_nutting_signed_expected_rotation_and_role(self):
        rel = exemplar_relationship("Baker-Nutting", matrix_role="bcc")
        u = 1 / math.sqrt(2)
        expected = [[u, -u, 0], [u, u, 0], [0, 0, 1]]
        checked = evaluate(rel, parent("bcc"), b1(), expected)
        self.assertEqual(checked["status"], "pass")
        self.assertAlmostEqual(checked["rotation_error_deg"], 0.0)
        self.assertEqual(evaluate(rel, parent("bcc"), parent("fcc"), expected)["status"], "blocked")
        self.assertAlmostEqual(evaluate(rel, parent("bcc"), b1(), IDENTITY)["direction_error_deg"], 45.0)

    def test_named_indices_source_and_roles_required(self):
        rel = exemplar_relationship("K-S", matrix_role="fcc")
        for case in ({"name": "K-S"}, dict(rel, source=" "), dict(rel, variant_id=""),
                     dict(rel, matrix=dict(rel["matrix"], direction=[1, 1, 1])),
                     dict(rel, matrix=dict(rel["matrix"], role="bcc"))):
            self.assertEqual(evaluate(case, parent("fcc"), parent("bcc"), IDENTITY)["status"], "blocked", case)
        self.assertEqual(evaluate(rel, parent("fcc"), parent("fcc"), IDENTITY)["status"], "blocked")
        self.assertEqual(evaluate(None, None, None, None)["status"], "requires_confirmation")

    def test_reciprocal_nonorthogonal_cell_and_noncommuting_frames(self):
        a = parent("fcc")
        b = deepcopy(a)
        rows = [[2, 0, 0], [1, 3, 0], [.25, .5, 4]]
        for site in b["atomic_sites"]:
            site["cartesian_coordinates"] = cartesian(site["fractional_coordinates"], rows)
        b = record("skew", "1", "ideal", b["source"], rows, [True] * 3, b["atomic_sites"])
        rel = custom()
        rel["precipitate"].update(plane=[1, 0, 0], direction=[0, 1, 0])
        report = evaluate(rel, a, b, None)
        self.assertIsNotNone(report["ideal_rotation_matrix"])
        normal = report["precipitate_frame_rows"][2]
        for row in rows[1:]:
            self.assertAlmostEqual(sum(x * y for x, y in zip(row, normal)), 0.)
        self.assertNotEqual(normal, [1, 0, 0])
        self.assertEqual(evaluate(rel, a, b, report["ideal_rotation_matrix"])["status"], "pass")

    def test_signed_180_and_independent_policy(self):
        a, b = parent("fcc"), parent("bcc")
        rel = custom()
        half_turn = [[-1, 0, 0], [0, -1, 0], [0, 0, 1]]
        checked = evaluate(rel, a, b, half_turn)
        self.assertAlmostEqual(checked["rotation_error_deg"], 180)
        self.assertAlmostEqual(checked["plane_error_deg"], 0)
        self.assertEqual(checked["status"], "warning")
        self.assertEqual(evaluate(rel, a, b, [[-1,0,0],[0,1,0],[0,0,1]])["status"], "blocked")
        self.assertEqual(evaluate(rel, a, b, IDENTITY, tolerance_deg=math.nan)["status"], "blocked")

    @unittest.skipUnless(importlib.util.find_spec("pymatgen"), "materials interpreter needed for independent library comparison")
    def test_pymatgen_reciprocal_basis_and_symmop(self):
        import numpy as np
        from pymatgen.core import Lattice
        from pymatgen.core.operations import SymmOp
        a = parent("fcc")
        rows = [[2, 0, 0], [.8, 3, 0], [-.15, 1.2, 4]]
        b = deepcopy(a)
        for site in b["atomic_sites"]:
            site["cartesian_coordinates"] = cartesian(site["fractional_coordinates"], rows)
        b = record("inclined", "r1", "ideal", b["source"], rows, [True] * 3, b["atomic_sites"])
        rel = custom()
        rel["matrix"].update(plane=[1,-1,2], direction=[1,1,0])
        rel["precipitate"].update(plane=[1,2,3], direction=[-1,-1,1])
        result = evaluate(rel, a, b, None)
        operation = SymmOp.from_rotation_and_translation(result["ideal_rotation_matrix"])
        def physical(crystal, role):
            lat = Lattice(crystal["lattice_vectors"])
            normal = lat.reciprocal_lattice_crystallographic.get_cartesian_coords(role["plane"])
            direct = lat.get_cartesian_coords(role["direction"])
            return [arr / np.linalg.norm(arr) for arr in (normal, direct)]
        for lhs, rhs in zip(physical(a, rel["matrix"]), physical(b, rel["precipitate"])):
            self.assertTrue(np.allclose(lhs, operation.apply_rotation_only(rhs), atol=1e-12))


if __name__ == "__main__":
    unittest.main()
