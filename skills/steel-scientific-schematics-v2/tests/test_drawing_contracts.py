"""M1.2 drawing contract controls. All positions and quantities are synthetic."""
import math
import unittest
from copy import deepcopy

from test_schema_contracts import CASES, FULL, fixture, style_reference
from test_audit_contracts import add_node, node, synthetic_approval
from validate_bundle import (
    DRAFT, anchor_position, component_registry, panel_to_figure, validate_bundle, validators,
)


@FULL
class DrawingContracts(unittest.TestCase):
    def setUp(self):
        self.a = fixture(CASES[0])
        self.b = fixture(CASES[1])
        _, self.checks = validators()

    def test_local_to_panel_to_figure(self):
        scene = self.b["scene"]
        vp = self.b["visual"]["composition"]["placement"]["d"]["viewport"]
        self.assertEqual(panel_to_figure(scene, vp, [0, 0]), (85.5, 63))
        self.assertEqual(panel_to_figure(scene, vp, [85, 60]), (162, 117))
        shape = deepcopy(node(self.b, "gb"))
        shape["anchors"]["tip"] = [4, 2]
        shape["transform"].update(scale=[2, 3], pivot=[2, 2], rotate_deg=90, translate=[10, 0])
        xy = anchor_position(shape, "tip", component_registry(scene))
        self.assertAlmostEqual(xy[0], 12)
        self.assertAlmostEqual(xy[1], 6)
        x, y = panel_to_figure(scene, vp, xy)
        self.assertAlmostEqual(x, 96.3)
        self.assertAlmostEqual(y, 68.4)

    def test_viewports_match_grid_margins_and_figure(self):
        validate_bundle(self.b)
        for key, value in [("x_mm", 165), ("y_mm", 60), ("width_mm", 75), ("height_mm", 100)]:
            changed = deepcopy(self.b)
            changed["visual"]["composition"]["placement"]["d"]["viewport"][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "placement"):
                validate_bundle(changed)
        for key in ("margin_mm", "gutter_mm"):
            changed = deepcopy(self.b)
            changed["visual"]["whitespace"][key] = 100
            with self.assertRaisesRegex(ValueError, "placement"):
                validate_bundle(changed)
        self.b["scene"]["panel_canvas"]["width_mm"] = 90
        with self.assertRaisesRegex(ValueError, "aspect_ratio"):
            validate_bundle(self.b)

    def test_reading_direction_uses_placement_not_json_key_order(self):
        visual = self.b["visual"]
        slots = visual["composition"]["placement"]
        for direction, physical_order in [
            ("left_to_right", "abcd"), ("right_to_left", "badc"),
            ("top_to_bottom", "acbd"), ("radial", "bdca"),
        ]:
            visual["reading_direction"] = direction
            mapped = dict(zip("abcd", [slots[key] for key in physical_order]))
            visual["composition"]["placement"] = dict(reversed(list(mapped.items())))
            validate_bundle(self.b)
            mapped["a"], mapped["b"] = mapped["b"], mapped["a"]
            visual["composition"]["placement"] = mapped
            with self.assertRaisesRegex(ValueError, "reading direction"):
                validate_bundle(self.b)
        visual["reading_direction"] = "single_focus"
        with self.assertRaisesRegex(ValueError, "single_focus"):
            validate_bundle(self.b)

    def test_qa_uses_figure_dimensions(self):
        control = synthetic_approval()
        validate_bundle(control)
        control["qa"]["outputs"][0].update(control["scene"]["panel_canvas"])
        with self.assertRaisesRegex(ValueError, "figure size"):
            validate_bundle(control)

    def test_non_scientific_roles_without_fake_bindings(self):
        for role in ("panel_label", "legend", "annotation", "decoration", "layout"):
            label = deepcopy(node(self.a, "label_mb"))
            label.update(id=role, semantic_role=role, scientific_ids=[])
            label["text"]["content"] = "(a)" if role == "panel_label" else "Test"
            add_node(self.a, label)
        bar = deepcopy(node(self.a, "db"))
        bar.update(id="bar", node_type="path", semantic_role="scale_bar",
                   geometry={"svg_path": "M0 0 H5"}, scientific_ids=[])
        add_node(self.a, bar)
        self.assertIn("a.bar.geometry.svg_path", validate_bundle(self.a))
        self.assertNotIn("bar", self.a["mechanism"]["objects"])
        bar["semantic_role"] = "scientific"
        self.assertFalse(self.checks["scene"].is_valid(self.a["scene"]))
        bar["scientific_ids"] = ["fictional"]
        with self.assertRaisesRegex(ValueError, "scientific_ids"):
            validate_bundle(self.a)
        bar["scientific_ids"] = ["db"]
        bar["editable"] = ["text"]
        self.assertFalse(self.checks["scene"].is_valid(self.a["scene"]))

    def test_node_role_cannot_be_reassigned_in_panel(self):
        update = self.b["panels"]["panels"][1]["modify"][0]
        validate_bundle(self.b)
        update["semantic_role"] = "legend"
        with self.assertRaisesRegex(ValueError, "invalid edit"):
            validate_bundle(self.b)

    def test_all_four_routes_and_schema_errors(self):
        edge = node(self.a, "assist")["connector"]
        for route in [
            {"type": "straight"}, {"type": "polyline", "waypoints": [[5, 7]]},
            {"type": "cubic_bezier", "control_points": [[5, 7], [12, 8]]},
            {"type": "orthogonal", "waypoints": [[0, 7], [20, 7]]},
        ]:
            edge["routing"] = route
            validate_bundle(self.a)
        for route in [
            {"type": "straight", "waypoints": [[1, 2]]}, {"type": "polyline", "waypoints": []},
            {"type": "cubic_bezier", "control_points": [[1, 2]]},
            {"type": "cubic_bezier", "control_points": [[1, 2], [1, 2], [3, 4]]},
            {"type": "orthogonal", "waypoints": [[1]]}, {"type": "arc"},
        ]:
            edge["routing"] = route
            with self.subTest(route=route):
                self.assertFalse(self.checks["scene"].is_valid(self.a["scene"]))

    def test_invalid_route_geometry_and_moving_anchors(self):
        edge = node(self.a, "assist")["connector"]
        for route in [
            {"type": "polyline", "waypoints": [[0, 0]]},
            {"type": "orthogonal", "waypoints": [[5, 5]]},
            {"type": "cubic_bezier", "control_points": [[86, 0], [1, 2]]},
        ]:
            edge["routing"] = route
            with self.subTest(route=route), self.assertRaisesRegex(ValueError, "connector"):
                validate_bundle(self.a)
        edge["routing"] = {"type": "orthogonal", "waypoints": []}
        validate_bundle(self.a)
        target = node(self.a, "mb")
        target["editable"].append("transform")
        moved = deepcopy(target)
        moved["transform"]["translate"][1] = 5
        panel = self.a["panels"]["panels"][0]
        panel["inherit"].remove("mb")
        panel["modify"].append(moved)
        with self.assertRaisesRegex(ValueError, "diagonal"):
            validate_bundle(self.a)

    def test_rerouting_preserves_merge_semantics_and_relation(self):
        edge_node = node(self.a, "assist")
        edge = edge_node["connector"]
        relations = self.a["mechanism"]["relations"]
        relations["joined"] = dict(relations["nucleation"], relation_type="merge")
        edge.update(relation_id="joined", line_semantics="merge", arrow="none")
        panel = self.a["panels"]["panels"][0]
        moved = deepcopy(edge_node)
        moved["connector"]["routing"] = {"type": "polyline", "waypoints": [[5, 5]]}
        panel["inherit"].remove("assist")
        panel["modify"].append(moved)
        validate_bundle(self.a)
        moved["connector"]["arrow"] = "filled"
        with self.assertRaisesRegex(ValueError, "merge hub"):
            validate_bundle(self.a)
        moved["connector"].update(relation_id="nucleation", line_semantics="causal")
        with self.assertRaisesRegex(ValueError, "rebound"):
            validate_bundle(self.a)

    def test_reference_features_and_permission_matrix(self):
        spec = self.a["visual"]
        ref = style_reference()
        spec["style_references"] = [ref]
        ref["purposes"] = ["depth", "lighting", "material", "texture", "perspective"]
        ref["features"] = [{"feature": k, "observation": "Test feature", "adaptation": None}
                           for k in ref["purposes"]]
        features, purposes = ref["features"], ref["purposes"]
        for permission, uses in [
            ("unknown", {"style_analysis", "citation"}),
            ("style_analysis_only", {"style_analysis"}),
            ("citation_only", {"citation"}),
            ("adaptation_permitted", {"style_analysis", "citation", "adaptation"}),
            ("asset_use_permitted", {"style_analysis", "citation", "asset_use"}),
        ]:
            for use in ("style_analysis", "citation", "asset_use", "adaptation"):
                ref.update(permission=permission, use=use)
                ref["features"] = [] if use == "citation" else features
                ref["purposes"] = [] if use == "citation" else purposes
                for feature in ref["features"]:
                    feature["adaptation"] = "Test adaptation" if use == "adaptation" else None
                with self.subTest(permission=permission, use=use):
                    self.assertEqual(self.checks["visual"].is_valid(spec), use in uses)
        ref.update(permission="unknown", use="style_analysis")
        self.assertFalse(self.checks["visual"].is_valid(spec))
        for feature in ref["features"]:
            feature["adaptation"] = None
        validate_bundle(self.a)
        ref.update(permission="citation_only", use="citation")
        self.assertFalse(self.checks["visual"].is_valid(spec))
        ref.update(features=[], purposes=[])
        validate_bundle(self.a)

    def test_reference_asset_and_adaptation_require_distinct_grants(self):
        ref = style_reference()
        self.a["visual"]["style_references"] = [ref]
        shape = node(self.a, "dc")
        shape["reference_id"] = ref["reference_id"]
        validate_bundle(self.a)
        ref.update(permission="asset_use_permitted", use="asset_use", features=[], purposes=[])
        with self.assertRaisesRegex(ValueError, "adaptation"):
            validate_bundle(self.a)
        shape.update(node_type="image", editable=["image"],
                     image={"origin": "reference", "role": "scientific_content", "path": "control.png",
                            "sha256": "0" * 64, "width_mm": 5, "height_mm": 5})
        del shape["geometry"]
        validate_bundle(self.a)
        ref.update(permission="unknown", use="citation")
        with self.assertRaisesRegex(ValueError, "asset_use"):
            validate_bundle(self.a)
        shape["reference_id"] = "absent"
        with self.assertRaisesRegex(ValueError, "unknown reference"):
            validate_bundle(self.a)
        del shape["reference_id"]
        self.assertFalse(self.checks["scene"].is_valid(self.a["scene"]))

    def test_registry_version_fields_and_default_anchor_override(self):
        scene = self.a["scene"]
        entry, = scene["component_registry"]
        for field in entry:
            changed = deepcopy(scene)
            del changed["component_registry"][0][field]
            self.assertFalse(self.checks["scene"].is_valid(changed), field)
        target = node(self.a, "mb")
        target["anchors"] = {}
        validate_bundle(self.a)
        target["anchors"]["origin"] = [1, 2]
        self.assertEqual(anchor_position(target, "origin", component_registry(scene)), (21, 2))
        target["geometry"]["component_version"] = "other"
        with self.assertRaisesRegex(ValueError, "unregistered"):
            validate_bundle(self.a)
        scene["component_registry"].append(dict(entry, component_version="other"))
        validate_bundle(self.a)
        scene["component_registry"].append(entry)
        with self.assertRaisesRegex(ValueError, "Duplicate component"):
            validate_bundle(self.a)

    def test_parameter_schema_and_local_refs(self):
        from jsonschema.exceptions import SchemaError, ValidationError
        from referencing.exceptions import Unresolvable

        spec = self.b["scene"]["component_registry"][0]["parameter_schema"]
        self.assertEqual(spec["$schema"], DRAFT)
        spec["$defs"] = {"value": {"type": "string"}}
        spec["properties"]["state"] = {"$ref": "#/$defs/value"}
        validate_bundle(self.b)
        spec["$defs"]["unused"] = {"$ref": "#/$defs/missing"}
        with self.assertRaises(Unresolvable):
            validate_bundle(self.b)
        spec["$defs"]["unused"] = {"$ref": "https://example.org/remote"}
        with self.assertRaisesRegex(ValueError, "local parameter refs"):
            validate_bundle(self.b)
        del spec["$defs"]["unused"]
        spec["$defs"]["value"]["type"] = "bad"
        with self.assertRaises(SchemaError):
            validate_bundle(self.b)
        spec["$defs"]["value"]["type"] = "string"
        panel = self.b["panels"]["panels"][1]
        for op in ("add", "modify"):
            params = panel[op][0]["geometry"]["parameters"]
            state = params["state"]
            params["state"] = 1
            with self.assertRaises(ValidationError):
                validate_bundle(self.b)
            params["state"] = state

    def test_registered_version_change_cannot_bypass_anchor_locks(self):
        scene = self.b["scene"]
        scene["component_registry"].append(dict(scene["component_registry"][0], component_version="other"))
        validate_bundle(self.b)
        self.b["panels"]["panels"][1]["modify"][0]["geometry"]["component_version"] = "other"
        with self.assertRaisesRegex(ValueError, "component rebound"):
            validate_bundle(self.b)

    def test_numeric_geometry_boundaries(self):
        model = self.a["mechanism"]
        constraint = model["constraints"]["distance"]
        constraint["evidence"] = {"status": "reported", "source_ids": ["brief"]}
        for kind, unit, valid, invalid in [
            ("angle", "deg", [-360, 0, 360], [-361, 361]),
            ("angle", "rad", [-math.tau, math.tau], [-7, 7]),
            ("distance", "mm", [0, 2], [-1]),
            ("length", "µm", [0, 2], [-1]),
            ("spacing", "nm", [0, 2], [-1]),
        ]:
            constraint["kind"] = kind
            for value in valid + invalid:
                constraint["value"] = {"unit": unit, "reference_frame": "synthetic frame",
                                       "tolerance": None, "magnitude": value}
                with self.subTest(kind=kind, unit=unit, value=value):
                    self.assertEqual(self.checks["mechanism"].is_valid(model), value in valid)
            constraint["value"].update(unit="mm" if kind == "angle" else "deg", magnitude=1)
            self.assertFalse(self.checks["mechanism"].is_valid(model))
            for status in ("unknown", "requires_confirmation"):
                constraint["evidence"]["status"] = status
                constraint["value"] = None
                self.checks["mechanism"].validate(model)
            constraint["evidence"]["status"] = "reported"
