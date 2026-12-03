"""Independent controls for structural QA. All required controls run in stdlib Python."""
from copy import deepcopy
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from crystal_structure import cartesian, record
from interface_candidate_qa import CHECK_NAMES, _Cell, validate_interface_candidate


I = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def fixture(paths, species_a=None, species_b=None, b_height=2):
    """Two single-site cubic parent cells stacked along z, with known affine maps."""
    bulk = [[2, 0, 0], [0, 2, 0], [0, 0, 2]]
    output = [[2, 0, 0], [0, 2, 0], [0, 0, 4]]
    candidate = dict(source=dict(inputs={}, model_type="synthetic"), atom_lineage=[], deletion_log=[],
                     displacement_log=[], structure=dict(lattice_vectors=output, pbc=[True]*3, sites=[]),
                     mapping_status="resolved", generation_status="generated", scientific_review="pending",
                     interface_normal=[0, 0, 1])
    for side, z, species in (("A", 0, species_a), ("B", b_height, species_b)):
        species = species or [dict(element="Fe", occupancy=1)]
        path = paths[side]
        h = hashlib.sha256(path.read_bytes()).hexdigest()
        source = dict(origin="synthetic_fixture", locator=path.name, sha256=h, adapter="fixture",
                      adapter_version="1", format="fixture")
        candidate["source"]["inputs"][side] = dict(sha256=h)
        candidate.setdefault("pre_deletion_inventory", []).append(dict(side=side,parent_atom_id="parent",
                                                                       image_shift=[0,0,0]))
        base = dict(atom_id="parent", species=species, atomic_radius="unknown", fractional_coordinates=[0, 0, 0],
                    cartesian_coordinates=[0, 0, 0])
        candidate["crystal_" + side.lower()] = record(side, "1", "file_backed", source, bulk, [True]*3, [base])
        candidate["orientation_" + side.lower()] = deepcopy(I)
        candidate["interface_plane_" + side.lower()] = [0, 0, 1]
        tid = "transform-" + side
        candidate["transformation_" + side.lower()] = dict(matrix=deepcopy(I), orientation=deepcopy(I),
                translation_angstrom=[0, 0, z], supercell_matrix=deepcopy(I), transformation_id=tid)
        coords = dict(fractional=[0, 0, z/4], cartesian=[0, 0, z])
        initial = dict(fractional=[0, 0, 0], cartesian=[0, 0, 0])
        candidate["structure"]["sites"].append(dict(derived_atom_id=side, side=side, species=species,
                fractional_coordinates=coords["fractional"], cartesian_coordinates=coords["cartesian"]))
        candidate["atom_lineage"].append(dict(derived_atom_id=side, side=side, crystal_id=side, crystal_revision="1",
                parent_atom_id="parent", image_shift=[0, 0, 0], mapping_status="resolved", transformation_id=tid,
                atom_lineage_id="lineage-" + side, candidates=[dict(parent_atom_id="parent", image_shift=[0,0,0])],
                original_coordinates=initial, final_coordinates=coords, original_species=deepcopy(species),
                final_species=deepcopy(species), original_occupancy=[x["occupancy"] for x in species],
                final_occupancy=[x["occupancy"] for x in species], operation="translated" if z else "unchanged"))
        if z:
            candidate["displacement_log"].append(dict(derived_atom_id=side, transformation_id=tid,
                    from_coordinates=deepcopy(initial), to_coordinates=deepcopy(coords), delta_cartesian_angstrom=[0,0,z]))
    candidate["output_sha256"] = digest(candidate["structure"])
    return candidate


