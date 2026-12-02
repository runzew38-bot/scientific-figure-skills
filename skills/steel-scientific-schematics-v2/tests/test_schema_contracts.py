"""M1 contracts. Resolve schema IDs from the local registry only."""
import json
import re
import unittest
from copy import deepcopy
from pathlib import Path

try:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
except ModuleNotFoundError as error:
    if error.name not in {"jsonschema", "referencing"}:
        raise
    Draft202012Validator = None


ROOT = Path(__file__).resolve().parents[1]
DRAFT = "https://json-schema.org/draft/2020-12/schema"
RECORDS = {
    "mechanism": ("mechanism", "MechanismSpec"),
    "visual": ("visual-design", "VisualSpec"),
    "scene": ("scene", "SceneSpec"),
    "panels": ("panel-state", "PanelStateSpec"),
    "qa": ("qa-report", "QAReport"),
}
CASES = ("benchmark-db-assisted-mb", "benchmark-hydrogen-cracking")
FULL = unittest.skipUnless(Draft202012Validator, "Full validation requires jsonschema and referencing")


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys,
                      parse_constant=invalid_constant)


def fixture(name):
    return read_json(ROOT / "examples" / name / "fixture.json")


SCHEMAS = {
    key: read_json(ROOT / "schemas" / f"{stem}.schema.json")
    for key, (stem, _) in RECORDS.items()
}


def references(value):
    if isinstance(value, dict):
        if "$ref" in value:
            yield value["$ref"]
        for child in value.values():
            yield from references(child)
    elif isinstance(value, list):
        for child in value:
            yield from references(child)


class InterfaceTests(unittest.TestCase):
    def test_schema_identity(self):
        self.assertEqual(len(list((ROOT / "schemas").glob("*.json"))), 5)
        for key, (stem, title) in RECORDS.items():
            schema = SCHEMAS[key]
            self.assertEqual(schema["$schema"], DRAFT)
            self.assertTrue(schema["$id"].endswith(f"/{stem}.schema.json"))
            self.assertEqual(schema["title"], title)
            self.assertEqual(set(schema["properties"]), set(schema["required"]))

    def test_module_pipeline(self):
        mechanism, visual, scene, panels, qa = [title for _, title in RECORDS.values()]
        design = [mechanism, visual, scene, panels]
        pipeline = {
            "scientific-analysis": (["Brief"], [mechanism]),
            "mechanism-modeling": ([mechanism], [mechanism]),
            "visual-art-direction": (["Brief", mechanism], [visual]),
            "composition-design": ([mechanism, visual], [scene, panels]),
            "scientific-rendering": (design, ["Artifacts"]),
            "editorial-review": (design + ["Artifacts"], [qa]),
        }
        self.assertEqual({p.stem for p in (ROOT / "modules").glob("*.md")}, set(pipeline))
        available = {"Brief"}
        for name, (inputs, outputs) in pipeline.items():
            doc = (ROOT / "modules" / f"{name}.md").read_text(encoding="utf-8")
            block, = re.findall(r"```json\n(.*?)\n```", doc, re.S)
            interface = json.loads(block, object_pairs_hook=unique_keys)
            self.assertEqual(interface, {"inputs": inputs, "outputs": outputs})
            self.assertLessEqual(set(inputs), available)
            available.update(outputs)
            for stem, title in RECORDS.values():
                if title in inputs + outputs:
                    self.assertIn(f"(../schemas/{stem}.schema.json)", doc)
        self.assertIn(qa, available)


