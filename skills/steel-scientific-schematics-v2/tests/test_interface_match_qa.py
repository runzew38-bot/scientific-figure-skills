"""Identity, provenance and status gates on combined interface match reports."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

V2 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V2 / "scripts"))
from interface_adapter import digest
from interface_match_qa import NUMERICAL_CHECKS, assess_interface_match, assess_net_match

EXAMPLE = V2 / "examples/interface-adapter"


class MatchQAControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads((EXAMPLE / "records/coherent-t0-m0.json").read_bytes())
        cls.paths = {side: EXAMPLE / "inputs" / item["locator"]
                     for side, item in cls.record["source"]["inputs"].items()}
        cls.receipt = dict(candidate_id=cls.record["candidate_id"], output_sha256=cls.record["output_sha256"],
                           atom_lineage_sha256=digest(cls.record["atom_lineage"]),
                           parent_sha256={s: rec["sha256"] for s, rec in cls.record["source"]["inputs"].items()})
        # The numerical backends have their own physical tests. Here their
        # signed statuses exercise the integration logic independently.
        cls.receipt.update({key: {"status": "pass", "fixture": key} for key in NUMERICAL_CHECKS})

        eye = [[1., 0.], [0., 1.]]
        meta = {"reference_frame": {"ex": [1, 0, 0], "ey": [0, 1, 0], "normal": [0, 0, 1]}}
        cls.receipt["natural_mismatch"].update(meta, A0=eye, B0=eye, mapping_direction="A_to_B",
                                                deformation_gradient_F0=eye)
        cls.receipt["applied_strain"].update(meta, A0=eye, B0=eye, A1=eye, B1=eye,
            A=dict(mapping_direction="A0_to_A1", deformation_gradient_F=eye),
            B=dict(mapping_direction="B0_to_B1", deformation_gradient_F=eye))
        cls.receipt["residual_mismatch"].update(meta, A1=eye, B1=eye, mapping_direction="A1_to_B1",
                                                 deformation_gradient_F_res=eye)

    def test_inconsistent_tensor_chain_or_direction_blocks_individually_passing_receipts(self):
        for field, bad in (("mapping_direction", "B1_to_A1"), ("reference_frame", {"unit": "pixel"}),
                           ("deformation_gradient_F_res", [[1., .2], [0., 1.]])):
            with self.subTest(field=field):
                modified = deepcopy(self.receipt)
                modified["residual_mismatch"][field] = bad
                result = self.evaluate(modified)
                self.assertEqual(result["independent_recalculation_status"], "blocked")
                self.assertEqual(result["evidence"]["mapping_closure"]["status"], "blocked")
                self.assertEqual(result["match_status"], "blocked")

    def evaluate(self, receipt):
        return assess_interface_match(receipt, self.record, source_paths=self.paths)

    def test_complete_identity_binding_keeps_missing_unlike_reference_pending(self):
        result = self.evaluate(self.receipt)
        self.assertEqual(result["source_status"], "pass")
        self.assertEqual(result["independent_recalculation_status"], "pass")
        self.assertEqual(result["reference_distance_status"], "requires_confirmation")
        self.assertEqual(result["match_status"], "requires_confirmation")
        self.assertEqual(result["scientific_review"], "pending")

    def test_lineage_or_file_binding_from_another_candidate_blocks(self):
        for key, invalid in (("candidate_id", "other"), ("output_sha256", "1" * 64),
                             ("atom_lineage_sha256", "0" * 64), ("parent_sha256", {"A": "altered"})):
            with self.subTest(key=key):
                result = self.evaluate(dict(self.receipt, **{key: invalid}))
                self.assertEqual((result["source_status"], result["match_status"]), ("blocked", "blocked"))
                self.assertEqual(result["evidence"]["bindings"][key]["fresh"], invalid)

    def test_missing_observation_or_bare_pass_is_not_a_measurement(self):
        for receipt in (None, {}, {"status": "pass"}):
            result = self.evaluate(dict(self.receipt, applied_strain=receipt))
            self.assertEqual(result["applied_strain_status"], "requires_confirmation")
            self.assertIn("applied_strain", result["evidence"]["missing_or_invalid_receipts"])

    def test_failed_provider_comparison_cannot_be_overridden(self):
        bad = dict(self.receipt, independent_recalculation=dict(status="blocked", difference=0.1))
        self.assertEqual(self.evaluate(bad)["match_status"], "blocked")
        bad["independent_recalculation"] = dict(status="approved", difference=0)
        self.assertEqual(self.evaluate(bad)["independent_recalculation_status"], "blocked")

    def test_new_assessment_leaves_frozen_records_and_hard_failure_intact(self):
        old = json.loads((EXAMPLE / "records/sigma5.json").read_bytes())
        before = deepcopy(old)
        paths = {s: EXAMPLE / "inputs" / v["locator"] for s, v in old["source"]["inputs"].items()}
        result = assess_interface_match({}, old, source_paths=paths)
        self.assertEqual(result["match_status"], "blocked")
        self.assertEqual(old, before)

    def test_unbuilt_net_separates_numerical_match_from_geometry(self):
        receipt = {"status": "pass", "fixture": "net"}
        raw = assess_net_match(source=receipt, natural=receipt, supercell=receipt, recalculation=receipt)
        self.assertEqual(raw["supercell_status"], "pass")
        for key in ("applied_strain", "residual_mismatch", "cross_interface_geometry", "reference_distance"):
            self.assertEqual(raw[key + "_status"], "requires_confirmation")
        self.assertEqual(raw["scientific_review"], "pending")
        failed = assess_net_match(source=receipt, natural=receipt,
                                  supercell={"status": "blocked", "defect": "noninteger matrix"},
                                  recalculation=receipt)
        self.assertEqual(failed["match_status"], "blocked")


if __name__ == "__main__":
    unittest.main()
