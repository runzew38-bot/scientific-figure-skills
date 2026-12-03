"""Validate frozen M1.2 records, path data and their links. No rendering, network or artifact I/O."""
import json
import math
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path


from geometry_engine import GeometryError, anchor_position, compose_transform, panel_to_figure
from crystal_components import VERSION as CRYSTAL_VERSION, validate_lattice
from crystal_structure import PROTOTYPES
from dislocation_components import validate_component as validate_dislocation
from dislocation_model import IMPLEMENTED, RESERVED, check_glide_panels
from grain_boundary_components import COMPONENTS as BOUNDARIES, scientific_key, validate_component as validate_boundary
from phase_components import COMPONENTS as PHASES, validate_component as validate_phase
from panel_state import component_key, component_registry, panel_states, require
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


def check_parameters(scene, nodes, *, require_confirmed=False):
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
            if key[0] in RESERVED:
                raise ValueError(f"{node['id']}: {key[0]} is an interface-only dislocation component")
            if key[0] in PHASES:
                params = node["geometry"]["parameters"]
                require(key[1] == CRYSTAL_VERSION, f"{node['id']}: unsupported phase component version")
                require(node["semantic_role"] == "scientific" and scientific_key(params["science_id"])
                        in node["scientific_ids"], f"{node['id']}: unbound phase science object")
                require(params["source_scene_id"] == scene["scene_id"] and params["source_revision"] == scene["revision"],
                        f"{node['id']}: inconsistent mother scene or revision")
                validate_phase(key[0], params, require_confirmed=require_confirmed)
            if key[0] in BOUNDARIES:
                params = node["geometry"]["parameters"]
                require(key[1] == CRYSTAL_VERSION, f"{node['id']}: unsupported grain-boundary version")
                require(node["semantic_role"] == "scientific" and scientific_key(params["grain_boundary_id"])
                        in node["scientific_ids"], f"{node['id']}: unbound grain boundary")
                require(params["source_scene_id"] == scene["scene_id"] and params["source_revision"] == scene["revision"],
                        f"{node['id']}: inconsistent mother scene or revision")
                validate_boundary(key[0], params, require_confirmed=require_confirmed)
            if key[0] in IMPLEMENTED:
                params = node["geometry"]["parameters"]
                require(key[1] == CRYSTAL_VERSION, f"{node['id']}: unsupported dislocation version")
                require(node["semantic_role"]=="scientific" and params.get("model",{}).get("dislocation_id")
                        in node["scientific_ids"], f"{node['id']}: unbound scientific feature")
                try:
                    validate_dislocation(key[0], params, require_confirmed=require_confirmed)
                except (ValueError, KeyError, TypeError) as exc:
                    raise ValueError(f"{node['id']}.geometry.parameters: {exc}") from exc
            if key[0] in PROTOTYPES and key[1] == CRYSTAL_VERSION:
                try:
                    validate_lattice(key[0], node["geometry"]["parameters"], require_confirmed=require_confirmed)
                except (ValueError, KeyError, TypeError) as exc:
                    raise ValueError(f"{node['id']}.geometry.parameters.structure: {exc}") from exc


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


def declared_nodes(bundle):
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
    for location, node in declared_nodes(bundle):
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


def validate_bundle(bundle, *, path_validator=None, return_states=False):
    """Validate each declared path in full. The optional callback can only add restrictions.

    Return the checked panel snapshots on request, otherwise the legacy empty list.
    Inherited path data is checked at its declaration.
    """
    require(set(bundle) == set(RECORDS), "Expected all five records")
    check_values(bundle)
    _check_paths(bundle, path_validator)
    _, checks = validators()
    for key, validator in checks.items():
        validator.validate(bundle[key])
    nodes = check_links(bundle)
    qa = bundle["qa"]
    check_parameters(bundle["scene"], nodes, require_confirmed=qa["scientific"]["status"] == "pass"
                     or qa["decision"] == "pass")
    states = panel_states(bundle)
    check_glide_panels(bundle, states)
    check_reviews(bundle, states)
    if bundle["qa"]["decision"] == "pass":
        for node in nodes:
            if node["node_type"] == "component":
                require(node["geometry"]["component"] != "symbol", f"{node['id']}: placeholder")
    return states if return_states else []
