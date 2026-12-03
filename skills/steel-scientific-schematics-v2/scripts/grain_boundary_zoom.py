"""True rectangular zooms of the same editable, projected SVG mother primitives.

ROI and viewport are in the same panel-local units. A common panel transform
maps both into the host page. Rendering is transactional across the ROI list.
"""
from copy import deepcopy
from dataclasses import dataclass
import math
import re
from xml.etree import ElementTree as ET

from geometry_engine import Affine, compose_transform
from style_resolver import number
from svg_document import matrix
from svg_path import NUMBER, parse_path


CORNERS = {"top_left": (0, 0), "top_right": (1, 0),
           "bottom_right": (1, 1), "bottom_left": (0, 1)}
DEFAULT_ANCHORS = (("top_right", "top_left"), ("bottom_right", "bottom_left"))
PRIMITIVES = {"circle", "ellipse", "line", "rect", "polygon", "polyline", "path"}
PAINT = {"fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap",
         "stroke-linejoin", "stroke-opacity", "fill-opacity", "opacity", "fill-rule",
         "stroke-miterlimit", "stroke-dashoffset", "paint-order"}
LABEL_STYLE = {"font-family", "font-size", "font-weight", "font-style", "text-anchor"}
FIELDS = {"id", "source_scene_id", "source_revision", "roi_origin", "roi_width", "roi_height",
          "zoom_scale", "zoom_viewport", "panel_transform", "annotation_layers", "connector_anchors",
          "crop_geometry", "label", "label_position", "frame_style", "leader_style", "label_style"}


