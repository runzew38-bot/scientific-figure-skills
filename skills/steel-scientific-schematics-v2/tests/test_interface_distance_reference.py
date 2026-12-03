"""Controls for cross-boundary screening. All tests use local synthetic data only."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from crystal_structure import cartesian
from interface_candidate_qa import validate_interface_candidate
from interface_distance_reference import audit_distance_references
from test_interface_candidate_qa import fixture


def archived(name):
    return json.loads((ROOT / "examples/interface-adapter/records" / (name + ".json")).read_bytes())


def occupant(e, f=1):
    return [{"element": e, "occupancy": f}]


class DistanceReferences(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.paths = {s: self.directory / s for s in "AB"}
        for s, path in self.paths.items():
            path.write_bytes(s.encode())

    def with_qa(self, c):
        c["candidate_id"] = "synthetic-distance-control"
        c["qa"] = validate_interface_candidate(c, source_paths=self.paths)
        c["qa_status"] = c["qa"]["status"]
        return c

    def test_frozen_grain_boundaries_and_missing_cu_ni(self):
        for name, status, ref, n in (("sigma3","pass","pass",576), ("sigma5","blocked","pass",1600),
                                    ("coherent-t0-m0","requires_confirmation","requires_confirmation",16)):
            with self.subTest(name=name):
                c = archived(name)
                before = deepcopy(c)
                audit = audit_distance_references(c)
                self.assertEqual((audit["status"], audit["reference_distance_status"]), (status,ref))
                self.assertEqual(audit["cross_interface_geometry_status"], status)
                self.assertEqual((audit["cross_pairs_evaluated"], audit["expected_cross_pairs"]), (n,n))
                self.assertTrue(audit["exact_cross_pairs_complete"])
                self.assertEqual(c, before)
                stats, = audit["pair_statistics"]
                contact = audit["contacts"][stats["closest_contact_id"]]
                self.assertAlmostEqual(contact["distance_angstrom"],
                    c["qa"]["checks"]["cross_interface_distances"]["minimum_pair"]["distance_angstrom"])
                self.assertEqual(audit["parent_conditions"]["A"]["temperature_K"], "unknown")
                self.assertEqual(audit["scientific_review"], "pending")
                if name == "sigma5":
                    self.assertEqual(stats["decision_counts"]["blocked"], 4)
                    self.assertEqual(stats["decision_counts"]["warning"], 4)
                    self.assertEqual(len(audit["contacts"]), 8)
                    self.assertTrue(any(any(row["pair_pbc_shift"]) for row in audit["contacts"].values()))
                    self.assertEqual(audit["policy"]["short_contact_ratio"], c["qa"]["policy"]["short_contact_ratio"])
                elif name.startswith("coherent"):
                    self.assertEqual(stats["reference_states"], {"missing":16})
                    self.assertFalse(audit["reference_evidence"])
                    self.assertEqual([g["elements"] for g in audit["parent_pair_inventory"]], [["Cu","Cu"], ["Ni","Ni"]])
                else:
                    self.assertEqual(len(audit["contacts"]), 1)
                    self.assertTrue(all(e["kind"] == "endpoint_local_parent_pair"
                                        for e in audit["reference_evidence"].values()))
                json.dumps(audit, allow_nan=False)

    def test_periodic_short_contact_with_provenance(self):
        c = self.with_qa(fixture(self.paths, b_height=3.7))
        d = audit_distance_references(c)
        contact, = d["contacts"].values()
        self.assertEqual(d["status"], "blocked")
        self.assertEqual(contact["pair_pbc_shift"], [0,0,-1])
        self.assertAlmostEqual(contact["distance_angstrom"], .3)
        self.assertEqual(contact["first"]["derived_atom_id"], "A")
        self.assertEqual(contact["second"]["parent_atom_id"], "parent")
        check, = contact["comparisons"]
        self.assertEqual(check["short_threshold_angstrom"], 1.5)
        for key in check["reference_ids"]:
            ref = d["reference_evidence"][key]
            self.assertTrue(any(ref["pair_pbc_shift"]))
            self.assertEqual(d["parent_conditions"][ref["side"]]["source_sha256"],
                             c["source"]["inputs"][ref["side"]]["sha256"])

    def test_partial_occupancy_and_occupancy_mismatch(self):
        mixed = occupant("Cu", .65) + occupant("Ni", .35)
        c = self.with_qa(fixture(self.paths, mixed, mixed))
        audit = audit_distance_references(c)
        self.assertEqual(audit["status"], "requires_confirmation")
        stats = next(s for s in audit["pair_statistics"] if s["elements"] == ["Cu","Ni"])
        self.assertEqual(stats["reference_states"], {"conditional":2})
        self.assertTrue(all(e["endpoint_species"][0] == mixed for e in audit["reference_evidence"].values()))
        c["atom_lineage"][0]["original_species"] = occupant("Cu")
        self.assertEqual(audit_distance_references(c)["status"], "blocked")

    def test_unlike_parent_reference_requires_observed_neighbor(self):
        c = fixture(self.paths, occupant("Cu"), occupant("Ni"))
        pa = c["crystal_a"]
        pa["atomic_sites"].append(dict(atom_id="other", atomic_radius="unknown", species=occupant("Ni"),
                                      fractional_coordinates=[0,0,.5], cartesian_coordinates=[0,0,1]))
        self.with_qa(c)
        audit = audit_distance_references(c)
        self.assertEqual(audit["status"], "pass")
        ref, = audit["reference_evidence"].values()
        self.assertEqual((ref["neighbor_atom_id"], ref["neighbor_element"], ref["distance_angstrom"]), ("other","Ni",1))
        pa["source"]["origin"] = "unverified"
        self.assertEqual(audit_distance_references(c)["status"], "requires_confirmation")

    def external_control(self):
        c = fixture(self.paths, occupant("Cu"), occupant("Ni"))
        basis = [[0,0,0], [.37,.18,.42], [.13,.44,.49]]
        # Generic three-point motif is P1 for both unary parents and the ordered toy source.
        for side, element, center in (("a","Cu",0),("b","Ni",1)):
            p = c["crystal_" + side]
            p["source"].update(temperature_K=300, interface_symmetry_candidate=dict(number=1,
                    symprec_angstrom=1e-5, angle_tolerance_deg=.01, version="test", type_convention="occupied sites", applied_to_coordinates=False))
            for i in range(3):
                if i != center:
                    f = [(x-y)%1 for x,y in zip(basis[i],basis[center])]
                    p["atomic_sites"].append(dict(atom_id="other"+str(i), species=occupant(element),
                            atomic_radius="unknown", fractional_coordinates=f, cartesian_coordinates=cartesian(f,p["lattice_vectors"])))
        self.with_qa(c)
        src = dict(version="periodic-pair-source/1", origin="synthetic_fixture", source_locator="test fixture",
                source_location="explicit three-site periodic control", temperature_K=300, space_group_number=1,
                structural_conditions="unstrained generic three-site periodic motif",
                symmetry_basis="three generic occupied coordinates, identity symmetry only", length_unit="angstrom",
                lattice_vectors=c["crystal_a"]["lattice_vectors"], pbc=[True]*3,
                atomic_sites=[dict(atom_id=e, species=occupant(e), fractional_coordinates=f)
                              for e,f in zip(("Cu","Ni","Al"), basis)])
        spec = dict(candidate_id=c["candidate_id"], output_sha256=c["output_sha256"], elements=["Cu","Ni"],
                    element_site_ids=["Cu","Ni"], scope="isostructural_bulk_pair_screen",
                    applicability_reason="Synthetic control compares two sites with the same periodic geometric motif.")
        return c, src, spec

    def pinned(self, src, spec, name="external"):
        path = self.directory / (name + ".json")
        path.write_text(json.dumps(src), encoding="utf-8")
        return dict(spec, path=path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def test_traceable_external_pair_and_conflict(self):
        c, src, spec = self.external_control()
        one = self.pinned(src, spec)
        before = deepcopy(c)
        audit = audit_distance_references(c, external_references=[one])
        self.assertEqual(audit["status"], "pass", audit["issues"])
        self.assertEqual(c, before)
        self.assertEqual(audit["baseline"]["archived_status"], "requires_confirmation")
        ref, = audit["reference_evidence"].values()
        self.assertEqual(ref["record_sha256"], one["sha256"])
        self.assertEqual(ref["target_parent_site_ids"]["B"]["Ni"], ["parent"])
        self.assertAlmostEqual(ref["distance_angstrom"], sum(x*x for x in [.74,.36,.84])**.5)
        src["lattice_vectors"] = [[1.9,0,0],[0,1.9,0],[0,0,1.9]]
        two = self.pinned(src, spec, "second")
        audit = audit_distance_references(c, external_references=[one,two])
        self.assertEqual(audit["status"], "requires_confirmation")
        self.assertEqual(audit["pair_statistics"][0]["reference_states"], {"conflicting":1})
        self.assertEqual(len(audit["reference_evidence"]), 2)

    def test_external_rejections_preserve_missing_status(self):
        c, src, spec = self.external_control()
        for name, change in (
                ("temperature",lambda s,d: s.update(temperature_K="unknown")),
                ("provenance",lambda s,d: s.update(source_location="unknown")),
                ("units",lambda s,d: s.update(length_unit="nm")),
                ("symmetry",lambda s,d: s.update(space_group_number=225)),
                ("motif",lambda s,d: s["atomic_sites"][2].update(fractional_coordinates=[.3,.4,.5])),
                ("site mismatch",lambda s,d: d.update(element_site_ids=["Al","Ni"])),
                ("scope",lambda s,d: d.update(output_sha256="other candidate")),
                ("occupancy",lambda s,d: s["atomic_sites"][0].update(species=occupant("Cu",.5))),
                ("unsupported radius",lambda s,d: s.update(version="atomic-radii")),
                ("missing ancestry",lambda s,d: s.update(origin="unverified")),
                ("nonbulk",lambda s,d: s.update(pbc=[True,True,False])),
                ("unlike",lambda s,d: d.update(elements=["Cu","Cu"]))):
            with self.subTest(name=name):
                s, d = deepcopy(src), deepcopy(spec)
                change(s,d)
                audit = audit_distance_references(c, external_references=[self.pinned(s,d)])
                self.assertEqual(audit["status"], "requires_confirmation")
                self.assertEqual(audit["pair_statistics"][0]["reference_states"], {"missing":1})
                self.assertTrue(audit["issues"])
        d = self.pinned(src,spec)
        d["sha256"] = "0" * 64
        self.assertIn("digest mismatch", audit_distance_references(c,external_references=[d])["issues"][0]["reason"])

    def test_invalid_symmetry_provenance_cannot_qualify_external_distance(self):
        c, src, spec = self.external_control()
        c["crystal_a"]["source"]["interface_symmetry_candidate"]["symprec_angstrom"] = -1
        audit = audit_distance_references(c, external_references=[self.pinned(src,spec)])
        self.assertEqual(audit["status"], "requires_confirmation")
        self.assertIn("tolerances", audit["issues"][0]["reason"])

    def test_conflicting_local_baselines_do_not_downgrade_periodic_short_contacts(self):
        c = fixture(self.paths, b_height=3.7)
        p = c["crystal_b"]
        p["lattice_vectors"] = [[2.5,0,0],[0,2.5,0],[0,0,2.5]]
        p["lattice_parameters"].update(a=2.5,b=2.5,c=2.5)
        self.with_qa(c)
        audit = audit_distance_references(c)
        self.assertEqual(audit["reference_distance_status"], "requires_confirmation")
        self.assertEqual(audit["status"], "blocked")
        group, = audit["pair_statistics"]
        cid, = group["flagged_contact_ids"]
        check, = audit["contacts"][cid]["comparisons"]
        self.assertEqual(check["blocking_qa_receipts"], ["archived", "fresh"])
        self.assertEqual((check["reference_state"], check["status"]), ("conflicting", "blocked"))

    def test_image_search_budget_never_certifies_partial_coverage(self):
        c = self.with_qa(fixture(self.paths))
        c["qa"]["policy"]["max_image_shifts_per_pair"] = 1
        audit = audit_distance_references(c)
        self.assertEqual(audit["status"], "requires_confirmation")
        self.assertFalse(audit["exact_cross_pairs_complete"])
        self.assertEqual(audit["issues"][0]["maximum_image_trials"], 1)

    def test_archived_block_and_archived_digest_protected(self):
        c = self.with_qa(fixture(self.paths))
        c["qa"]["checks"]["cross_interface_distances"]["status"] = "blocked"
        self.assertEqual(audit_distance_references(c)["status"], "blocked")
        c = self.with_qa(fixture(self.paths))
        c["qa"]["checks"]["sha256"]["evidence"]["output"]["canonical_structure_digest"] = "0"*64
        self.assertEqual(audit_distance_references(c)["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
