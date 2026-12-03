"""Real pymatgen controls with M3.3.1 lineage and M3.3.2 net reconstruction."""
from copy import deepcopy
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from grain_boundary_adapter import generate_controls, spec_from_candidate
from grain_boundary_model import CHECKS, build_grain_boundary, verify_record_binding

INPUT = ROOT/"examples/interface-adapter/inputs/synthetic-substrate.vasp"
PATHS = {"A":INPUT,"B":INPUT}


@unittest.skipUnless(importlib.util.find_spec("pymatgen"), "requires qualified materials environment")
class ProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls=generate_controls(INPUT.parent)

    def test_actual_four_controls_and_three_independent_sigma_witnesses(self):
        for name, sigma, character, count in (("sigma3",3,"twist",48),("sigma5",5,"symmetric_tilt",80),
                ("extra-tilt",13,"symmetric_tilt",104),("twist",5,"twist",80)):
            with self.subTest(name=name):
                s,c=self.controls[name]
                verify_record_binding(s,c)
                q,g=s["qa"]["checks"],s["qa"]["geometry"]
                self.assertEqual(tuple(q),CHECKS)
                self.assertEqual((g["sigma"],g["boundary_character"],len(c["atom_lineage"])),(sigma,character,count))
                self.assertEqual(q["sigma"]["independent"]["index"],sigma)
                self.assertEqual(q["sigma"]["provider_values"],[sigma,sigma])
                self.assertEqual(q["atom_deletions"]["logged"],0)
                for key in ("atom_identity","periodic_images","lattice_matching","source_integrity","revision_consistency"):
                    self.assertEqual(q[key]["status"],"pass",q[key])
                self.assertEqual(q["termination"]["status"],"requires_confirmation")
                self.assertEqual(s["qa"]["scientific_review"],"pending")
                self.assertEqual(s["source"]["kind"],"ideal_model")
                lm=q["lattice_matching"]
                self.assertIn("deformation_gradient_F_res",lm["residual_mismatch"])
                for side in "AB":
                    self.assertEqual(lm["side_witnesses"][side]["fit_rank"],3)
                for k in ("rotation_angle","rotation_axis","boundary_planes","interface_normal"):
                    self.assertEqual(q[k]["status"],"pass")
                if importlib.util.find_spec("jsonschema"):
                    from jsonschema import Draft202012Validator
                    validator=Draft202012Validator(json.loads((ROOT/"contracts/grain-boundary-v1.schema.json").read_text()))
                    validator.validate(s)

    def test_historical_sigma5_anomaly_and_archived_structures_preserved(self):
        for name in ("sigma3","sigma5"):
            old=json.loads((ROOT/f"examples/interface-adapter/records/{name}.json").read_text())
            s,c=self.controls[name]
            self.assertEqual(old["candidate_id"],c["candidate_id"])
            self.assertEqual(old["output_sha256"],c["output_sha256"])
            self.assertEqual(old["atom_lineage"],c["atom_lineage"])
        q=self.controls["sigma5"][0]["qa"]
        contacts=q["checks"]["cross_boundary_contacts"]
        self.assertEqual(contacts["status"],"blocked")
        self.assertEqual(contacts["archived_count"],4)
        self.assertAlmostEqual(contacts["minimum_pair"]["distance_angstrom"],1.26491106406735,places=8)
        self.assertEqual(q["checks"]["atom_deletions"]["receipt"]["side_counts"]["A"]["removed"],0)

    def test_fcc_twin_alternative_is_same_lattice_under_proper_cubic_symmetry(self):
        import numpy as np
        s,c=self.controls["sigma3"]
        g=s["qa"]["geometry"]
        self.assertTrue(g["twin_geometry"])
        self.assertAlmostEqual(abs(np.dot(g["axis_lab"],g["boundary_normal_lab"])),1)
        alt=g["symmetry"]["equivalent_symmetric_tilt"]
        self.assertAlmostEqual(alt["angle_deg"],70.5287793655)
        op=np.asarray(alt["proper_cubic_reindex_B"])
        np.testing.assert_allclose(op@op.T,np.eye(3))
        self.assertAlmostEqual(np.linalg.det(op),1)
        self.assertEqual(sorted(abs(v) for v in alt["axis_uvw_A"]),[0,1,1])
        self.assertAlmostEqual(np.dot(alt["axis_lab"],g["boundary_normal_lab"]),0)
        np.testing.assert_allclose(np.array(c["orientation_b"])@op@np.array(c["orientation_a"]).T,alt["matrix_lab"])
        self.assertTrue(g["symmetry"]["mirror_lattice_equivalence"])

    def test_sigma_alone_does_not_identify_a_plane_character_or_twin(self):
        for key,edit,check in (("sigma3",{"boundary_type":"symmetric_tilt"},"boundary_planes"),
                               ("sigma5",{"boundary_type":"twist"},"boundary_planes"),
                               ("twist",{"sigma_value":3},"sigma"),
                               ("twist",{"boundary_type":"fcc_sigma3_twin"},"boundary_planes"),
                               ("sigma3",{"termination":{"selection":"unknown","chemical_termination":"inferred from Sigma"}},"termination")):
            s,c=self.controls[key]
            changed=dict(s,**edit)
            with self.assertRaises(ValueError):
                verify_record_binding(changed,c)
            self.assertEqual(build_grain_boundary(changed,c,source_paths=PATHS)["checks"][check]["status"],"blocked")

    def test_missing_characterization_and_synthetic_source_cannot_be_promoted(self):
        s,c=self.controls["sigma3"]
        fields=("grain_boundary_id","revision","grain_a_orientation","grain_b_orientation","plane_a","plane_b","interface_normal")
        data=json.dumps(dict({k:s[k] for k in fields},method="test-only nominal description",structure=c["structure"])).encode()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"synthetic.json"
            path.write_bytes(data)
            promoted=spec_from_candidate(c,boundary_type="fcc_sigma3_twin",source_paths=dict(PATHS,characterization=path),
                    characterization=dict(locator=path.name,method="test-only nominal description",sha256=sha256(data).hexdigest()))
            self.assertEqual(promoted["qa"]["checks"]["source_integrity"]["status"],"blocked")
            self.assertEqual(build_grain_boundary(promoted,c,source_paths=PATHS)["checks"]["source_integrity"]["status"],
                             "requires_confirmation")

    def test_tampered_atom_identity_and_revision_invalidate_bindings(self):
        s,c=self.controls["twist"]
        altered=deepcopy(c)
        altered["atom_lineage"][0]["parent_atom_id"]="missing-parent"
        q=build_grain_boundary(s,altered,source_paths=PATHS)["checks"]
        self.assertEqual(q["atom_identity"]["status"],"blocked")
        self.assertEqual(q["revision_consistency"]["status"],"blocked")
        self.assertEqual(q["source_integrity"]["status"],"blocked")
        with self.assertRaises(ValueError):
            verify_record_binding(s,altered)

    def test_plane_guide_belongs_to_actual_layers_not_a_synthetic_position(self):
        import numpy as np
        for s,c in self.controls.values():
            g=s["qa"]["geometry"]
            normal=np.array(g["boundary_normal_lab"])
            low,high=g["side_order_low_to_high"]
            coords={side:[normal@p["cartesian_coordinates"] for p in c["structure"]["sites"] if p["side"]==side]
                    for side in (low,high)}
            mid=(max(coords[low])+min(coords[high]))/2
            self.assertAlmostEqual(mid,g["plane_offset_angstrom"])
            self.assertAlmostEqual(mid,normal@g["plane_point_lab_angstrom"])

    def test_lattice_match_reads_emitted_coordinates_independently_of_lineage(self):
        s,c=self.controls["sigma5"]
        # Reload as an archived JSON consumer would. The in-process provider
        # can share coordinate lists between a site and its lineage receipt.
        altered=json.loads(json.dumps(c))
        altered["structure"]["sites"][0]["cartesian_coordinates"][0]+=.03
        q=build_grain_boundary(s,altered,source_paths=PATHS)["checks"]
        self.assertEqual(q["lattice_matching"]["status"],"blocked")
        self.assertIn("Emitted atom",q["lattice_matching"]["reason"])


if __name__=="__main__":
    unittest.main()
