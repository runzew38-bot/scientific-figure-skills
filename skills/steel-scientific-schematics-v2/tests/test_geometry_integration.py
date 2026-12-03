"""End-to-end path/anchor controls using the frozen five-record fixtures."""
from copy import deepcopy
import unittest

from test_audit_contracts import node, synthetic_approval
from test_schema_contracts import CASES, FULL, fixture
from validate_bundle import validate_bundle


def as_path(shape, data):
    shape.update(node_type="path", geometry={"svg_path": data})


@FULL
class GeometryIntegrationTests(unittest.TestCase):
    def test_frozen_cases_and_approved_synthetic_path(self):
        for case in CASES:
            self.assertEqual(validate_bundle(fixture(case)), [])
        bundle = synthetic_approval()
        as_path(node(bundle, "db"), "m1 2 3 4q1 2 3 4t2 3a2 4 0 011 2z")
        self.assertEqual(validate_bundle(bundle), [])

    def test_negative_radius_path_passes_bundle_validation(self):
        bundle = synthetic_approval()
        for data in ("M0 0A-1 2 0 0 1 3 4", "M0 0a1 -1e-999 0 0 1 3 4"):
            with self.subTest(data=data):
                as_path(node(bundle, "db"), data)
                self.assertEqual(validate_bundle(bundle), [])

    def test_invalid_path_cannot_be_waived_even_in_pending_bundle(self):
        for token in ("M1", "M0 0L2 3;", "M0 0 A2 1 0 2 0 3 4", "", None):
            bundle = fixture(CASES[0])
            as_path(node(bundle, "db"), token)
            called = []
            def permissive(data):
                called.append(data)
                return True
            with self.subTest(token=token), self.assertRaisesRegex(
                ValueError, r"scene\.objects\[\d+\]\(db\)\.geometry\.svg_path: character \d+"
            ):
                validate_bundle(bundle, path_validator=permissive)
            self.assertEqual(called, [])

    def test_with_missing_path_field(self):
        bundle = fixture(CASES[0])
        target = node(bundle, "db")
        target.update(node_type="path", geometry={})
        with self.assertRaisesRegex(ValueError, r"\(db\)\.geometry\.svg_path"):
            validate_bundle(bundle)

    def test_errors_locate_panel_add_and_modify(self):
        for operation in ("add", "modify"):
            bundle = fixture(CASES[1])
            panel = bundle["panels"]["panels"][1]
            target = panel[operation][0]
            if operation == "modify":
                as_path(node(bundle, target["id"]), "M1 1L2 2")
            as_path(target, "M1 1L2 2")
            # Preserve the type through later modifications of the same node ID.
            for later in bundle["panels"]["panels"][2:]:
                for update in later["modify"]:
                    if update["id"] == target["id"]:
                        as_path(update, "M1 1L3 3")
            # The initial path must differ from its replacement.
            if operation == "modify":
                target["geometry"]["svg_path"] += "Z"
            self.assertEqual(validate_bundle(bundle), [])
            target["geometry"]["svg_path"] += "!"
            with self.assertRaisesRegex(
                ValueError, rf"panels\.panels\[1\]\(b\)\.{operation}\[0\]\({target['id']}\)\.geometry\.svg_path"
            ):
                validate_bundle(bundle, path_validator=lambda _: True)

    def test_optional_policy_can_only_reject_and_inheritance_is_not_reparsed(self):
        bundle = fixture(CASES[1])
        as_path(node(bundle, "gb"), "M1 1L2 2")
        seen = []
        def policy(data):
            seen.append(data)
            return True
        self.assertEqual(validate_bundle(bundle, path_validator=policy), [])
        self.assertEqual(seen, ["M1 1L2 2"])
        for result in (False, None, 1):
            with self.assertRaisesRegex(ValueError, r"\(gb\)\.geometry\.svg_path"):
                validate_bundle(bundle, path_validator=lambda _: result)
        def broken(data):
            raise RuntimeError("policy unavailable")
        with self.assertRaisesRegex(ValueError, r"\(gb\)\.geometry\.svg_path.*policy unavailable"):
            validate_bundle(bundle, path_validator=broken)

    def test_connector_uses_transformed_anchor_at_each_panel(self):
        bundle = fixture(CASES[0])
        target = node(bundle, "mb")
        target["editable"].append("transform")
        target["anchors"]["origin"] = [1, 2]
        target["transform"].update(scale=[2, 3], rotate_deg=90, pivot=[1, 1], translate=[22, 2])
        # In panel coordinates the end is (20,3). The origin node stays at (0,0).
        node(bundle, "assist")["connector"]["routing"] = {"type": "orthogonal", "waypoints": [[0, 3]]}
        self.assertEqual(validate_bundle(bundle), [])
        first = bundle["panels"]["panels"][0]
        first["inherit"].remove("mb")
        update = deepcopy(target)
        first["modify"].append(update)
        update["transform"]["translate"][0] += 5
        self.assertEqual(validate_bundle(bundle), [])
        update["transform"]["translate"][1] += 1
        with self.assertRaisesRegex(ValueError, r"a\.assist\.connector.*diagonal"):
            validate_bundle(bundle)