def _finite(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("Expected a finite numeric coordinate")
    return float(value)


def _coords(values, count):
    if not isinstance(values, (tuple, list)) or len(values) != count:
        raise ValueError(f"Expected {count} coordinates")
    return tuple(_finite(x) for x in values)


def _identity(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a nonempty source identifier or revision")
    return value


def _xml_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z_][A-Za-z0-9_.-]*", value):
        raise ValueError(f"Invalid local SVG identifier {value!r}")
    return value


def _panel(value):
    if isinstance(value, Affine):
        return value
    if isinstance(value, dict):
        return compose_transform(value)
    return Affine(*_coords(value, 6))


def _svg_values(text):
    if not isinstance(text, str) or not re.fullmatch(
            rf"\s*{NUMBER.pattern}(?:(?:\s*,\s*|\s+){NUMBER.pattern})*\s*", text, re.ASCII):
        raise ValueError("Expected a list of finite numeric SVG coordinates")
    return [_finite(float(x)) for x in NUMBER.findall(text)]


def _svg_matrix(value):
    if value is None:
        return Affine()
    match = re.fullmatch(r"\s*matrix\(([^()]*)\)\s*", value)
    if not match:
        raise ValueError("Use a single SVG matrix for the projected mother geometry")
    return _panel(_svg_values(match[1]))


def _coefficients(transform):
    return [getattr(transform, k) for k in "abcdef"]


@dataclass(frozen=True)
class ZoomMapping:
    roi_origin: tuple
    roi_width: float
    roi_height: float
    zoom_scale: float
    zoom_viewport: tuple
    panel_transform: Affine
    local_zoom: Affine

    @classmethod
    def from_spec(cls, spec):
        if not isinstance(spec, dict) or set(spec) - FIELDS:
            raise ValueError("Unknown zoom layout fields")
        if spec.get("crop_geometry", "rect") != "rect":
            raise ValueError("Only rectangular ROI crops are implemented")
        needed = {"roi_origin", "roi_width", "roi_height", "zoom_scale", "zoom_viewport"}
        if missing := needed - spec.keys():
            raise ValueError(f"Missing zoom layout fields {sorted(missing)}")
        origin = _coords(spec["roi_origin"], 2)
        w, h, scale = (_finite(spec[key]) for key in ("roi_width", "roi_height", "zoom_scale"))
        viewport = _coords(spec["zoom_viewport"], 4)
        x, y, vw, vh = viewport
        if min(w, h, scale, vw, vh) <= 0:
            raise ValueError("ROI dimensions, viewport dimensions and zoom scale must be positive")
        if not all(math.isclose(a, b * scale, rel_tol=1e-12) for a, b in ((vw, w), (vh, h))):
            raise ValueError("Viewport dimensions disagree with the uniform ROI magnification")
        for start, size in zip((*origin, x, y), (w, h, vw, vh)):
            if _finite(start + size) <= start:
                raise ValueError("ROI or viewport corners are indistinguishable at float precision")
        zoom = Affine(scale, 0, 0, scale, x - origin[0] * scale, y - origin[1] * scale)
        return cls(origin, w, h, scale, viewport, _panel(spec.get("panel_transform", Affine())), zoom)

    @property
    def source_to_zoom_page(self):
        """Forward: source panel-local point to inset point on parent page."""
        return self.local_zoom.then(self.panel_transform)

    @property
    def page_to_zoom_page(self):
        """Forward: overview point already on the parent page to the inset on that page."""
        return self.panel_transform.inverse().then(self.source_to_zoom_page)

    def record(self):
        return dict(roi_origin=list(self.roi_origin), roi_width=self.roi_width, roi_height=self.roi_height,
                    zoom_scale=self.zoom_scale, zoom_viewport=list(self.zoom_viewport), crop_geometry="rect",
                    panel_transform=_coefficients(self.panel_transform),
                    source_to_zoom_page=_coefficients(self.source_to_zoom_page),
                    zoom_page_to_source=_coefficients(self.source_to_zoom_page.inverse()))


def _tag(parent, name):
    namespace, _, _ = parent.tag.rpartition("}")
    return (namespace + "}" if namespace else "") + name


def _add(parent, tag, ident, attrs=None):
    return ET.SubElement(parent, _tag(parent, tag), {"id": ident, "data-part": ident, **(attrs or {})})


def _rect_attrs(rect):
    return dict(zip(("x", "y", "width", "height"), map(number, rect)))


def _corner(rect, name):
    if not isinstance(name, str) or name not in CORNERS:
        raise ValueError(f"Unknown rectangle anchor {name!r}")
    x, y, width, height = rect
    u, v = CORNERS[name]
    return x + width * u, y + height * v


def _style(spec, key, defaults):
    new = spec.get(key, {})
    allowed = PAINT | LABEL_STYLE if key == "label_style" else PAINT
    if not isinstance(new, dict) or set(new) - allowed:
        raise ValueError(f"Unsupported presentation attribute in {key}")
    result = {**defaults, **new}
    for name, value in result.items():
        if type(value) in (float, int):
            result[name] = number(_finite(value))
        elif not isinstance(value, str) or "url(" in value.lower():
            raise ValueError(f"Unsupported {key} value")
    return result


def _primitive_number(node, key, default=None):
    value = node.get(key, default)
    if not isinstance(value, str) or not NUMBER.fullmatch(value):
        raise ValueError(f"Invalid {key} on {node.get('id')}")
    return _finite(float(value))


def _validate_primitive(node):
    kind = node.tag.rsplit("}", 1)[-1]
    if kind not in PRIMITIVES or len(node):
        raise ValueError("Use native direct, projected vector primitives in the source group")
    _xml_id(node.get("id"))
    _svg_matrix(node.get("transform"))
    # References, CSS transforms/effects and non-scaling strokes can change the extent or
    # scientific identity of a clone. This interface accepts self-contained vector paint.
    if any(k in node.attrib for k in ("style", "class", "clip-path", "mask", "filter", "vector-effect")):
        raise ValueError("Unsupported inherited effect or CSS on projected primitive")
    if any("url(" in value.lower() for value in node.attrib.values()):
        raise ValueError("Use self-contained native paints on projected geometry")
    if "data-atom-id" in node.attrib:
        if kind != "circle":
            raise ValueError("A projected atom must be a native circle")
        _identity(node.get("data-atom-id"))
    if kind == "path":
        if not parse_path(node.get("d")):
            raise ValueError("Empty projected path")
    elif kind in ("polygon", "polyline"):
        values = _svg_values(node.get("points"))
        if len(values) % 2 or len(values) < (6 if kind == "polygon" else 4):
            raise ValueError("Invalid projected polygon or polyline")
    else:
        offsets = {"circle": ("cx", "cy"), "ellipse": ("cx", "cy"), "rect": ("x", "y"),
                   "line": ("x1", "y1", "x2", "y2")}[kind]
        for key in offsets:
            _primitive_number(node, key, "0")
        for key in {"circle": ("r",), "ellipse": ("rx", "ry"), "rect": ("width", "height"), "line": ()}[kind]:
            if _primitive_number(node, key) <= 0:
                raise ValueError(f"Projected {key} must be positive")


def _disk_hits_rect(node, inherited_paint, roi):
    """Intersect the painted disk with the rectangle, including individually transformed atoms."""
    cx, cy = (_primitive_number(node, k, "0") for k in ("cx", "cy"))
    radius = _primitive_number(node, "r")
    if node.get("stroke", inherited_paint.get("stroke", "none")) != "none":
        width = _primitive_number(node, "stroke-width", inherited_paint.get("stroke-width", "1"))
        if width < 0:
            raise ValueError("Projected stroke width must be nonnegative")
        radius += width / 2
    transform = _svg_matrix(node.get("transform"))
    px, py = transform.apply((cx, cy))
    x, y, w, h = roi
    if x <= px <= x + w and y <= py <= y + h:
        return True
    # Inverse-map the four ROI edges to the original circle basis. Testing their
    # distances also keeps atoms whose centres are outside a corner of the crop.
    inverse = transform.inverse()
    corners = [inverse.apply(_corner(roi, name)) for name in CORNERS]
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if not length:
            raise ValueError("Degenerate transformed ROI edge")
        ux, uy = dx / length, dy / length
        along = max(0, min(length, (cx - ax) * ux + (cy - ay) * uy))
        if math.hypot(ax + along * ux - cx, ay + along * uy - cy) <= radius:
            return True
    return False


def _draw_zoom(source, spec, mapping, scene_id, revision, inherited_paint):
    name = "zoom." + _xml_id(spec.get("id"))
    group = ET.Element(_tag(source, "g"), {"id": name, "data-part": name,
                       "data-source-scene-id": scene_id, "data-source-revision": revision,
                       "transform": matrix(mapping.panel_transform)})
    viewport = mapping.zoom_viewport
    roi = (*mapping.roi_origin, mapping.roi_width, mapping.roi_height)
    clip_id = name + ".clip"
    clip = _add(_add(group, "defs", name + ".definitions"), "clipPath", clip_id,
                {"clipPathUnits": "userSpaceOnUse"})
    _add(clip, "rect", name + ".crop", _rect_attrs(viewport))
    window = _add(group, "g", name + ".window", {"clip-path": f"url(#{clip_id})"})
    paint = {k: v for k, v in source.attrib.items() if k in PAINT}
    detail = _add(window, "g", name + ".geometry", {**paint, "transform": matrix(mapping.local_zoom)})
    copies = {}
    atoms = []
    for obj in source:
        if obj.tag.rsplit("}", 1)[-1] == "circle" and not _disk_hits_rect(obj, inherited_paint, roi):
            continue
        source_id = obj.get("id")
        ident = name + ".object." + source_id
        clone = deepcopy(obj)
        clone.attrib.update({"id": ident, "data-part": ident, "data-source-object-id": source_id})
        detail.append(clone)
        copies[source_id] = ident
        if "data-atom-id" in clone.attrib:
            atoms.append(clone.get("data-atom-id"))
    for clone in detail:
        if (target := clone.get("data-arrow-for")) in copies:
            clone.set("data-arrow-for", copies[target])

    layers = {"frames": True, "leaders": True, "labels": True}
    overrides = spec.get("annotation_layers", {})
    if (not isinstance(overrides, dict) or set(overrides) - layers.keys()
            or any(type(v) is not bool for v in overrides.values())):
        raise ValueError("annotation_layers expects Boolean frames, leaders and labels switches")
    layers.update(overrides)
    frames = _style(spec, "frame_style", {"fill": "none", "stroke": "#345360", "stroke-width": 0.35})
    leaders = _style(spec, "leader_style", {"stroke": "#72868E", "stroke-width": 0.24,
                                            "stroke-dasharray": "1.3 .85"})
    label_style = _style(spec, "label_style", {"font-family": "Arial, sans-serif", "font-size": 3,
                                                "fill": "#20313A"})
    anchor_specs = spec.get("connector_anchors", DEFAULT_ANCHORS)
    if not isinstance(anchor_specs, (list, tuple)):
        raise ValueError("connector_anchors must list pairs of corner names")
    anchors = []
    for idx, pair in enumerate(anchor_specs):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("Each connector must join one ROI corner to one viewport corner")
        start, end = _corner(roi, pair[0]), _corner(viewport, pair[1])
        anchors.append(dict(roi_anchor=pair[0], viewport_anchor=pair[1],
                            source_page=list(mapping.panel_transform.apply(start)),
                            viewport_page=list(mapping.panel_transform.apply(end))))
        if layers["leaders"]:
            _add(group, "line", f"{name}.leader.{idx + 1}",
                 {**leaders, **dict(zip(("x1", "y1", "x2", "y2"), map(number, (*start, *end))))})
    if layers["frames"]:
        _add(group, "rect", name + ".roi-frame", {**frames, **_rect_attrs(roi)})
        _add(group, "rect", name + ".viewport-frame", {**frames, **_rect_attrs(viewport)})
    if "label" in spec:
        content = _identity(spec["label"])
        pos = _coords(spec.get("label_position", (viewport[0], viewport[1] - 1.5)), 2)
        if layers["labels"]:
            _add(group, "text", name + ".label", {**label_style, "x": number(pos[0]), "y": number(pos[1])}).text = content
    elif "label_position" in spec:
        raise ValueError("label_position requires label text")
    record = dict(id=spec["id"], source_scene_id=scene_id, source_revision=revision,
                  **mapping.record(), connector_anchors=anchors, annotation_layers=layers,
                  clip_id=clip_id, source_object_copies=copies, intersecting_atom_ids=atoms)
    return group, record


def append_grain_boundary_zooms(root, source_group, zoom_specs, *, source_scene_id, source_revision):
    """Append independently editable inset(s). Return JSON-safe geometry/identity records.

    source_group is a direct child of root with final projected scientific
    primitives. The projection and display-symbol dimensions are reused exactly;
    an external renderer can namespace local ids and their fragment references.
    All specs must refer to the same mother group, scene revision and panel transform.
    """
    scene_id, revision = _identity(source_scene_id), _identity(source_revision)
    if source_group not in list(root) or source_group.tag.rsplit("}", 1)[-1] != "g":
        raise ValueError("Expected the projected source group directly inside the layout root")
    if not len(source_group):
        raise ValueError("No projected mother geometry")
    for key, expected in (("data-source-scene-id", scene_id), ("data-source-revision", revision)):
        if source_group.get(key, expected) != expected:
            raise ValueError("Declared zoom source identity differs from mother geometry")
    for key, value in source_group.attrib.items():
        if key not in PAINT | {"id", "transform"} and not key.startswith("data-"):
            raise ValueError(f"Unsupported source-group attribute {key}")
        if "url(" in value.lower():
            raise ValueError("Use self-contained native paints on projected geometry")
    for primitive in source_group:
        _validate_primitive(primitive)
    identifiers = [n.get("id") for n in root.iter() if "id" in n.attrib]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Duplicate SVG identifier in source document")
    reserved = set(identifiers)
    if not isinstance(zoom_specs, (list, tuple)) or not zoom_specs:
        raise ValueError("Expected at least one ROI specification")
    source_transform = _svg_matrix(source_group.get("transform"))
    inherited_paint = {**root.attrib, **source_group.attrib}
    groups, records = [], []
    for spec in zoom_specs:
        mapping = ZoomMapping.from_spec(spec)
        if mapping.panel_transform != source_transform:
            raise ValueError("panel_transform differs from the projected mother group")
        if spec.get("source_scene_id", scene_id) != scene_id or spec.get("source_revision", revision) != revision:
            raise ValueError("ROI refers to a different scene or revision")
        group, record = _draw_zoom(source_group, spec, mapping, scene_id, revision, inherited_paint)
        ids = [n.get("id") for n in group.iter()]
        if len(set(ids)) != len(ids) or reserved.intersection(ids):
            raise ValueError("Zoom id collision; use unique ROI ids for this document")
        reserved.update(ids)
        groups.append(group)
        records.append(record)
    root.extend(groups)
    return records
