"""Validate local M1.1 records and their links. No rendering, network or artifact I/O."""
import json
import math
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DRAFT = "https://json-schema.org/draft/2020-12/schema"
RECORDS = {
    "mechanism": ("mechanism", "MechanismSpec"),
    "visual": ("visual-design", "VisualSpec"),
    "scene": ("scene", "SceneSpec"),
    "panels": ("panel-state", "PanelStateSpec"),
    "qa": ("qa-report", "QAReport"),
}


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
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_keys,
                      parse_constant=invalid_constant)


SCHEMAS = {
    key: read_json(ROOT / "schemas" / f"{stem}.schema.json")
    for key, (stem, _) in RECORDS.items()
}


@lru_cache(maxsize=1)
def validators():
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    registry = Registry().with_resources(
        (s["$id"], Resource.from_contents(s)) for s in SCHEMAS.values()
    )
    return registry, {
        key: Draft202012Validator(schema, registry=registry)
        for key, schema in SCHEMAS.items()
    }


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
        relative_path(path)

    objects, relations, sources = model["objects"], model["relations"], model["sources"]
    claims = [model["claim"], *objects.values(), *relations.values(), *model["constraints"].values()]
    context = model["context"]
    claims.extend([context["material"], *context["experimental_conditions"].values()])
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
    check_design(visual, panels, scene)
    nodes = list(scene["objects"])
    for panel in panels["panels"]:
        require(set(panel["event"]["relation_ids"]) <= relations.keys(), f"{panel['id']}.event")
        nodes.extend(panel["add"])
        nodes.extend(panel["modify"])
    for node in nodes:
        name = node["id"]
        require(set(node["scientific_ids"]) <= objects.keys(), f"{name}.scientific_ids")
        if node["node_type"] == "image":
            image = node["image"]
            relative_path(image["path"])
            if image["origin"] == "ai_generated":
                require(image["role"] in visual["ai_assets"]["allowed"], f"{name}: AI asset forbidden")
        require(node["layer"] in scene["layers"], f"{name}.layer")
        for field, tokens in (("fill", "colors"), ("stroke", "colors"), ("line", "lines")):
            token = node["style"][field]
            require(token is None or token in visual[tokens], f"{name}.style.{field}")


def panel_states(bundle):
    """Reconstruct read-only snapshots to test inheritance, changes and locks."""
    base = node_map(bundle["scene"]["objects"], "scene")
    relations = bundle["mechanism"]["relations"]
    check_connectors(base, relations, "scene")
    states = {}
    retired_by_panel = {None: set()}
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
            require(node["node_type"] == previous["node_type"], f"{key}.{name}: node type changed")
            if node["node_type"] == "connector":
                require(node["connector"]["relation_id"] == previous["connector"]["relation_id"],
                        f"{key}.{name}: connector rebound")
            edits = {field for field in node if node[field] != previous[field]}
            require(edits and edits <= set(previous["editable"]), f"{key}.{name}: invalid edit")
        after = {name: before[name] for name in panel["inherit"]}
        after.update(modified)
        after.update(added)
        retired_by_panel[key] = check_evolution(panel, before, after, relations, retired_by_panel[parent])
        check_connectors(after, relations, key)
        for lock in bundle["panels"]["invariants"]:
            name = lock["object_id"]
            require(name in base and name in after, f"{key}.{name}: absent invariant")
            for field in lock["fields"]:
                require(field in base[name] and after[name][field] == base[name][field], f"{key}.{name}.{field}: invariant")
        states[key] = after
    return states


def relative_path(path):
    require("\\" not in path and ":" not in path
            and not {"", ".", ".."}.intersection(path.split("/")), f"Not a relative path: {path}")


def check_design(visual, panels, scene):
    for ref in visual["style_references"]:
        features = {entry["feature"] for entry in ref["features"]}
        require(features == set(ref["purposes"]), "style reference: features outside declared purposes or missing")
    for field in ("primary_line", "secondary_line"):
        require(visual["hierarchy"][field] in visual["lines"], f"hierarchy.{field}")
    layout = visual["composition"]
    canvas = scene["canvas"]
    require(math.isclose(layout["panel_aspect_ratio"], canvas["width_mm"] / canvas["height_mm"],
                         rel_tol=1e-6), "composition.panel_aspect_ratio")
    slots = layout["placement"]
    require(set(slots) == {p["id"] for p in panels["panels"]}, "composition.placement")
    used = set()
    for name, slot in slots.items():
        row, column = slot["row"], slot["column"]
        require(row <= layout["rows"] and column <= layout["columns"]
                and (row, column) not in used, f"placement.{name}")
        used.add((row, column))


def check_connectors(nodes, relations, panel):
    for name, node in nodes.items():
        if node["node_type"] != "connector":
            continue
        edge = node["connector"]
        loc = f"{panel}.{name}.connector"
        require(edge["relation_id"] in relations, f"{loc}.relation_id")
        relation = relations[edge["relation_id"]]
        kind = relation["relation_type"]
        require(edge["line_semantics"] == kind, f"{loc}.line_semantics")
        require(edge["arrow"] != "both" or kind in ("interaction", "association"), f"{loc}.arrow")
        require(kind != "merge" or edge["arrow"] == "none", f"{loc}.arrow: merge hub is the subject")
        require(set(node["scientific_ids"]) == {relation["subject"], relation["object"]},
                f"{loc}: mismatched scientific IDs")
        for side, role in (("start", "subject"), ("end", "object")):
            endpoint = edge[side]
            target = nodes.get(endpoint["node_id"])
            require(target is not None and target["node_type"] != "connector"
                    and endpoint["anchor"] in target["anchors"]
                    and relation[role] in target["scientific_ids"], f"{loc}.{side}")
        require(edge["start"] != edge["end"], f"{loc}: coincident endpoint references")


