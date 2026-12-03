"""Render a validated five-record bundle to editable standalone SVG."""
import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from component_renderers import lookup_renderer, render_component
from geometry_engine import compose_transform
from image_assets import ImageAssets
from panel_state import component_key, component_registry, route_points
from render_errors import RenderError
from style_resolver import StyleResolver, number
from svg_document import SVGDocument, child, explicit_heads, matrix
from validate_bundle import declared_nodes, read_json, validate_bundle


def publication_review(bundle):
    qa = bundle["qa"]
    if (qa["scientific"]["status"] != "pass" or qa["checked_revision"] != qa["revision"]
            or qa["decision"] == "fail" or qa["unresolved_issues"]):
        raise RenderError("publication requires scientific review of this revision and resolved findings")
    model = bundle["mechanism"]
    claims = {"claim": model["claim"], "material": model["context"]["material"]}
    for kind in ("objects", "relations", "constraints"):
        claims.update((f"{kind}.{key}", value) for key, value in model[kind].items())
    claims.update((f"condition.{k}", v) for k, v in model["context"]["experimental_conditions"].items())
    for name, item in claims.items():
        evidence = item["evidence"]
        sources = [model["sources"][key] for key in evidence["source_ids"]]
        if evidence["status"] in ("unknown", "requires_confirmation") or not any(
                s["access"] != "unavailable" for s in sources):
            raise RenderError(f"publication: missing scientific evidence for {name}")


def connector_path(edge, nodes, registry):
    points = [" ".join(map(number, xy)) for xy in route_points(edge, nodes, registry)]
    if edge["routing"]["type"] == "cubic_bezier":
        return "M" + points[0] + " C" + " ".join(points[1:])
    return "M" + points[0] + " L" + " L".join(points[1:])


def scope_component_parts(element, name):
    """Prefix editable IDs and their local references once per visible node instance."""
    prefix = "part." + name + "."
    scoped = {}
    for part in element.iter():
        key = part.get("data-part")
        if key is not None:
            local_id = part.get("id", key)
            scoped[local_id] = prefix + key
            part.set("id", prefix + key)
    for part in element.iter():
        for attr in ("data-arrow-for", "data-source-object-id"):
            if attr in part.attrib:
                local = part.get(attr)
                part.set(attr, scoped.get(local, prefix + local))
        clip = part.get("clip-path", "")
        if clip.startswith("url(#") and clip.endswith(")") and clip[5:-1] in scoped:
            part.set("clip-path", "url(#" + scoped[clip[5:-1]] + ")")
        if part.get("data-kind") == "grain-boundary-view":
            meta = json.loads(part.text)
            for zoom in meta["zooms"]:
                zoom["clip_id"] = scoped[zoom["clip_id"]]
                zoom["source_object_copies"] = {scoped[src]: scoped[dst]
                                                for src, dst in zoom["source_object_copies"].items()}
            part.text = json.dumps(meta, allow_nan=False)


def draw_node(doc, layer, node, panel, nodes, styles, registry, assets, mode, arrow_mode):
    kind = node["node_type"]
    name = panel + "." + node["id"]
    attrs = styles.paint(node)
    attrs["id"] = "node." + name
    # Connector d is already in panel coordinates. Its only mapping is the parent viewport.
    if kind != "connector":
        attrs["transform"] = matrix(compose_transform(node["transform"]))
    attrs.update({"data-node": node["id"], "data-kind": kind, "data-role": node["semantic_role"],
                  "data-science": " ".join(node["scientific_ids"]),
                  "data-editable": " ".join(node["editable"]),
                  "data-hierarchy": styles.hierarchy(node["scientific_ids"])})
    if "reference_id" in node:
        attrs["data-reference"] = node["reference_id"]
    if kind == "path":
        child(layer, "path", d=node["geometry"]["svg_path"], **attrs)
    elif kind == "text":
        text = node["text"]
        x, y = map(number, node["anchors"]["origin"])
        child(layer, "text", x=x, y=y, **attrs, **styles.typography(text),
              **{"text-anchor": text["align"], "xml:space": "preserve"}).text = text["content"]
    elif kind == "connector":
        edge = node["connector"]
        attrs.update({"fill": "none", "data-relation": edge["relation_id"],
                      "data-routing": edge["routing"]["type"], "data-line-semantics": edge["line_semantics"],
                      "data-start": ".".join((edge["start"]["node_id"], edge["start"]["anchor"])),
                      "data-end": ".".join((edge["end"]["node_id"], edge["end"]["anchor"]))})
        if arrow_mode == "marker":
            doc.arrowheads(attrs, name, edge["arrow"])
        child(layer, "path", d=connector_path(edge, nodes, registry), **attrs)
        if arrow_mode == "explicit":
            explicit_heads(layer, attrs, route_points(edge, nodes, registry), edge["arrow"])
    elif kind == "image":
        image = node["image"]
        child(layer, "image", href=assets.uri(node), x="0", y="0", width=number(image["width_mm"]),
              height=number(image["height_mm"]), **attrs,
              **{"data-origin": image["origin"], "data-use": image["role"], "data-sha256": image["sha256"]})
    elif kind == "component":
        component, version = component_key(node)
        geometry = render_component(node, registry, mode)
        scope_component_parts(geometry.element, name)
        attrs.update({"data-component": component, "data-version": version,
                      "data-local-editable": " ".join(geometry.editable)})
        if component == "symbol":
            attrs["data-placeholder"] = "non-scientific"
            if attrs["stroke"] == "none":
                attrs["stroke"] = attrs["fill"]
        child(layer, "g", **attrs).append(geometry.element)


