"""Exact crystalline controls for the real, unrelaxed pymatgen GB adapter."""
import hashlib
import importlib.util
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gb_candidate import _candidates, generate_grain_boundary_candidate


# Same synthetic 4 Å conventional Cu control as the M3.2.1 audit. Input order
# deliberately differs from common FCC basis order, as do the stable IDs.
POSCAR = """synthetic cubic copper
1
4 0 0
0 4 0
0 0 4
Cu
4
Direct
0.5 0.5 0
0 0 0
0.5 0 0.5
0 0.5 0.5
"""
S3 = dict(axis=(1, 1, 1), angle=60, plane=(1, 1, 1))
S5 = dict(axis=(0, 0, 1), angle=math.degrees(2 * math.atan(1 / 3)), plane=(3, 1, 0))


def parent_from_file(poscar=POSCAR):
    from pymatgen.core import Structure
    from crystal_structure import record

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "POSCAR"
        path.write_bytes(poscar.encode("ascii"))
        source = Structure.from_file(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    ids = ("sEast", "sOrigin", "sUp", "sBack")
    source.add_site_property("parent_atom", ids)
    sites = [dict(atom_id=atom_id, species=[dict(element="Cu", occupancy=1)], atomic_radius="unknown",
                  fractional_coordinates=site.frac_coords.tolist(), cartesian_coordinates=site.coords.tolist())
             for atom_id, site in zip(ids, source, strict=True)]
    metadata = dict(origin="synthetic_fixture", locator="POSCAR", sha256=digest, adapter="pymatgen",
                    adapter_version="test", format="POSCAR")
    source_record = record("copper", "r1", "file_backed", metadata, source.lattice.matrix.tolist(),
                           [True] * 3, list(reversed(sites)))
    return dict(structure=source, record=source_record, sha256=digest)


@unittest.skipUnless(importlib.util.find_spec("pymatgen"), "pymatgen provider environment required")
class GrainBoundaryCandidateTests(unittest.TestCase):
    def test_actual_sigma3_and_sigma5_all_sites(self):
        import numpy as np

        parent = parent_from_file()
        for sigma, settings, count, plane_b, contact in (
                (3, S3, 48, [1, 1, 1], 2.82842373063409),
                (5, S5, 80, [3, -1, 0], 1.26491106406735)):
            with self.subTest(sigma=sigma):
                raw = generate_grain_boundary_candidate(parent, interface_id=f"gb{sigma}",
                                                        interface_revision="r1", **settings)
                structure = raw["structure"]
                self.assertEqual(raw["sigma"], sigma)
                self.assertEqual(raw["parameters"]["sigma_from_site_prop"], sigma)
                self.assertEqual(len(structure), count)
                self.assertEqual(raw["plane_b"], plane_b)
                self.assertEqual(raw["deletion_log"], [])
                distances = structure.distance_matrix
                np.fill_diagonal(distances, np.inf)
                self.assertAlmostEqual(float(distances.min()), contact, places=8)
                self.assert_replay(parent, raw)

    def assert_replay(self, parent, raw):
        import numpy as np

        lattice = parent["structure"].lattice.matrix
        full = raw["structure"].lattice.matrix
        entries = {s["atom_id"]: s for s in parent["record"]["atomic_sites"]}
        distinct = set()
        for actual, traced in zip(raw["structure"], raw["sites"], strict=True):
            side = traced["side"]
            transform = raw["transforms"][side]
            m = np.asarray(transform["matrix"])
            np.testing.assert_allclose(np.asarray(transform["full_period_matrix"]) @ lattice @ m.T, full,
                                       atol=1e-9)
            self.assertEqual(len(traced["candidates"]), 1)
            origin = traced["candidates"][0]
            distinct.add((side, origin["parent_atom_id"], tuple(origin["image_shift"])))
            frac = np.asarray(entries[origin["parent_atom_id"]]["fractional_coordinates"]) + origin["image_shift"]
            rebuilt = m @ (frac @ lattice) + transform["translation_angstrom"]
            self.assertLessEqual(np.linalg.norm(rebuilt - actual.coords), 2e-5)
        self.assertEqual(len(distinct), len(raw["structure"]))

    def test_nonzero_in_plane_translation_and_other_thickness(self):
        parent = parent_from_file()
        raw = generate_grain_boundary_candidate(parent, interface_id="gb-shift", interface_revision="r2",
                                                ab_shift=(-0.74, 1.27), expand_times=3, **S5)
        self.assertEqual(raw["parameters"]["ab_shift"], [-0.74, 1.27])
        self.assert_replay(parent, raw)

    def test_translated_parent_has_nonzero_edge_alignment(self):
        # Translate the real input basis before parsing. Its cut on the two
        # differently oriented lattices changes the edge correction in pymatgen.
        header = POSCAR.split("Direct\n")[0] + "Direct\n"
        parent = parent_from_file(header + "0.567 0.521 0.045\n0.067 0.021 0.045\n"
                                  "0.567 0.021 0.545\n0.067 0.521 0.545\n")
        raw = generate_grain_boundary_candidate(parent, interface_id="gb-cut", interface_revision="r1", **S5)
        correction = raw["parameters"]["pymatgen_c_adjust_fraction_of_half_c"]
        self.assertAlmostEqual(correction, -0.0021, places=8)
        self.assert_replay(parent, raw)

    def test_ambiguity_and_no_evidence_are_not_resolved_by_nearest(self):
        import numpy as np

        basis = {"sA": ("Cu", np.zeros(3)), "sB": ("Cu", np.array([1e-6, 0, 0])),
                 "sC": ("Ni", np.zeros(3))}
        matches = _candidates(np.array([1, -2, 3]), "Cu", basis, np.eye(3), 2e-5)
        self.assertEqual({m["parent_atom_id"] for m in matches}, {"sA", "sB"})
        self.assertEqual([m["image_shift"] for m in matches], [[1, -2, 3], [1, -2, 3]])
        self.assertEqual(_candidates(np.array([.1, .2, .3]), "Cu", basis, np.eye(3), 2e-5), [])

    def test_deletion_rejected_before_parent_is_read(self):
        with self.assertRaisesRegex(ValueError, "rm_ratio=0"):
            generate_grain_boundary_candidate(None, interface_id="gb", interface_revision="r1", rm_ratio=.7, **S3)


if __name__ == "__main__":
    unittest.main()
