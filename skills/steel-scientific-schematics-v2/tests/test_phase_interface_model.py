"""Archival contracts, missing evidence and revision integrity; ordinary host Python."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from phase_interface_adapter import schematic_spec, store_resource
from phase_interface_model import assess_phase_interface, resolve_reference, verify_phase_binding


class PhaseContractTests(unittest.TestCase):
    def test_schematic_never_promotes_missing_registry(self):
        control = schematic_spec(interface_id="one",revision="2",matrix_phase="alpha",
                                 precipitate_phase="beta",locator="declared schematic")
        q = verify_phase_binding(control["spec"],control["resources"])
        self.assertEqual(q["classification"],"interface_only")
        self.assertEqual(q["status"],"requires_confirmation")
        self.assertIsNone(control["spec"]["atom_lineage_reference"])
        self.assertIsNone(control["spec"]["ZSL_candidate"])

    def test_stale_reference_or_changed_bound_report_rejected(self):
        resources = {}
        ref = store_resource(resources,"match","rev1","ZSLMatch",{"match_count":0})
        self.assertEqual(resolve_reference(ref,resources,"ZSLMatch")["match_count"],0)
        for key,value in (("revision","2"),("sha256","0"*64)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                resolve_reference(dict(ref,**{key:value}),resources)
        with self.assertRaises(ValueError):
            resolve_reference(ref,resources,"InterfaceCandidate")
        with self.assertRaises(ValueError):
            store_resource(resources,"match","rev2","ZSLMatch",{"match_count":10})
        c = schematic_spec(interface_id="one",revision="2",matrix_phase="a",precipitate_phase="b",locator="test")
        for key in ("spec","qa"):
            spec = deepcopy(c["spec"])
            if key == "spec":
                spec["revision"] = "3"
            else:
                spec["qa"]["classification"] = "incoherent_candidate"
            with self.assertRaises(ValueError):
                verify_phase_binding(spec,{})
        # A bounded search with zero hits is identifiable, but contains no positive registry observation.
        c["spec"]["ZSL_candidate"] = ref
        q = assess_phase_interface(c["spec"],resources)
        self.assertEqual(q["classification"],"interface_only")
        self.assertEqual(q["status"],"blocked")

    @unittest.skipUnless(find_spec("jsonschema"),"JSON Schema verifier unavailable on this interpreter")
    def test_local_schema_rejects_unversioned_refs_and_unbacked_atoms(self):
        from jsonschema import Draft202012Validator
        schema = json.loads((ROOT/"contracts"/"phase-interface-v1.schema.json").read_text(encoding="utf8"))
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        spec = schematic_spec(interface_id="one",revision="1",matrix_phase="a",precipitate_phase="b",
                              locator="test")["spec"]
        validator.validate(spec)
        for field,value in (("matrix_crystal",{"id":"p"}),("evidence_status","file_supported"),
                            ("candidate_reference",{"id":"m","revision":"1","sha256":"0"*64})):
            with self.subTest(field=field):
                self.assertTrue(list(validator.iter_errors(dict(spec,**{field:value}))))


if __name__ == "__main__":
    unittest.main()
