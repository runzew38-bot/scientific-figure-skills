"""Validate frozen M1.2 records, path data and their links. No rendering, network or artifact I/O."""
import json
import math
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path


from geometry_engine import GeometryError, anchor_position, compose_transform, panel_to_figure
from svg_path import PathDataError, parse_path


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
    references = {ref["reference_id"]: ref for ref in visual["style_references"]}
    require(len(references) == len(visual["style_references"]), "Duplicate style reference ID")
    nodes = list(scene["objects"])
    for panel in panels["panels"]:
        require(set(panel["event"]["relation_ids"]) <= relations.keys(), f"{panel['id']}.event")
        nodes.extend(panel["add"])
        nodes.extend(panel["modify"])
    for node in nodes:
        name = node["id"]
        try:
            compose_transform(node["transform"])
        except GeometryError as exc:
            raise ValueError(f"{name}.transform: {exc}") from exc
        require(set(node["scientific_ids"]) <= objects.keys(), f"{name}.scientific_ids")
        if "reference_id" in node:
            ref = references.get(node["reference_id"])
            require(ref is not None, f"{name}: unknown reference_id")
            asset = node["node_type"] == "image" and node["image"]["origin"] == "reference"
            required_use = "asset_use" if asset else "adaptation"
            require(ref["use"] == required_use, f"{name}: reference not cleared for {required_use}")
        if node["node_type"] == "image":
            image = node["image"]
            relative_path(image["path"])
            if image["origin"] == "ai_generated":
                require(image["role"] in visual["ai_assets"]["allowed"], f"{name}: AI asset forbidden")
        require(node["layer"] in scene["layers"], f"{name}.layer")
        for field, tokens in (("fill", "colors"), ("stroke", "colors"), ("line", "lines")):
            token = node["style"][field]
            require(token is None or token in visual[tokens], f"{name}.style.{field}")
    return nodes


def panel_states(bundle):
    """Reconstruct read-only snapshots to test inheritance, changes and locks."""
    base = node_map(bundle["scene"]["objects"], "scene")
    relations = bundle["mechanism"]["relations"]
    registry = component_registry(bundle["scene"])
    canvas = bundle["scene"]["panel_canvas"]
    check_connectors(base, relations, "scene", registry, canvas)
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
            if node["node_type"] == "component":
                require(component_key(node) == component_key(previous), f"{key}.{name}: component rebound")
            edits = {field for field in node.keys() | previous.keys() if node.get(field) != previous.get(field)}
            require(edits and edits <= set(previous["editable"]), f"{key}.{name}: invalid edit")
        after = {name: before[name] for name in panel["inherit"]}
        after.update(modified)
        after.update(added)
        retired_by_panel[key] = check_evolution(panel, before, after, relations, retired_by_panel[parent])
        check_connectors(after, relations, key, registry, canvas)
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
    check_layout(visual, panels, scene)


def check_layout(visual, panels, scene):
    layout = visual["composition"]
    local, figure = scene["panel_canvas"], scene["figure_canvas"]
    aspect = local["width_mm"] / local["height_mm"]
    require(math.isclose(layout["panel_aspect_ratio"], aspect, rel_tol=1e-6),
            "composition.panel_aspect_ratio")
    slots = layout["placement"]
    order = [p["id"] for p in panels["panels"]]
    require(set(slots) == set(order), "composition.placement")
    rows, cols = layout["rows"], layout["columns"]
    margin = visual["whitespace"]["margin_mm"]
    gap = visual["whitespace"]["gutter_mm"]
    width = (figure["width_mm"] - 2 * margin - (cols - 1) * gap) / cols
    height = (figure["height_mm"] - 2 * margin - (rows - 1) * gap) / rows
    require(width > 0 and height > 0 and math.isclose(width / height, aspect, rel_tol=1e-9),
            "placement: grid cannot fit undistorted panels")
    used = set()
    for name, slot in slots.items():
        row, column = slot["row"], slot["column"]
        require(row <= rows and column <= cols and (row, column) not in used, f"placement.{name}")
        used.add((row, column))
        vp = slot["viewport"]
        expected = {"x_mm": margin + (column - 1) * (width + gap),
                    "y_mm": margin + (row - 1) * (height + gap),
                    "width_mm": width, "height_mm": height}
        for field, value in expected.items():
            require(math.isclose(vp[field], value, abs_tol=1e-9), f"placement.{name}.{field}")
        corner = panel_to_figure(scene, vp, (local["width_mm"], local["height_mm"]))
        require(corner[0] <= figure["width_mm"] + 1e-9 and corner[1] <= figure["height_mm"] + 1e-9,
                f"placement.{name}: overflow")

    direction = visual["reading_direction"]
    if direction == "single_focus":
        require(len(order) == 1, "single_focus requires one panel")
        return

    def reading_key(name):
        row, col = slots[name]["row"], slots[name]["column"]
        if direction == "top_to_bottom":
            return col, row
        if direction == "radial":
            x = (2 * col - cols - 1) * (width + gap)
            y = (2 * row - rows - 1) * (height + gap)
            angle = math.atan2(x, -y) % math.tau if x or y else -1
            return angle, math.hypot(x, y)
        return row, -col if direction == "right_to_left" else col

    require(order == sorted(slots, key=reading_key), "placement: reading direction conflicts with panel order")


def component_key(node):
    geom = node["geometry"]
    return geom["component"], geom["component_version"]


def component_registry(scene):
    entries = {}
    for entry in scene["component_registry"]:
        key = entry["component_id"], entry["component_version"]
        require(key not in entries, f"Duplicate component registration: {key}")
        entries[key] = entry
    return entries


