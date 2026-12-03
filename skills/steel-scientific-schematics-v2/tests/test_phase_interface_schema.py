"""Verify the PhaseInterfaceSpec v1 QA contract directly with JSON Schema 2020-12."""
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "examples/phase-precipitates/output/records"
sys.path.insert(0, str(ROOT / "scripts"))

from phase_interface_adapter import schematic_spec
from phase_interface_model import verify_phase_binding


class PhaseInterfaceSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = json.loads((ROOT / "contracts/phase-interface-v1.schema.json").read_bytes())
        if schema["$schema"] != Draft202012Validator.META_SCHEMA["$id"]:
            raise AssertionError("PhaseInterfaceSpec must declare Draft 2020-12")
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema)

    def setUp(self):
        self.spec = json.loads((RECORDS / "coherent.json").read_bytes())["spec"]

    def assert_violation(self, path, keyword):
        errors = {(tuple(e.absolute_path), e.validator) for e in self.validator.iter_errors(self.spec)}
        self.assertIn((path, keyword), errors)

    def test_complete_schematic_with_pending_review_is_valid(self):
        control = schematic_spec(interface_id="schema-test", revision="1", matrix_phase="A",
                                 precipitate_phase="B", locator="contract test")
        self.validator.validate(control["spec"])

    def test_qa_is_required_at_root(self):
        del self.spec["qa"]
        self.assert_violation((), "required")

    def test_other_v1_top_level_fields_remain_required(self):
        for field in self.spec.keys() - {"qa"}:
            with self.subTest(field=field):
                incomplete = self.spec.copy()
                del incomplete[field]
                self.assertTrue(any(e.validator == "required" and not e.absolute_path
                                    for e in self.validator.iter_errors(incomplete)))

    def test_empty_qa_is_invalid(self):
        self.spec["qa"] = {}
        self.assert_violation(("qa",), "required")

    def test_binding_digest_is_required(self):
        del self.spec["qa"]["record_binding_sha256"]
        self.assert_violation(("qa",), "required")

    def test_binding_digest_requires_64_lowercase_hex_digits(self):
        for value in ("a" * 63, "a" * 65, "A" * 64, "g" * 64):
            with self.subTest(value=value):
                self.spec["qa"]["record_binding_sha256"] = value
                self.assert_violation(("qa", "record_binding_sha256"), "pattern")

    def test_review_must_be_pending(self):
        self.spec["qa"]["scientific_review"] = "approved"
        self.assert_violation(("qa", "scientific_review"), "const")

    def test_invalid_overall_geometry_and_check_statuses(self):
        qa = self.spec["qa"]
        for field in ("status", "geometry_status"):
            with self.subTest(field=field):
                old = qa[field]
                qa[field] = "approved"
                self.assert_violation(("qa", field), "enum")
                qa[field] = old
        qa["checks"]["registry"]["status"] = "approved"
        self.assert_violation(("qa", "checks", "registry", "status"), "enum")

    def test_three_archived_phase_specs_validate_independently(self):
        for name in ("coherent", "semicoherent", "incoherent"):
            with self.subTest(name=name):
                archived = json.loads((RECORDS / f"{name}.json").read_bytes())
                self.validator.validate(archived["spec"])

    def test_runtime_binding_checks_content_as_well_as_presence(self):
        control = schematic_spec(interface_id="binding-test", revision="1", matrix_phase="A",
                                 precipitate_phase="B", locator="runtime binding test")
        spec, resources = control["spec"], control["resources"]
        self.assertEqual(verify_phase_binding(spec, resources), spec["qa"])
        edited = dict(spec, revision="2")
        self.validator.validate(edited)
        with self.assertRaises(ValueError):
            verify_phase_binding(edited, resources)
        del spec["qa"]
        with self.assertRaises(ValueError):
            verify_phase_binding(spec, resources)