def diagnostic_overlay(group, panel, canvas, nodes):
    """Inspector labels live in a separate group and never shift scene geometry."""
    w, h = canvas["width_mm"], canvas["height_mm"]
    overlay = child(group, "g", id="diagnostic." + panel, **{"pointer-events": "none"})
    child(overlay, "rect", width=number(w), height=number(h), fill="none", stroke="#66717c",
          **{"stroke-width": "0.3"})
    labels = child(overlay, "g", fill="#434c56", **{"font-family": "sans-serif"})
    inset = min(2, .03 * w, .04 * h)
    child(labels, "text", x=number(inset), y=number(h - inset),
          **{"font-size": number(min(2.5, w / 20, h / 8))}).text = "DIAGNOSTIC PREVIEW  ·  " + panel
    placeholders = [n for n in nodes.values() if n.get("geometry", {}).get("component") == "symbol"]
    if placeholders:
        # Fragment the inspector into short rows. The fixture positions may coincide.
        entries = [n["id"] + " / " + n["geometry"]["parameters"]["state"] for n in placeholders]
        size = min(2.6, w / max(12, max(map(len, entries))) * 1.5, (h * .55) / (len(entries) + 1))
        for index, label in enumerate(["PLACEHOLDERS", *entries]):
            child(labels, "text", x="2", y=number(h * .35 + index * size * 1.2),
                  **{"font-size": number(size)}).text = label


def render_svg(bundle, *, mode="diagnostic", asset_root=None, asset_grants=(), arrow_mode="marker"):
    """Return UTF-8 SVG bytes. asset_root is the trusted project resource directory."""
    states = validate_bundle(bundle, return_states=True)
    if arrow_mode not in ("explicit", "marker"):
        raise RenderError(f"Unknown arrow mode {arrow_mode!r}")
    if mode not in ("diagnostic", "publication"):
        raise RenderError(f"unknown rendering mode {mode!r}")
    scene, visual = bundle["scene"], bundle["visual"]
    registry = component_registry(scene)
    assets = ImageAssets(asset_root, asset_grants) if asset_root is not None else None
    # Check even declarations removed from the first visible panel.
    for location, node in declared_nodes(bundle):
        if node["node_type"] == "text" and "origin" not in node["anchors"]:
            raise RenderError(f"{location}.text.anchors.origin is required")
        if node["node_type"] == "component":
            try:
                lookup_renderer(component_key(node), mode)
            except RenderError as exc:
                raise RenderError(f"{location}: {exc}") from exc
        if node["node_type"] == "image":
            if assets is None:
                raise RenderError(f"{location}: image requires an explicit resource directory and asset grant")
            try:
                assets.uri(node)
            except (ValueError, OSError, RuntimeError) as exc:
                raise RenderError(f"{location}.image: {exc}") from exc
    if mode == "publication":
        publication_review(bundle)
    doc = SVGDocument(scene, visual, mode)
    for panel_record in bundle["panels"]["panels"]:
        panel = panel_record["id"]
        nodes = states[panel]
        viewport = visual["composition"]["placement"][panel]["viewport"]
        group, scale = doc.panel(panel_record, viewport, figure_clip=arrow_mode == "explicit")
        styles = StyleResolver(visual, scale)
        group.attrib.update(styles.typography())
        layers = {k: child(group, "g", id="layer." + panel + "." + k, **{"data-layer": k})
                  for k in scene["layers"]}
        for node in nodes.values():
            try:
                draw_node(doc, layers[node["layer"]], node, panel, nodes, styles, registry, assets, mode, arrow_mode)
            except RenderError as exc:
                raise RenderError(f"{panel}.{node['id']}: {exc}") from exc
        if mode == "diagnostic":
            diagnostic_overlay(group, panel, scene["panel_canvas"], nodes)
    return doc.serialize()


def write_svg(bundle, destination, **options):
    """Render completely before atomically publishing a file in an existing directory."""
    data = render_svg(bundle, **options)
    destination = Path(destination)
    tmp = NamedTemporaryFile(dir=destination.parent, delete=False)
    staged = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data)
        if options.get("arrow_mode") == "explicit":
            os.link(staged, destination)  # Publish a complete new editor input, never replace its source.
        else:
            staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("diagnostic", "publication"), default="diagnostic")
    parser.add_argument("--arrow-mode", choices=("marker", "explicit"), default="marker")
    parser.add_argument("--asset-root", type=Path)
    parser.add_argument("--asset-grants", type=Path, help="trusted JSON grant list supplied by the operator")
    args = parser.parse_args()
    write_svg(read_json(args.bundle), args.output, mode=args.mode, arrow_mode=args.arrow_mode, asset_root=args.asset_root,
              asset_grants=read_json(args.asset_grants) if args.asset_grants else ())
