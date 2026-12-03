"""M1.1 positive and negative controls. All numeric science inputs here are synthetic."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy

from test_schema_contracts import CASES, FULL, fixture, passing_report, style_reference
from validate_bundle import panel_states, read_json, validate_bundle, validators


def node(bundle, name):
    return next(n for n in bundle["scene"]["objects"] if n["id"] == name)


def add_node(bundle, item):
    bundle["scene"]["objects"].append(item)
    bundle["panels"]["panels"][0]["inherit"].append(item["id"])


def synthetic_approval():
    bundle = fixture(CASES[0])
    bundle["qa"] = passing_report()
    for record in bundle.values():
        record["figure_id"] = "synthetic"
    bundle["scene"]["component_registry"][0]["component_id"] = "test_shape"
    for item in bundle["scene"]["objects"]:
        if item["node_type"] == "component":
            item["geometry"]["component"] = "test_shape"
    return bundle


@FULL
class AuditContractTests(unittest.TestCase):
    def setUp(self):
        self.bundle = fixture(CASES[0])
        _, self.check = validators()

    def invalid_field(self, kind, record, target, key, value):
        saved = target[key]
        target[key] = value
        try:
            self.assertFalse(self.check[kind].is_valid(record), key)
        finally:
            target[key] = saved

    def test_typed_science_and_located_source(self):
        model = self.bundle["mechanism"]
        source = model["sources"]["brief"]
        source.update(type="publication", locator="synthetic publication")
        source["metadata"].update(title="Control", authors=["Example"], year=2020,
                                  identifier="test-only", location={"page": "4", "figure": "2", "panel": "b"})
        material = model["context"]["material"]
        material.update(value="synthetic sample", evidence={"status": "reported", "source_ids": ["brief"]})
        validate_bundle(self.bundle)
        for target, key, value in [
            (source["metadata"], "location", {}), (source, "metadata", None),
            (model["objects"]["db"], "object_type", "causal"),
            (model["relations"]["slip"], "relation_type", "reported"),
            (model["context"], "experimental_conditions", {}), (material, "value", None),
        ]:
            self.invalid_field("mechanism", model, target, key, value)
        material["evidence"]["source_ids"] = ["missing"]
        with self.assertRaisesRegex(ValueError, "source_ids"):
            validate_bundle(self.bundle)

    def test_numeric_geometry_requires_frame_units_tolerance(self):
        model = self.bundle["mechanism"]
        angle = model["constraints"]["angle"]
        angle["evidence"] = {"status": "reported", "source_ids": ["brief"]}
        quantity = {"magnitude": 1, "unit": "deg", "reference_frame": "synthetic axis", "tolerance": 0.1}
        angle["value"] = quantity
        self.check["mechanism"].validate(model)
        for field in quantity:
            incomplete = quantity.copy()
            del incomplete[field]
            self.invalid_field("mechanism", model, angle, "value", incomplete)
        for key, value in [("reference_frame", " "), ("unit", ""), ("tolerance", -1), ("magnitude", "1")]:
            self.invalid_field("mechanism", model, quantity, key, value)
        self.invalid_field("mechanism", model, angle, "value", "1 degree")
        quantity["tolerance"] = None
        self.check["mechanism"].validate(model)
        for status in ("unknown", "requires_confirmation"):
            angle["evidence"]["status"] = status
            self.assertFalse(self.check["mechanism"].is_valid(model))
            angle["value"] = None
            self.check["mechanism"].validate(model)
            angle["value"] = quantity

    def test_reference_features_must_match_declared_purposes(self):
        visual = self.bundle["visual"]
        ref = style_reference()
        visual["style_references"] = [ref]
        validate_bundle(self.bundle)
        self.invalid_field("visual", visual, ref, "source", {})
        self.invalid_field("visual", visual, ref, "features", [])
        self.invalid_field("visual", visual, ref["features"][0], "adaptation", "")
        ref["features"][0]["feature"] = "palette"
        with self.assertRaisesRegex(ValueError, "purposes"):
            validate_bundle(self.bundle)

    def test_layout_and_hierarchy(self):
        bundle = fixture(CASES[1])
        layout = bundle["visual"]["composition"]
        self.assertEqual((layout["rows"], layout["columns"]), (2, 2))
        validate_bundle(bundle)
        for field, value in [("rows", 1), ("panel_aspect_ratio", 2),
                             ("placement", {"a": layout["placement"]["a"]})]:
            changed = deepcopy(bundle)
            changed["visual"]["composition"][field] = value
            with self.assertRaises(ValueError):
                validate_bundle(changed)
        layout["placement"]["d"] = layout["placement"]["c"]
        with self.assertRaisesRegex(ValueError, "placement"):
            validate_bundle(bundle)
        self.bundle["visual"]["hierarchy"]["primary_line"] = "absent"
        with self.assertRaisesRegex(ValueError, "hierarchy"):
            validate_bundle(self.bundle)

    def test_independent_text_and_editability(self):
        scene = self.bundle["scene"]
        label = node(self.bundle, "label_mb")
        label["text"]["content"] = "κ − γ"
        label["transform"]["pivot"] = [1, 2]
        label["semantic_role"] = "scientific"
        label["editable"] = []
        validate_bundle(self.bundle)
        for target, key, value in [(label, "editable", ["geometry"]), (label, "scientific_ids", []),
                                   (label["text"], "content", ""), (label["text"], "size_pt", 0),
                                   (label["transform"], "pivot", [0])]:
            self.invalid_field("scene", scene, target, key, value)
        label["geometry"] = {"svg_path": "M0 0"}
        self.assertFalse(self.check["scene"].is_valid(scene))

    def test_connector_anchors_direction_and_relation(self):
        validate_bundle(self.bundle)
        for field, value in [
            ("relation_id", "missing"), ("relation_id", "localization"), ("line_semantics", "migration"),
            ("start", {"node_id": "mb", "anchor": "origin"}), ("end", {"node_id": "mb", "anchor": "bare"}),
            ("start", {"node_id": "assist", "anchor": "origin"}), ("arrow", "both"),
        ]:
            with self.subTest(field=field, value=value):
                bundle = deepcopy(self.bundle)
                node(bundle, "assist")["connector"][field] = value
                with self.assertRaisesRegex(ValueError, "connector"):
                    validate_bundle(bundle)
        connector = node(self.bundle, "assist")["connector"]
        self.invalid_field("scene", self.bundle["scene"], connector, "arrow", "invalid")
        del connector["relation_id"]
        self.assertFalse(self.check["scene"].is_valid(self.bundle["scene"]))

    def test_connector_after_parent_changes(self):
        panel = self.bundle["panels"]["panels"][0]
        panel["inherit"].remove("mb")
        panel["remove"].append("mb")
        with self.assertRaisesRegex(ValueError, "connector.end"):
            validate_bundle(self.bundle)
        edge = deepcopy(node(self.bundle, "assist"))
        edge["connector"]["end"]["node_id"] = "label_mb"
        panel["inherit"].remove("assist")
        panel["modify"].append(edge)
        validate_bundle(self.bundle)
        edge["connector"]["relation_id"] = "localization"
        with self.assertRaisesRegex(ValueError, "rebound"):
            validate_bundle(self.bundle)

    def test_nested_parameters_version_and_limits(self):
        scene = self.bundle["scene"]
        geometry = node(self.bundle, "mb")["geometry"]
        scene["component_registry"][0]["parameter_schema"]["properties"]["bands"] = {"type": "array"}
        geometry["parameters"] = {"state": "test", "bands": [{"samples": [[1, 1], [2, 2]], "visible": True}]}
        validate_bundle(self.bundle)
        for bad in [None, {}, [], {"Bad Key": 1}, [None], [1] * 257]:
            self.invalid_field("scene", scene, geometry, "parameters", {"child": bad})
        self.invalid_field("scene", scene, geometry, "component_version", " ")
        for bad in [float("nan"), float("inf")]:
            geometry["parameters"] = {"x": bad}
            with self.assertRaisesRegex(ValueError, "Non-finite"):
                validate_bundle(self.bundle)
        deep = 1
        for _ in range(33):
            deep = [deep]
        geometry["parameters"] = {"x": deep}
        with self.assertRaisesRegex(ValueError, "nesting"):
            validate_bundle(self.bundle)

    def test_exploration_does_not_authorize_final_ai_assets(self):
        image = deepcopy(node(self.bundle, "db"))
        del image["geometry"]
        image.update(id="backdrop", node_type="image", semantic_role="decoration", scientific_ids=[], editable=["image"],
                     image={"role": "decorative_texture", "origin": "ai_generated", "path": "asset.png",
                            "sha256": "b" * 64, "width_mm": 10, "height_mm": 10})
        add_node(self.bundle, image)
        policy = self.bundle["visual"]["ai_assets"]
        policy["concept_exploration"] = "layout_only"
        with self.assertRaisesRegex(ValueError, "AI asset"):
            validate_bundle(self.bundle)
        policy["allowed"].append("decorative_texture")
        validate_bundle(self.bundle)
        image["scientific_ids"] = ["mb"]
        self.assertFalse(self.check["scene"].is_valid(self.bundle["scene"]))
        image["semantic_role"] = "scientific"
        image["image"]["role"] = "scientific_content"
        self.assertFalse(self.check["scene"].is_valid(self.bundle["scene"]))
        image["image"]["origin"] = "provided"
        validate_bundle(self.bundle)

    def test_path_validation_hook_is_required_for_approval(self):
        bundle = synthetic_approval()
        obj = node(bundle, "db")
        obj.update(node_type="path", geometry={"svg_path": "M 0 0 L 1 1"})
        with self.assertRaisesRegex(ValueError, "unchecked"):
            validate_bundle(bundle)
        def accepts_control(data):
            return data == "M 0 0 L 1 1"
        self.assertEqual(validate_bundle(bundle, path_validator=accepts_control), [])
        obj["geometry"]["svg_path"] = "M 0"
        with self.assertRaisesRegex(ValueError, "svg_path"):
            validate_bundle(bundle, path_validator=accepts_control)
        bundle["qa"] = dict(self.bundle["qa"], figure_id="synthetic")
        self.assertIn("a.db.geometry.svg_path", validate_bundle(bundle))

    def test_merge_requires_trace_and_matching_event(self):
        bundle = fixture(CASES[1])
        validate_bundle(bundle)
        panel = bundle["panels"]["panels"][3]
        op = panel["evolution"][0]
        for field, value in [("from", ["crack"]), ("from", ["ahead", "ahead"]),
                             ("into", ["crack", "ahead"]), ("type", "split")]:
            self.invalid_field("panels", bundle["panels"], op, field, value)
        for changes in [[], [dict(op, into=["ahead"])], [dict(op, into=["new_tip"])],
                        [dict(op, relation_ids=["tip"])], [dict(op, **{"from": ["gb", "ahead"]})]]:
            panel["evolution"] = changes
            with self.assertRaisesRegex(ValueError, "evolution"):
                validate_bundle(bundle)

    def test_split_into_new_identities(self):
        bundle = self.bundle
        model = bundle["mechanism"]
        panel = bundle["panels"]["panels"][0]
        panel["inherit"].remove("dc")
        panel["remove"] = ["dc"]
        children = ["left", "right"]
        for name in children:
            model["objects"][name] = deepcopy(model["objects"]["dc"])
            model["relations"][name] = dict(model["relations"]["slip"], subject="dc",
                                             object=name, predicate="splits_into", relation_type="split")
            panel["add"].append(dict(node(bundle, "dc"), id=name, scientific_ids=[name]))
        panel["event"]["relation_ids"].extend(children)
        op = {"type": "split", "from": ["dc"], "into": children, "relation_ids": children}
        panel["evolution"] = [op]
        validate_bundle(bundle)
        self.assertNotIn("dc", panel_states(bundle)["a"])
        self.invalid_field("panels", bundle["panels"], op, "into", ["left"])
        op["relation_ids"] = ["left"]
        with self.assertRaisesRegex(ValueError, "incomplete lineage"):
            validate_bundle(bundle)
        op["relation_ids"] = children
        panel["add"][1]["scientific_ids"] = ["left"]
        with self.assertRaisesRegex(ValueError, "aliased identity"):
            validate_bundle(bundle)

    def test_identity_layer_style_locks(self):
        for field, value in [("layer", "focus"), ("scientific_ids", ["crack"]),
                             ("style", {"fill": None, "stroke": "accent", "line": "fine"})]:
            bundle = fixture(CASES[1])
            base = node(bundle, "gb")
            base["editable"].append("layer")
            panel = bundle["panels"]["panels"][1]
            panel["inherit"].remove("gb")
            panel["modify"].append(dict(base, **{field: value}))
            with self.assertRaisesRegex(ValueError, "invariant|invalid edit"):
                validate_bundle(bundle)
            bundle["panels"]["invariants"][0]["fields"].remove(field)
            if field == "scientific_ids":
                with self.assertRaisesRegex(ValueError, "invalid edit"):
                    validate_bundle(bundle)
            else:
                validate_bundle(bundle)

    def test_qa_reviewers_and_artifact_metadata(self):
        bundle = synthetic_approval()
        qa = bundle["qa"]
        validate_bundle(bundle)
        out = qa["outputs"][0]
        for target, key, value in [
            (out, "renderer", {"name": "test"}), (out, "format", "unknown"),
            (out, "height_mm", 0), (out, "width_mm", -1), (out, "editable_objects", None),
            (qa["scientific"], "reviewed_by", None), (qa, "human_signoff", None),
            (qa["human_signoff"], "reviewer_type", "automated"),
            (qa["publication"], "reviewed_by", {"reviewer_type": "human"}),
            (qa["visual"], "rubric_version", ""),
        ]:
            self.invalid_field("qa", qa, target, key, value)
        out.update(format="png", path="test.png")
        self.assertFalse(self.check["qa"].is_valid(qa))
        out["editable_objects"] = []
        validate_bundle(bundle)
        for time in ("2026-01-01T12:00:00", "2026-02-30T09:30:00Z"):
            qa["human_signoff"]["reviewed_at"] = time
            with self.assertRaises(ValueError):
                validate_bundle(bundle)

    def test_stale_approval_and_false_editability(self):
        bundle = synthetic_approval()
        qa = bundle["qa"]
        out = qa["outputs"][0]
        validate_bundle(bundle)
        for target, key, value in [
            (qa, "checked_revision", "old"), (out, "revision", "old"),
            (qa["visual"], "rubric_version", "old"), (out, "path", "wrong.pdf"),
            (out["editable_objects"][0], "fields", ["geometry"]),
            (out["editable_objects"][0], "panel_id", "b"),
            (out["editable_objects"][0], "node_id", "absent"),
        ]:
            saved = target[key]
            target[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_bundle(bundle)
            target[key] = saved
        self.bundle["qa"] = passing_report()
        with self.assertRaisesRegex(ValueError, "placeholder"):
            validate_bundle(self.bundle)

    def test_merge_cannot_hide_retired_identity_under_a_new_id(self):
        bundle = fixture(CASES[1])
        panels = bundle["panels"]["panels"]
        alias = dict(panels[2]["add"][0], id="alias")
        panels[3]["add"].append(alias)
        with self.assertRaisesRegex(ValueError, "lineage alias"):
            validate_bundle(bundle)
        panels[3]["add"].pop()
        validate_bundle(bundle)

    def test_merge_into_new_product(self):
        bundle = fixture(CASES[1])
        model = bundle["mechanism"]
        panel = bundle["panels"]["panels"][3]
        model["objects"]["product"] = deepcopy(model["objects"]["crack"])
        model["relations"]["connection"]["subject"] = "product"
        model["relations"]["second"] = dict(model["relations"]["connection"], object="crack")
        panel["event"]["relation_ids"].append("second")
        panel["evolution"][0].update(into=["product"], relation_ids=["connection", "second"])
        panel["remove"].append("crack")
        product = panel["modify"].pop(0)
        product.update(id="product", scientific_ids=["product"])
        panel["add"].append(product)
        validate_bundle(bundle)
        model["relations"]["second"]["object"] = "ahead"
        with self.assertRaisesRegex(ValueError, "evolution"):
            validate_bundle(bundle)

    def test_retirement_follows_the_named_parent(self):
        bundle = fixture(CASES[1])
        states = panel_states(bundle)
        extra = {"id": "extra", "parent": "c", "event": {"relation_ids": ["site"], "reason": "test"},
                 "inherit": list(states["c"]), "add": [], "modify": [], "remove": []}
        bundle["panels"]["panels"].append(extra)
        layout = bundle["visual"]["composition"]
        layout["rows"] = 3
        bundle["scene"]["figure_canvas"]["height_mm"] = 180
        layout["placement"]["extra"] = {
            "row": 3, "column": 1, "viewport": {"x_mm": 4, "y_mm": 122, "width_mm": 76.5, "height_mm": 54}
        }
        validate_bundle(bundle)
        extra.update(parent="d", inherit=list(states["d"]), add=[dict(states["c"]["ahead"], id="alias")])
        with self.assertRaisesRegex(ValueError, "lineage alias"):
            validate_bundle(bundle)

    def test_input_reader_rejects_ambiguous_json(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.json"
            path.write_text('{"id":"a"}', encoding="utf-8")
            self.assertEqual(read_json(str(path)), read_json(path))
            for content in ('{"id":"a","id":"b"}', '{"x":NaN}'):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    read_json(path)

    def test_scientific_veto_overrides_perfect_visual_score(self):
        from jsonschema.exceptions import ValidationError

        bundle = synthetic_approval()
        qa = bundle["qa"]
        self.assertEqual(qa["visual"]["score"], 100)
        qa["hard_failures"] = ["unsupported scientific geometry"]
        for decision in ("pending", "pass"):
            qa["decision"] = decision
            with self.assertRaises(ValidationError):
                validate_bundle(bundle)
        qa["decision"] = "fail"
        validate_bundle(bundle)
        qa["hard_failures"] = []
        qa["scientific"]["status"] = "fail"
        validate_bundle(bundle)
        qa["decision"] = "pass"
        with self.assertRaises(ValidationError):
            validate_bundle(bundle)