@FULL
class SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = Registry().with_resources(
            (s["$id"], Resource.from_contents(s)) for s in SCHEMAS.values()
        )
        cls.validators = {
            key: Draft202012Validator(schema, registry=cls.registry)
            for key, schema in SCHEMAS.items()
        }

    def test_meta_schemas_and_all_references(self):
        for schema in SCHEMAS.values():
            Draft202012Validator.check_schema(schema)
            resolver = self.registry.resolver(schema["$id"])
            for reference in references(schema):
                resolver.lookup(reference)

    def test_both_complete_bundles(self):
        for case in CASES:
            bundle = fixture(case)
            self.assertEqual(set(bundle), set(RECORDS))
            for key, validator in self.validators.items():
                with self.subTest(case=case, key=key):
                    validator.validate(bundle[key])

    def test_required_fields_and_closed_records(self):
        for key, record in fixture(CASES[0]).items():
            validator = self.validators[key]
            self.assertFalse(validator.is_valid(dict(record, typo=True)))
            for field in record:
                with self.subTest(key=key, field=field):
                    incomplete = record.copy()
                    del incomplete[field]
                    self.assertFalse(validator.is_valid(incomplete))

    def test_source_and_evidence_are_not_interchangeable(self):
        validator = self.validators["mechanism"]
        model = fixture(CASES[0])["mechanism"]
        source = model["sources"]["brief"]
        evidence = model["claim"]["evidence"]
        for field, value in [("type", "observed"), ("access", "proposed")]:
            original = source[field]
            source[field] = value
            self.assertFalse(validator.is_valid(model))
            source[field] = original
        for status in ("user_brief", "reviewed"):
            evidence["status"] = status
            self.assertFalse(validator.is_valid(model))
        evidence.update(status="reported", source_ids=[])
        self.assertFalse(validator.is_valid(model))

    def test_unknown_geometry_cannot_have_a_value(self):
        model = fixture(CASES[0])["mechanism"]
        for status in ("unknown", "requires_confirmation"):
            angle = model["constraints"]["angle"]
            angle["evidence"]["status"] = status
            angle["value"] = "invented"
            self.assertFalse(self.validators["mechanism"].is_valid(model))

    def test_visual_scope_and_style_reference(self):
        spec = fixture(CASES[0])["visual"]
        validator = self.validators["visual"]
        spec["style_references"] = [{"locator": "style-example", "purposes": ["linework"]}]
        validator.validate(spec)
        spec["style_references"][0]["purposes"] = ["evidence"]
        self.assertFalse(validator.is_valid(spec))
        spec["style_references"] = []
        spec["ai_assets"]["allowed"] = ["scientific_content"]
        self.assertFalse(validator.is_valid(spec))

    def test_scene_geometry_exclusive_and_reused_by_panel(self):
        bundle = fixture(CASES[1])
        scene = bundle["scene"]
        node = scene["objects"][0]
        node["geometry"]["svg_path"] = "M0 0 L1 1"
        self.assertFalse(self.validators["scene"].is_valid(scene))
        node["geometry"] = {"svg_path": "M0 0 L1 1"}
        self.validators["scene"].validate(scene)
        panels = bundle["panels"]
        for operation in ("modify", "add"):
            broken = deepcopy(panels)
            del broken["panels"][1][operation][0]["scientific_ids"]
            self.assertFalse(self.validators["panels"].is_valid(broken))
        for index, parent in ((0, "a"), (1, None)):
            broken = deepcopy(panels)
            broken["panels"][index]["parent"] = parent
            self.assertFalse(self.validators["panels"].is_valid(broken))

    def test_final_decision_gates(self):
        # Synthetic positive control. No review or output is attributed to either fixture.
        report = fixture(CASES[0])["qa"]
        report.update(checked_revision=report["revision"], decision="pass",
                      human_review="approved", unresolved_issues=[],
                      outputs=[{"path": "synthetic.svg", "sha256": "a" * 64}])
        for kind in ("scientific", "visual", "publication"):
            report[kind] = {"status": "pass", "findings": ["synthetic control"]}
        report["visual"]["score"] = 100
        validator = self.validators["qa"]
        validator.validate(report)
        self.assertFalse(validator.is_valid(dict(report, decision="pending")))
        unreviewed = fixture(CASES[0])["qa"]
        self.assertFalse(validator.is_valid(dict(unreviewed, decision="fail")))
        for kind in ("scientific", "visual", "publication"):
            for status in ("not_checked", "requires_confirmation", "fail"):
                with self.subTest(kind=kind, status=status):
                    changed = deepcopy(report)
                    changed[kind]["status"] = status
                    self.assertFalse(validator.is_valid(changed))
                    if status == "fail":
                        changed["decision"] = "pending"
                        self.assertFalse(validator.is_valid(changed))
                        changed["decision"] = "fail"
                        validator.validate(changed)
        for field, value in [
            ("hard_failures", ["severed scientific connection"]),
            ("unresolved_issues", ["unverified source"]),
            ("human_review", "pending"), ("human_review", "rejected"),
            ("outputs", []), ("outputs", [{"path": "missing-digest.svg"}]),
            ("checked_revision", None),
        ]:
            with self.subTest(field=field):
                changed = dict(report, **{field: value})
                self.assertFalse(validator.is_valid(changed))
                if field == "hard_failures":
                    self.assertFalse(validator.is_valid(dict(changed, decision="pending")))
                    validator.validate(dict(changed, decision="fail"))
