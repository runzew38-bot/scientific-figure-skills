"""Expand validated PanelState records and check geometry and scientific lineage."""
import math

from geometry_engine import anchor_position


def require(condition, location):
    if not condition:
        raise ValueError(location)


def node_map(nodes, location):
    result = {node["id"]: node for node in nodes}
    require(len(result) == len(nodes), f"{location}: duplicate node ID")
    return result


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
        removed = set(panel["remove"])
        after = {name: modified.get(name, node) for name, node in before.items() if name not in removed}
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


def route_points(edge, nodes, registry):
    """Resolve endpoints after node transforms. Handles are already in panel coordinates."""
    ends = [anchor_position(nodes[edge[k]["node_id"]], edge[k]["anchor"], registry)
            for k in ("start", "end")]
    route = edge["routing"]
    return [ends[0], *route.get("control_points", route.get("waypoints", [])), ends[1]]


def check_route(edge, nodes, registry, canvas, loc):
    route = edge["routing"]
    points = route_points(edge, nodes, registry)
    for x, y in points:
        require(-1e-9 <= x <= canvas["width_mm"] + 1e-9 and -1e-9 <= y <= canvas["height_mm"] + 1e-9,
                f"{loc}: routing outside panel")
    require(math.dist(points[0], points[-1]) > 1e-9, f"{loc}: coincident anchors")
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