def check_evolution(panel, before, after, relations, retired_before):
    """A merge hub is its product. A split hub is its parent. Each spoke needs an event relation."""
    loc = f"{panel['id']}.evolution"
    required = {k for k in panel["event"]["relation_ids"]
                if relations[k]["relation_type"] in ("merge", "split")}
    used = set()
    retired = set(retired_before)
    born = set()
    for change in panel.get("evolution", []):
        old, new = set(change["from"]), set(change["into"])
        require(old <= before.keys() and new <= after.keys(), f"{loc}: absent participant")
        require((old - new).isdisjoint(after) and (new - old).isdisjoint(before),
                f"{loc}: inconsistent removal or addition")
        require((old & new) <= {n["id"] for n in panel["modify"]}, f"{loc}: survivor must change")
        participants = old | new
        require(used.isdisjoint(participants), f"{loc}: duplicate participant")
        used.update(participants)
        science = {}
        for name in participants:
            node = before[name] if name in old else after[name]
            require(node["node_type"] in ("path", "component", "image")
                    and len(node["scientific_ids"]) == 1, f"{loc}.{name}: ambiguous identity")
            science[name] = node["scientific_ids"][0]
        require(len(set(science.values())) == len(science), f"{loc}: aliased identity")

        retired.update(science[name] for name in old - new)
        born.update(science[name] for name in new - old)
        kind = change["type"]
        hub, = change["into"] if kind == "merge" else change["from"]
        expected = {(science[hub], science[name]) for name in participants - {hub}}
        links = set(change["relation_ids"])
        require(links <= required, f"{loc}: missing or reused event relation")
        required -= links
        for key in links:
            relation = relations[key]
            pair = (relation["subject"], relation["object"])
            require(relation["relation_type"] == kind and pair in expected, f"{loc}.{key}")
            expected.remove(pair)
        require(not expected, f"{loc}: incomplete lineage")
    require(not required, f"{loc}: untracked event")
    # Track retired entities along the named parent branch, including unchanged later panels.
    for snapshot, forbidden in ((after, retired), (before, born)):
        for node in snapshot.values():
            if node["node_type"] in ("path", "component", "image"):
                require(forbidden.isdisjoint(node["scientific_ids"]), f"{loc}: hidden lineage alias")
    return retired


def check_reviews(bundle, states):
    qa = bundle["qa"]
    require(qa["visual"]["rubric_version"] == bundle["visual"]["rubric_version"], "qa.rubric_version")
    stamps = [qa[k]["reviewed_by"] for k in ("scientific", "visual", "publication")]
    for stamp in [*stamps, qa["human_signoff"]]:
        if stamp is not None:
            time = stamp["reviewed_at"]
            require(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?"
                                 r"(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", time), "qa.reviewed_at")
            datetime.fromisoformat(time.replace("Z", "+00:00"))
    for output in qa["outputs"]:
        require(output["revision"] == qa["checked_revision"] == qa["revision"], "output.revision")
        suffix = Path(output["path"]).suffix.lower().lstrip(".")
        require({"jpg": "jpeg", "tif": "tiff"}.get(suffix, suffix) == output["format"], "output.format")
        seen = set()
        for item in output["editable_objects"]:
            panel, name = item["panel_id"], item["node_id"]
            node = states.get(panel, {}).get(name)
            require(node is not None and (panel, name) not in seen
                    and set(item["fields"]) <= set(node["editable"]), f"editable_objects.{panel}.{name}")
            seen.add((panel, name))


def check_values(value, depth=0):
    # Bound recursive parameter trees before invoking the schema validator.
    require(depth <= 32, "Record nesting exceeds 32 levels")
    if isinstance(value, float):
        require(math.isfinite(value), "Non-finite number")
    if isinstance(value, (dict, list)):
        children = value.values() if isinstance(value, dict) else value
        for child in children:
            check_values(child, depth + 1)


def validate_bundle(bundle, *, path_validator=None):
    """Raise on invalid records. Return unchecked SVG paths by panel/node, never a QA decision.

    path_validator(d) must return True only after parsing the entire path, including
    command arities, arc flags and finite coordinates. No parser is supplied by M1.1.
    """
    require(set(bundle) == set(RECORDS), "Expected all five records")
    check_values(bundle)
    _, checks = validators()
    for key, validator in checks.items():
        validator.validate(bundle[key])
    check_links(bundle)
    states = panel_states(bundle)
    check_reviews(bundle, states)
    unchecked = []
    for label, nodes in [("mother", node_map(bundle["scene"]["objects"], "scene")), *states.items()]:
        for name, node in nodes.items():
            if node["node_type"] == "component" and node["geometry"]["component"] == "symbol":
                require(bundle["qa"]["decision"] != "pass", f"{label}.{name}: placeholder")
            if node["node_type"] == "path":
                location = f"{label}.{name}.geometry.svg_path"
                if path_validator is None:
                    unchecked.append(location)
                else:
                    require(path_validator(node["geometry"]["svg_path"]) is True, location)
    require(not unchecked or bundle["qa"]["decision"] != "pass", "SVG path syntax unchecked")
    return unchecked