def check_parameters(scene, nodes):
    """Compile parameter schemas offline and validate every instance, including panel edits."""
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    checks = {}
    for key, entry in component_registry(scene).items():
        spec = entry["parameter_schema"]
        Draft202012Validator.check_schema(spec)
        resource = Resource.from_contents(spec)
        resolver = Registry().resolver_with_root(resource)
        pending = [resource]
        while pending:
            part = pending.pop()
            data = part.contents
            if isinstance(data, dict):
                require("$id" not in data and "$dynamicRef" not in data
                        and data.get("$schema", DRAFT) == DRAFT, f"{key}: parameter schema scope")
                if "$ref" in data:
                    require(data["$ref"].startswith("#/$defs/"), f"{key}: local parameter refs only")
                    resolver.lookup(data["$ref"])
            pending.extend(part.subresources())
        checks[key] = Draft202012Validator(spec, registry=Registry())
    for node in nodes:
        if node["node_type"] == "component":
            key = component_key(node)
            require(key in checks, f"{node['id']}: unregistered component {key}")
            checks[key].validate(node["geometry"]["parameters"])


def check_route(edge, nodes, registry, canvas, loc):
    ends = [anchor_position(nodes[edge[k]["node_id"]], edge[k]["anchor"], registry)
            for k in ("start", "end")]
    route = edge["routing"]
    handles = route.get("control_points", route.get("waypoints", []))
    points = [ends[0], *handles, ends[1]]
    for x, y in points:
        require(-1e-9 <= x <= canvas["width_mm"] + 1e-9 and -1e-9 <= y <= canvas["height_mm"] + 1e-9,
                f"{loc}: routing outside panel")
    require(math.dist(*ends) > 1e-9, f"{loc}: coincident anchors")
    if route["type"] == "cubic_bezier":
        return  # Coincident handles can define a valid cubic.
    for a, b in zip(points, points[1:]):
        require(math.dist(a, b) > 1e-9, f"{loc}: zero-length segment")
        if route["type"] == "orthogonal":
            require(abs(a[0] - b[0]) <= 1e-9 or abs(a[1] - b[1]) <= 1e-9,
                    f"{loc}: diagonal orthogonal segment")


def check_connectors(nodes, relations, panel, registry, canvas):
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
        if node["scientific_ids"]:
            require(set(node["scientific_ids"]) == {relation["subject"], relation["object"]},
                    f"{loc}: mismatched scientific IDs")
        for side, role in (("start", "subject"), ("end", "object")):
            endpoint = edge[side]
            target = nodes.get(endpoint["node_id"])
            require(target is not None and target["node_type"] != "connector"
                    and relation[role] in target["scientific_ids"], f"{loc}.{side}")
        check_route(edge, nodes, registry, canvas, loc)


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
            require(node["semantic_role"] == "scientific" and node["node_type"] in ("path", "component", "image")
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
        for field, size in bundle["scene"]["figure_canvas"].items():
            require(math.isclose(output[field], size, abs_tol=1e-9), f"output.{field}: figure size mismatch")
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
    if isinstance(value, int) and value.bit_length() > 1023:
        try:
            value = float(value)
        except OverflowError as exc:
            raise ValueError("Number exceeds binary64 range") from exc
    if isinstance(value, float):
        require(math.isfinite(value), "Non-finite number")
    if isinstance(value, (dict, list)):
        children = value.values() if isinstance(value, dict) else value
        for child in children:
            check_values(child, depth + 1)


def _declared_nodes(bundle):
    """Find definitions, including panel overrides. Leave malformed containers to JSON Schema."""
    scene, panels = bundle["scene"], bundle["panels"]
    groups = []
    if isinstance(scene, dict):
        groups.append(("scene.objects", scene.get("objects")))
    if isinstance(panels, dict) and isinstance(panels.get("panels"), list):
        for i, panel in enumerate(panels["panels"]):
            if isinstance(panel, dict):
                for op in ("add", "modify"):
                    groups.append((f"panels.panels[{i}]({panel.get('id')}).{op}", panel.get(op)))
    for location, nodes in groups:
        if isinstance(nodes, list):
            for index, node in enumerate(nodes):
                if isinstance(node, dict):
                    yield f"{location}[{index}]({node.get('id')})", node


def _check_paths(bundle, extra_check):
    for location, node in _declared_nodes(bundle):
        if node.get("node_type") != "path":
            continue
        field = f"{location}.geometry.svg_path"
        geometry = node.get("geometry")
        data = geometry.get("svg_path") if isinstance(geometry, dict) else None
        try:
            if not parse_path(data):
                raise PathDataError(0, "a scene path must contain at least one moveto")
        except PathDataError as exc:
            raise ValueError(f"{field}: {exc}") from exc
        if extra_check is not None:
            try:
                accepted = extra_check(data)
            except Exception as exc:
                raise ValueError(f"{field}: additional path validator: {exc}") from exc
            require(accepted is True, f"{field}: rejected by additional path validator")


def validate_bundle(bundle, *, path_validator=None):
    """Validate each declared path in full. The optional callback can only add restrictions.

    Return the legacy empty list on success. Inherited path data is checked at its declaration.
    """
    require(set(bundle) == set(RECORDS), "Expected all five records")
    check_values(bundle)
    _check_paths(bundle, path_validator)
    _, checks = validators()
    for key, validator in checks.items():
        validator.validate(bundle[key])
    nodes = check_links(bundle)
    check_parameters(bundle["scene"], nodes)
    states = panel_states(bundle)
    check_reviews(bundle, states)
    if bundle["qa"]["decision"] == "pass":
        for node in nodes:
            if node["node_type"] == "component":
                require(node["geometry"]["component"] != "symbol", f"{node['id']}: placeholder")
    return []