class CandidateQATests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = {side: Path(tmp.name)/(side + ".fixture") for side in ("A", "B")}
        for side, path in self.paths.items():
            path.write_bytes(side.encode())

    def validate(self, obj, **kwargs):
        return validate_interface_candidate(obj, source_paths=self.paths, **kwargs)

    def test_positive_control_including_all_fourteen_checks_and_read_only(self):
        mixed = [dict(element="Cu", occupancy=.6), dict(element="Ni", occupancy=.35)]
        c = fixture(self.paths, mixed, mixed)
        before = deepcopy(c)
        qa = self.validate(c)
        self.assertEqual(qa["status"], "pass", qa["checks"])
        self.assertEqual(c, before)
        self.assertEqual(len(qa["checks"]), 14)
        self.assertEqual(tuple(qa["checks"]), CHECK_NAMES)
        self.assertEqual(qa["checks"]["cell_volume"]["computed_angstrom3"], 16)
        self.assertEqual(qa["checks"]["cross_interface_distances"]["minimum_pair"]["distance_angstrom"], 2)
        self.assertEqual(qa["short_contacts"], [])

    def test_heteroelement_reference_unknown_without_an_observed_pair(self):
        c = fixture(self.paths, species_b=[dict(element="Zn", occupancy=.75)])
        qa = self.validate(c)
        self.assertEqual(qa["status"], "requires_confirmation")
        unknown, = qa["checks"]["cross_interface_distances"]["unknown_species_pairs"]
        self.assertEqual(unknown["elements"], ["Fe", "Zn"])
        self.assertEqual(unknown["status"], "unknown")
        self.assertEqual(qa["short_contacts"], [])

    def test_periodic_short_contact_retains_both_source_and_output_image_offsets(self):
        c = fixture(self.paths, b_height=3.7)
        qa = self.validate(c)
        self.assertEqual(qa["status"], "blocked")
        item, = qa["short_contacts"]
        self.assertEqual(item["pair_pbc_shift"], [0, 0, -1])
        self.assertAlmostEqual(item["distance_angstrom"], .3)
        self.assertEqual(item["first"]["side"], "A")
        self.assertEqual(item["second"]["derived_atom_id"], "B")
        self.assertEqual(item["second"]["parent_image_shift"], [0, 0, 0])
        self.assertEqual(item["reference_distance_angstrom"], 2)
        self.assertAlmostEqual(item["threshold_angstrom"], 1.5)

    def test_coincident_independent_of_species_reference_or_wrap(self):
        c = fixture(self.paths, species_b=[dict(element="Zn", occupancy=1)], b_height=4)
        qa = self.validate(c)
        self.assertEqual(qa["checks"]["overlap"]["status"], "blocked")
        item, = qa["short_contacts"]
        self.assertEqual(item["distance_angstrom"], 0)
        self.assertEqual(item["reference_status"], "unknown")
        self.assertEqual(item["pair_pbc_shift"], [0, 0, -1])

    def test_advisory_band_between_bulk_relative_thresholds(self):
        c = fixture(self.paths, b_height=1.65)
        qa = self.validate(c)
        self.assertEqual(qa["status"], "warning")
        self.assertEqual(qa["checks"]["cross_interface_distances"]["status"], "warning")
        self.assertFalse(qa["short_contacts"])

    def test_corrupt_polar_orientation_or_resolved_identity_witness(self):
        c = fixture(self.paths)
        bad_rotation = [[0,-1,0],[1,0,0],[0,0,1]]
        c["orientation_a"] = c["transformation_a"]["orientation"] = bad_rotation
        self.assertEqual(self.validate(c)["checks"]["orientations"]["status"], "blocked")
        c = fixture(self.paths)
        c["atom_lineage"][1]["candidates"][0]["image_shift"][0] = 7
        c["atom_lineage"][0]["original_occupancy"] = [.75]
        qa = self.validate(c)
        self.assertEqual(qa["checks"]["atom_sources"]["status"], "blocked")
        self.assertEqual(qa["checks"]["species_occupancies"]["status"], "blocked")

    def test_reconciles_predeletion_inventory_and_checks_missing_baseline(self):
        c = fixture(self.paths)
        del c["pre_deletion_inventory"]
        self.assertEqual(self.validate(c)["checks"]["deletions"]["status"], "requires_confirmation")
        c = fixture(self.paths)
        c["pre_deletion_inventory"].append(dict(side="A",parent_atom_id="parent",image_shift=[3,0,0]))
        self.assertEqual(self.validate(c)["checks"]["deletions"]["status"], "blocked")
        c["deletion_log"].append(dict(side="A",parent_atom_id="parent",image_shift=[3,0,0],reason="fixture removal"))
        self.assertEqual(self.validate(c)["checks"]["deletions"]["status"], "pass")

    def test_read_actual_input_bytes_and_recompute_output_digest(self):
        c = fixture(self.paths)
        self.paths["B"].write_bytes(b"changed source")
        c["structure"]["sites"][0]["side"] = "B"
        qa = self.validate(c)
        self.assertEqual(qa["checks"]["sha256"]["status"], "blocked")
        self.assertNotEqual(qa["checks"]["sha256"]["evidence"]["B"]["declared"],
                            qa["checks"]["sha256"]["evidence"]["B"]["independently_hashed_bytes"])
        self.assertNotEqual(qa["checks"]["sha256"]["evidence"]["output"]["canonical_structure_digest"],
                            c["output_sha256"])
        self.assertEqual(validate_interface_candidate(fixture(self.paths))["checks"]["sha256"]["status"],
                         "requires_confirmation")

    def test_corrupt_affine_occupancies_logs_normal_cell_and_duplicate_id(self):
        for check, edit in (
            ("transformations", lambda c: c["transformation_b"].update(translation_angstrom=[.1,0,2])),
            ("orientations", lambda c: c["orientation_b"][0].__setitem__(0,-1)),
            ("species_occupancies", lambda c: c["atom_lineage"][0]["original_species"][0].update(occupancy=.5)),
            ("interface_normal", lambda c: c.update(interface_plane_a=[1,0,0])),
            ("interface_normal", lambda c: c.update(interface_normal=[0,0,.8])),
            ("coordinate_frames", lambda c: c["crystal_b"]["coordinate_system"].update(basis="unknown")),
            ("cell_volume", lambda c: c["structure"].update(volume_angstrom3=15)),
            ("displacements", lambda c: c["displacement_log"].clear()),
            ("displacements", lambda c: c["displacement_log"][0].update(delta_cartesian_angstrom=[1,1,1])),
            ("deletions", lambda c: c["deletion_log"].append(dict(side="A",parent_atom_id="parent",
                    image_shift=[0,0,0],reason="fixture"))),
            ("atom_ids", lambda c: c["structure"]["sites"][1].update(derived_atom_id="A")),
            ("atom_sources", lambda c: c["source"].update(model_type="experimental")),
        ):
            with self.subTest(check=check, edit=edit):
                c = fixture(self.paths)
                edit(c)
                self.assertEqual(self.validate(c)["checks"][check]["status"], "blocked")

    def test_distinguishes_ambiguous_unresolved_from_resolved(self):
        for state in ("ambiguous", "unresolved"):
            c = fixture(self.paths)
            c["mapping_status"] = state
            c["atom_lineage"][0].update(mapping_status=state, parent_atom_id=None,image_shift=None,
                    atom_lineage_id=None, original_species=None,original_coordinates=None,
                    original_occupancy=None, candidates=([dict(parent_atom_id="parent",image_shift=[0,0,k])
                                                          for k in (0,1)] if state == "ambiguous" else []))
            self.assertEqual(self.validate(c)["status"], "requires_confirmation")

    def test_skew_cell_uses_exact_pbc_with_axis_mask_and_nonzero_self_image(self):
        rows = [[2,0,0],[20,.5,0],[0,0,4]]
        for mask in ([True]*3,[True,False,True],[False,True,False]):
            cell = _Cell(dict(lattice_vectors=rows,pbc=mask))
            f = [.46,.46,.08]
            choices = [range(-12,13) if flag else [0] for flag in mask]
            expected = min((math.hypot(*cartesian([x+y for x,y in zip(f,offset)],rows)),offset)
                           for offset in itertools.product(*choices))
            distance, image = cell.nearest(f)
            self.assertAlmostEqual(distance, expected[0])
            self.assertEqual(tuple(image), expected[1])
        cell = _Cell(dict(lattice_vectors=rows,pbc=[True]*3))
        distance, offset = cell.nearest([0,0,0],exclude_origin=True)
        self.assertEqual(distance,.5)
        self.assertEqual(abs(offset[0]),10)

    def test_image_budget_bounds_nearly_singular_positive_cell_without_certifying_distances(self):
        c = fixture(self.paths)
        # Both a and b have length ~2 but (a-b) is only 1e-9. The reciprocal
        # bounds for the initial self-image candidate would cover >10^18 trials.
        c["structure"]["lattice_vectors"][1] = [2, 1e-9, 0]
        c["output_sha256"] = digest(c["structure"])
        qa = self.validate(c, max_image_shifts_per_pair=200)
        self.assertGreater(qa["checks"]["cell_volume"]["computed_angstrom3"], 0)
        self.assertEqual(qa["status"], "requires_confirmation")
        for check in ("overlap","cross_interface_distances"):
            finding, = qa["checks"][check]["findings"]
            self.assertEqual(finding["status"], "requires_confirmation")
            self.assertEqual(finding["coverage"], "incomplete")
            self.assertGreater(finding["required_image_trials"], 200)
            self.assertEqual(finding["maximum_image_trials"], 200)
            self.assertEqual(finding["derived_atom_ids"], ["A","A"])
            self.assertNotIn("minimum_pair", qa["checks"][check])
        self.assertEqual(self.validate(fixture(self.paths), max_image_shifts_per_pair=200)["status"], "pass")


if __name__ == "__main__":
    unittest.main()
