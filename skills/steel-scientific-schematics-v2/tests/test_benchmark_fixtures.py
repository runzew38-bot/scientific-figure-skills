"""Cross-record checks for M1 fixtures. No rendering or file approval."""
import unittest
from copy import deepcopy

from test_schema_contracts import CASES, RECORDS, fixture


def require(condition, location):
    if not condition:
        raise ValueError(location)


def node_map(nodes, location):
    result = {node["id"]: node for node in nodes}
    require(len(result) == len(nodes), f"{location}: duplicate node ID")
    return result


def check_links(bundle):
    model, visual, scene = bundle["mechanism"], bundle["visual"], bundle["scene"]
    panels, qa = bundle["panels"], bundle["qa"]
    for key in RECORDS:
        for field in ("figure_id", "revision"):
            require(bundle[key][field] == model[field], f"{key}.{field}")
    require(qa["checked_revision"] in (None, qa["revision"]), "qa.checked_revision")
    paths = [item["path"] for item in qa["outputs"]]
    require(len(set(paths)) == len(paths), "qa.outputs: duplicate path")
    for path in paths:
        require("\\" not in path and ":" not in path
                and not {"", ".", ".."}.intersection(path.split("/")), "qa.outputs: relative path")

    objects, relations, sources = model["objects"], model["relations"], model["sources"]
    claims = [model["claim"], *objects.values(), *relations.values(), *model["constraints"].values()]
    for item in claims:
        evidence = item["evidence"]
        require(set(evidence["source_ids"]) <= sources.keys(), "evidence.source_ids")
        available = [sources[k] for k in evidence["source_ids"] if sources[k]["access"] != "unavailable"]
        if evidence["status"] in ("observed", "reported", "inferred"):
            require(available, "evidence: no accessible source")
        if evidence["status"] == "observed":
            require(any(s["type"] in ("measurement", "publication") for s in available),
                    "evidence: missing observation source")
    for key, relation in relations.items():
        require({relation["subject"], relation["object"]} <= objects.keys(), f"relations.{key}")
    for key, constraint in model["constraints"].items():
        require(set(constraint["object_ids"]) <= objects.keys(), f"constraints.{key}")

    require(set(visual["focus"]["relation_ids"]) <= relations.keys(), "visual.focus")
    primary = set(visual["hierarchy"]["primary"])
    secondary = set(visual["hierarchy"]["secondary"])
    require(primary.isdisjoint(secondary) and (primary | secondary) <= objects.keys(), "visual.hierarchy")
    require(not set(visual["ai_assets"]["allowed"]) & set(visual["ai_assets"]["prohibited"]),
            "visual.ai_assets")
    require(panels["mother_scene"] == scene["scene_id"], "panels.mother_scene")
    nodes = list(scene["objects"])
    for panel in panels["panels"]:
        require(set(panel["event"]["relation_ids"]) <= relations.keys(), f"{panel['id']}.event")
        nodes.extend(panel["add"])
        nodes.extend(panel["modify"])
    for node in nodes:
        name = node["id"]
        require(set(node["scientific_ids"]) <= objects.keys(), f"{name}.scientific_ids")
        require(node["layer"] in scene["layers"], f"{name}.layer")
        for field, tokens in (("fill", "colors"), ("stroke", "colors"), ("line", "lines")):
            token = node["style"][field]
            require(token is None or token in visual[tokens], f"{name}.style.{field}")


def panel_states(bundle):
    """Reconstruct read-only snapshots to test inheritance, changes and locks."""
    base = node_map(bundle["scene"]["objects"], "scene")
    states = {}
    used_ids = set(base)
    for panel in bundle["panels"]["panels"]:
        key, parent = panel["id"], panel["parent"]
        require(key not in states, f"{key}: duplicate panel ID")
        require((parent is None and not states) or parent in states, f"{key}.parent")
        before = base if parent is None else states[parent]
        added = node_map(panel["add"], f"{key}.add")
        modified = node_map(panel["modify"], f"{key}.modify")
        choices = panel["inherit"] + panel["remove"] + list(modified)
        require(sorted(choices) == sorted(before), f"{key}: parent partition")
        require(not used_ids.intersection(added), f"{key}: reused node ID")
        used_ids.update(added)
        for name, node in modified.items():
            previous = before[name]
            edits = {field for field in node if node[field] != previous[field]}
            require(edits and edits <= set(previous["editable"]), f"{key}.{name}: invalid edit")
        after = {name: before[name] for name in panel["inherit"]}
        after.update(modified)
        after.update(added)
        for lock in bundle["panels"]["invariants"]:
            name = lock["object_id"]
            require(name in base and name in after, f"{key}.{name}: absent invariant")
            for field in lock["fields"]:
                require(after[name][field] == base[name][field], f"{key}.{name}.{field}: invariant")
        states[key] = after
    return states


class BenchmarkTests(unittest.TestCase):
    def test_bundles_are_unrendered_and_evidence_bounded(self):
        for case in CASES:
            with self.subTest(case=case):
                bundle = fixture(case)
                check_links(bundle)
                states = panel_states(bundle)
                model = bundle["mechanism"]
                self.assertEqual(model["figure_id"], case)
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
                        self.assertEqual(node["geometry"]["component"], "symbol")
                        self.assertEqual(set(node["geometry"]["parameters"]), {"state"})
                        self.assertEqual(node["transform"], {"translate": [0, 0], "scale": [1, 1], "rotate_deg": 0})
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
        self.assertEqual(list(panel_states(bundle)), ["a"])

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
