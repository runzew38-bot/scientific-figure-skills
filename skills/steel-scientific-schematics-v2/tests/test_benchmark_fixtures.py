"""Benchmark invariants and counterexamples for record links and panel states."""
import unittest
from copy import deepcopy

from test_schema_contracts import CASES, fixture
from validate_bundle import check_links, panel_states


class BenchmarkTests(unittest.TestCase):
    def test_bundles_are_unrendered_and_evidence_bounded(self):
        for case in CASES:
            with self.subTest(case=case):
                bundle = fixture(case)
                check_links(bundle)
                states = panel_states(bundle)
                model = bundle["mechanism"]
                self.assertEqual(model["figure_id"], case)
                context = model["context"]
                for fact in [context["material"], *context["experimental_conditions"].values()]:
                    self.assertIsNone(fact["value"])
                    self.assertEqual(fact["evidence"]["status"], "unknown")
                self.assertEqual(model["claim"]["evidence"]["status"], "proposed")
                self.assertEqual({s["type"] for s in model["sources"].values()}, {"user_brief"})
                self.assertEqual(bundle["visual"]["style_references"], [])
                self.assertEqual(bundle["visual"]["ai_assets"]["allowed"], [])
                for field in ("angle", "crystallographic_direction", "distance", "atomic_arrangement"):
                    constraint = model["constraints"][field]
                    self.assertIn(constraint["evidence"]["status"], ("unknown", "requires_confirmation"))
                    self.assertIsNone(constraint["value"])
                visible_ids = set()
                for nodes in states.values():
                    for node in nodes.values():
                        visible_ids.update(node["scientific_ids"])
                        self.assertIn(node["node_type"], ("component", "connector", "text"))
                        if node["node_type"] == "component":
                            self.assertEqual(node["geometry"]["component"], "symbol")
                            self.assertEqual(set(node["geometry"]["parameters"]), {"state"})
                        offset = [20, 0] if node["id"] in ("mb", "label_mb") else [0, 0]
                        self.assertEqual(node["transform"], {
                            "translate": offset, "scale": [1, 1], "rotate_deg": 0, "pivot": [0, 0]
                        })
                self.assertEqual(visible_ids, set(model["objects"]))
                qa = bundle["qa"]
                self.assertIsNone(qa["checked_revision"])
                self.assertEqual(qa["outputs"], [])
                self.assertEqual(qa["decision"], "pending")
                self.assertEqual(qa["human_review"], "pending")
                for review in ("scientific", "visual", "publication"):
                    self.assertEqual(qa[review]["status"], "not_checked")

    def test_db_assisted_nucleation(self):
        bundle = fixture(CASES[0])
        model = bundle["mechanism"]
        self.assertEqual(set(model["objects"]), {"db", "dc", "ddws", "mb", "primary", "secondary", "h", "localization"})
        relations = model["relations"]
        for name, expected in [
            ("nucleation", ("db", "assists_nucleation_of", "mb")),
            ("localization", ("h", "induces", "localization")),
            ("slip", ("primary", "interacts_with", "secondary")),
        ]:
            self.assertEqual(tuple(relations[name][k] for k in ("subject", "predicate", "object")), expected)
        self.assertEqual(model["constraints"]["topology"]["evidence"]["status"], "requires_confirmation")
        states = panel_states(bundle)
        self.assertEqual(list(states), ["a"])
        for key in ("h", "localization"):
            self.assertEqual(states["a"][key]["scientific_ids"], [key])

    def test_crack_sequence(self):
        bundle = fixture(CASES[1])
        panels = bundle["panels"]["panels"]
        self.assertEqual([p["parent"] for p in panels], [None, "a", "b", "c"])
        self.assertEqual([p["event"]["relation_ids"] for p in panels], [
            ["site", "interface_site", "enrichment"], ["decohesion", "emission", "blunting"],
            ["renucleation"], ["connection", "tip", "redistribution"],
        ])
        states = panel_states(bundle)
        self.assertEqual(list(states), ["a", "b", "c", "d"])
        for key, name, expected in [
            ("a", "h", "enriched"), ("b", "interface", "decohered"), ("b", "dislocations", "emission"),
            ("b", "crack", "blunted"), ("c", "ahead", "separate"), ("d", "crack", "connected"),
            ("d", "new_tip", "new_tip"), ("d", "h", "redistributed"),
        ]:
            self.assertEqual(states[key][name]["geometry"]["parameters"]["state"], expected)
        self.assertEqual(panels[3]["evolution"], [
            {"type": "merge", "from": ["crack", "ahead"], "into": ["crack"], "relation_ids": ["connection"]}
        ])
        self.assertNotIn("ahead", states["d"])
        self.assertEqual(states["b"]["crack"], states["c"]["crack"])
        self.assertEqual({lock["object_id"] for lock in bundle["panels"]["invariants"]}, {"gb", "kappa"})

    def test_dangling_links_stale_reviews_and_false_provenance(self):
        for path, value in [
            (("scene", "objects", 0, "scientific_ids"), ["absent"]),
            (("scene", "objects", 0, "style", "line"), "absent"),
            (("visual", "focus", "relation_ids"), ["absent"]),
            (("mechanism", "claim", "evidence", "source_ids"), ["absent"]),
            (("mechanism", "claim", "evidence", "status"), "observed"),
            (("mechanism", "sources", "brief", "access"), "unavailable"),
            (("panels", "mother_scene"), "absent"),
            (("panels", "panels", 0, "event", "relation_ids"), ["absent"]),
            (("qa", "outputs"), [{"path": "../other.svg", "sha256": "a" * 64}]),
            (("scene", "revision"), "stale"), (("qa", "checked_revision"), "stale"),
        ]:
            with self.subTest(path=path):
                bundle = fixture(CASES[1])
                record = bundle
                for part in path[:-1]:
                    record = record[part]
                record[path[-1]] = value
                with self.assertRaises(ValueError):
                    check_links(bundle)

    def test_invalid_transitions(self):
        for field, value in [("parent", "c"), ("id", "a"), ("inherit", ["gb"]),
                             ("remove", ["h"]), ("remove", ["absent"])]:
            with self.subTest(field=field, value=value):
                bundle = fixture(CASES[1])
                bundle["panels"]["panels"][1][field] = value
                with self.assertRaises(ValueError):
                    panel_states(bundle)

    def test_branch_uses_named_parent(self):
        bundle = fixture(CASES[1])
        panels = bundle["panels"]["panels"]
        branch = deepcopy(panels[0])
        branch.update(id="comparison", parent="a")
        panels.append(branch)
        states = panel_states(bundle)
        self.assertEqual(states["comparison"], states["a"])
        self.assertNotEqual(states["comparison"], states["d"])

    def test_locked_geometry_and_identity(self):
        bundle = fixture(CASES[1])
        panel = bundle["panels"]["panels"][1]
        boundary = deepcopy(bundle["scene"]["objects"][0])
        panel["add"].append(boundary)
        with self.assertRaisesRegex(ValueError, "reused node ID"):
            panel_states(bundle)
        panel["add"].pop()
        panel["inherit"].remove("gb")
        panel["modify"].append(boundary)
        boundary["geometry"]["parameters"]["state"] = "changed"
        with self.assertRaisesRegex(ValueError, "invariant"):
            panel_states(bundle)
        boundary["scientific_ids"] = ["crack"]
        with self.assertRaisesRegex(ValueError, "invalid edit"):
            panel_states(bundle)
