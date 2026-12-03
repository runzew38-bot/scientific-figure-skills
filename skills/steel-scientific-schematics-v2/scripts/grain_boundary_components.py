"""Editable native SVG views of a provenance-bound grain-boundary candidate.

Physical vectors and periodic images are in the candidate Cartesian frame (Å).
Layout, crop and inset coordinates are in component-local millimetres.
"""
from functools import lru_cache
import hashlib
from itertools import product
import json
import math
import re
from xml.etree import ElementTree as ET

from crystal_components import VERSION, obj
from crystal_structure import cartesian, cross, dot, fractional, unit
from svg_document import child


COMPONENTS = ("bicrystal", "symmetric_tilt_grain_boundary", "twist_grain_boundary",
              "twin_boundary", "grain_boundary_plane", "grain_boundary_local_zoom",
              "grain_boundary_defect_overlay")
TITLES = dict(zip(COMPONENTS, ("Bicrystal", "Symmetric tilt grain boundary",
                   "Twist grain boundary", "Coherent twin geometry", "Grain-boundary plane",
                   "Boundary detail", "Boundary with dislocation overlay"), strict=True))
EDITABLE = ("grain_A_sites", "grain_B_sites", "boundary_plane", "orientation", "annotations")
PAINT = {"A": "#2C6484", "B": "#B87635", "plane": "#397968", "ink": "#223542",
         "muted": "#566571", "contact": "#A83436", "defect": "#744883"}


def descriptor(name):
    if name not in COMPONENTS:
        raise ValueError(f"Unknown grain-boundary component {name}")
    nonempty = {"type": "string", "minLength": 1}
    chunks = {"type": "array", "minItems": 1, "maxItems": 256,
              "items": {"type": "string", "minLength": 1, "maxLength": 4096}}
    record = obj({"format": {"const": "utf8-json-pages/1"}, "sha256": {"type":"string","pattern":"^[a-f0-9]{64}$"},
                  "pages": {"type":"array","minItems":1,"maxItems":256,"items":chunks}}, ("format","sha256","pages"))
    vec = {"type":"array","items":{"type":"number"},"minItems":3,"maxItems":3}
    positive = {"type":"number","exclusiveMinimum":0}
    view = obj({"mode": {"enum": ["section", "spatial"]}, "camera_lab":vec, "up_lab":vec,
                "half_extents_angstrom":dict(vec,items=positive), "section_thickness_angstrom":positive}, ["mode"])
    fields = dict(spec=record, candidate=record, view=view, title=nonempty, grain_boundary_id=nonempty,
                  source_scene_id=nonempty, source_revision=nonempty)
    if name == "grain_boundary_local_zoom":
        fields["zooms"] = {"type": "array", "minItems": 1, "items": {"type": "object"}}
    if name == "grain_boundary_defect_overlay":
        fields["overlay"] = record
    schema = obj(fields, fields)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    editable = [*EDITABLE]
    if name == "grain_boundary_local_zoom":
        editable.extend(["crop", "inset", "leaders"])
    if name == "grain_boundary_defect_overlay":
        editable.extend(["dislocation_line", "core", "burgers_vector"])
    requirements = ["spec.qa.record_binding_sha256", "atomistic: candidate.source and candidate.atom_lineage"]
    if name in ("bicrystal", "grain_boundary_plane"):
        requirements.append("indexed geometry without candidate: both versioned parent crystals, verified orientations and reciprocal normals")
    if name == "bicrystal":
        requirements.append("schematic without candidate: named regions and conceptual source locator")
    if name == "grain_boundary_defect_overlay":
        requirements.append("overlay.definition, overlay.source and verified host binding")
    return dict(component_id=name, component_version=VERSION, parameter_schema=schema,
                coordinate_system="node_local_mm", default_anchors={"origin": [0, 0]},
                renderer_interface="sfd.component.v1", status="implemented", editable_fields=editable,
                geometric_constraints=["Common Cartesian frame in angstrom, orthographic screen projection",
                                       "Bound candidate coordinates and parent atom lineage"],
                source_requirements=requirements)


def scene_registration(name):
    return {k: v for k, v in descriptor(name).items() if k not in ("status", "editable_fields", "source_requirements")}


def scientific_key(identifier):
    """Preserve the source identifier even when the frozen SceneSpec needs a separate slug."""
    if re.fullmatch(r"[a-z][a-z0-9_-]*", identifier) and identifier != "sites":
        return identifier
    return "gb-" + hashlib.sha256(identifier.encode("utf-8")).hexdigest()


def pack_resource(value):
    """Lossless self-contained JSON; frozen SceneSpec permits ≤4096 chars and ≤256 entries per array."""
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    chunks = [raw[i:i+4096] for i in range(0,len(raw),4096)]
    pages = [chunks[i:i+256] for i in range(0,len(chunks),256)]
    if len(pages) > 256:
        raise ValueError("Embedded science resource exceeds the frozen SceneSpec capacity")
    return dict(format="utf8-json-pages/1", sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(), pages=pages)


def unpack_resource(value):
    raw = "".join(chunk for page in value["pages"] for chunk in page)
    if value["format"] != "utf8-json-pages/1" or hashlib.sha256(raw.encode("utf-8")).hexdigest() != value["sha256"]:
        raise ValueError("Bound science resource format or SHA-256 mismatch")
    return json.loads(raw)


@lru_cache(maxsize=len(COMPONENTS))
def _validator(name):
    from jsonschema import Draft202012Validator
    return Draft202012Validator(descriptor(name)["parameter_schema"])


def validate_component(name, p, *, require_confirmed=False):
    from grain_boundary_model import verify_record_binding
    _validator(name).validate(p)
    p = {**p, **{key:unpack_resource(p[key]) for key in ("spec","candidate","overlay") if key in p}}
    spec, candidate = p["spec"], p["candidate"]
    if not isinstance(spec, dict) or p["grain_boundary_id"] != spec.get("grain_boundary_id"):
        raise ValueError("Science resource does not bind the named boundary")
    verify_record_binding(spec, candidate)
    g = spec["qa"]["geometry"]
    if require_confirmed:
        raise ValueError("Grain-boundary component scientific review is pending")
    if candidate is None and spec["source"]["kind"] == "schematic":
        if name == "bicrystal" and spec["qa"]["checks"]["atom_identity"]["status"] != "blocked":
            return g, p
        raise ValueError(f"{name} requires a bound atomistic candidate for this source mode")
    checks = spec["qa"]["checks"]
    for key in ("orientations", "rotation_angle", "rotation_axis", "sigma", "boundary_planes", "interface_normal",
                "boundary_translation", "lattice_matching", "atom_identity", "periodic_images", "atom_deletions",
                "source_integrity", "revision_consistency"):
        if checks[key]["status"] == "blocked":
            raise ValueError(f"Blocked scientific geometry or provenance: {key}")
    if spec["source"]["kind"] == "file_supported" and checks["source_integrity"]["status"] != "pass":
        raise ValueError("File-supported drawing requires verified characterization source")
    if candidate is None:
        if name not in ("bicrystal","grain_boundary_plane"):
            raise ValueError(f"{name} requires an atomistic candidate")
        if not spec.get("parent_crystals") or any(checks[k]["status"] != "pass" for k in
                ("source_integrity","revision_consistency","orientations","boundary_planes","interface_normal")):
            raise ValueError("Indexed geometry requires verified parents, orientations and both reciprocal normals")
        if "section_thickness_angstrom" in p["view"] or "half_extents_angstrom" in p["view"]:
            raise ValueError("A physical sampling volume requires an assembled candidate")
        return g, p
    if candidate["mapping_status"] != "resolved":
        raise ValueError("An atomistic view requires resolved parent and image lineage")
    expected = {"symmetric_tilt_grain_boundary": "symmetric_tilt", "twist_grain_boundary": "twist"}
    if name in expected and g["boundary_character"] != expected[name]:
        raise ValueError(f"{name} disagrees with checked boundary character {g['boundary_character']}")
    if name == "twin_boundary" and not g["twin_geometry"]:
        raise ValueError("A twin component requires checked twin geometry")
    if name == "grain_boundary_defect_overlay":
        from grain_boundary_overlay import bind_boundary_defect
        overlay = p["overlay"]
        checked = bind_boundary_defect(candidate, overlay["definition"],
                                       plane_point_angstrom=g["plane_point_lab_angstrom"])
        if checked != overlay:
            raise ValueError("Stale or inconsistent bound dislocation overlay")
    return g, p


def default_zoom():
    return dict(id="detail", roi_origin=[43, 35], roi_width=21, roi_height=19, zoom_scale=2.6,
                zoom_viewport=[117, 23, 54.6, 49.4], panel_transform=[1, 0, 0, 1, 0, 0],
                connector_anchors=[["top_right", "top_left"], ["bottom_right", "bottom_left"]],
                annotation_layers={"frames": True, "leaders": True, "labels": True},
                label="Interface detail  ·  2.6×", label_position=[117, 20])


def plus(a, b):
    return tuple(x + y for x, y in zip(a, b, strict=True))


def minus(a, b):
    return tuple(x - y for x, y in zip(a, b, strict=True))


def times(factor, v):
    return tuple(factor * x for x in v)


def triplet(values):
    return " ".join(f"{x:.12g}" for x in values)


def miller(values, brackets):
    return brackets[0] + " ".join(str(int(v)).replace("-", "−") for v in values) + brackets[1]


def scalar_text(v):
    return format(v, ".9g") if isinstance(v, float) else str(v)


def part(group, tag, key, **attrs):
    return child(group, tag, id=key, **{"data-part": key}, **{k: scalar_text(v) for k, v in attrs.items()})


def label(group, key, x, y, text, size=3, fill=None, **attrs):
    part(group, "text", key, x=x, y=y, fill=fill or PAINT["ink"], stroke="none",
         **{"font-family": "Arial, sans-serif", "font-size": size}, **attrs).text = text


def line(group, key, a, b, stroke, width, **attrs):
    return part(group, "line", key, x1=a[0], y1=a[1], x2=b[0], y2=b[1],
                fill="none", stroke=stroke, **{"stroke-width": width}, **attrs)


def arrow(group, key, a, b, stroke, width=.54, **attrs):
    dx, dy = minus(b, a)
    length = math.hypot(dx, dy)
    if length < 1e-6:
        raise ValueError(f"Projection collapses {key} direction")
    line(group, key, a, b, stroke, width, **attrs)
    ux, uy = dx / length, dy / length
    size = min(3.9 * width, .45 * length)
    base = minus(b, (ux * size, uy * size))
    vertices = [plus(base, (-uy * size * .48, ux * size * .48)), b,
                plus(base, (uy * size * .48, -ux * size * .48))]
    part(group, "polygon", key + "-head", points=" ".join(f"{x:.8g},{y:.8g}" for x, y in vertices),
         fill=stroke, stroke="none", **{"data-arrow-for": key})


def direction_glyph(group, key, view, direction, origin, color, length, width, **attrs):
    xy = (dot(direction, view.right), -dot(direction, view.up))
    if math.hypot(*xy) > 1e-6:
        arrow(group, key, origin, plus(origin, times(length, xy)), color, width, **attrs)
        return ""
    toward = dot(direction, view.front) > 0
    x, y = origin
    part(group, "circle", key, cx=x, cy=y, r=1.4, stroke=color, fill="none",
         **{"stroke-width": .3}, **attrs)
    if toward:
        part(group, "circle", key + "-head", cx=x, cy=y, r=.4, fill=color, stroke="none",
             **{"data-arrow-for":key})
    else:
        part(group, "path", key + "-head", d=f"M{x-.6} {y-.6}l1.2 1.2m-1.2 0l1.2 -1.2",
             fill="none", stroke=color, **{"stroke-width":.27, "data-arrow-for":key})
    return " toward viewer" if toward else " away from viewer"


class View:
    """A physical box and its orthographic projection, with the camera in the common lab frame."""
    def __init__(self, g, candidate, settings, overlay):
        self.rows = candidate["structure"]["lattice_vectors"]
        self.center = tuple(g["plane_point_lab_angstrom"])
        self.normal = unit(g["boundary_normal_lab"])
        self.mode = mode = settings["mode"]
        axis = unit(g["axis_lab"]) if g.get("axis_lab") is not None else unit(self.rows[0])
        along = axis if abs(dot(axis, self.normal)) < .999 else self.rows[0]
        if overlay:
            # Keep the physical Burgers translation visible along screen x.
            b = overlay["burgers_cartesian_angstrom"]
            lateral = minus(b, times(dot(b, self.normal), self.normal))
            if math.hypot(*lateral) > 1e-8:
                along = cross(self.normal, lateral)
            self.center = self.on_plane(overlay["core_cartesian_angstrom"])
        camera = unit(settings["camera_lab"]) if "camera_lab" in settings else None
        if camera is not None and mode == "section":
            if abs(dot(camera, self.normal)) > 1e-7:
                raise ValueError("An edge-on section requires a camera tangent to the interface plane")
            along = camera
        self.depth = unit(minus(along, times(dot(along, self.normal), self.normal)))
        self.across = unit(cross(self.depth, self.normal))
        self.front = camera or (self.depth if mode == "section" else
                                unit(plus(self.depth, plus(times(.56, self.normal), times(.25, self.across)))))
        if mode == "spatial" and abs(dot(self.front,self.normal)) < 1e-7:
            raise ValueError("Select section mode for a camera tangent to the boundary")
        up = unit(settings["up_lab"]) if "up_lab" in settings else (
            self.normal if abs(dot(self.front,self.normal)) < .99999 else self.depth)
        self.right = unit(cross(self.front, up))
        self.up = unit(cross(self.right, self.front))
        a = math.hypot(*candidate["crystal_a"]["lattice_vectors"][0])
        height = abs(dot(self.normal, self.rows[2]))
        self.extents = (3.35 * a, (.52 if mode == "section" else 1.15) * a, min(1.98 * a, .43 * height))
        if "half_extents_angstrom" in settings:
            self.extents = tuple(settings["half_extents_angstrom"])
            if self.extents[2] >= .5 * height:
                raise ValueError("Normal half-extent reaches the second periodic interface")
        if "section_thickness_angstrom" in settings:
            half = .5 * settings["section_thickness_angstrom"]
            if mode != "section" or ("half_extents_angstrom" in settings and
                                     not math.isclose(half,self.extents[1],rel_tol=1e-10)):
                raise ValueError("Section thickness requires an edge-on view and the same physical depth extent")
            self.extents = (self.extents[0],half,self.extents[2])
        self.screen_center = (54, 47)
        deviations = [self.offset_coords(v) for v in self.corners()]
        self.scale = min(46.5 / max(abs(v[0]) for v in deviations), 26.8 / max(abs(v[1]) for v in deviations))

    def on_plane(self, point):
        return minus(point, times(dot(minus(point, self.center), self.normal), self.normal))

    def shift_center_to_pair(self, contact, sites):
        # Translate the pair to the selected periodic boundary before centering the crop.
        a = sites[contact["first"]["derived_atom_id"]]["cartesian_coordinates"]
        b = plus(sites[contact["second"]["derived_atom_id"]]["cartesian_coordinates"],
                 cartesian(contact["pair_pbc_shift"], self.rows))
        mid = times(.5, plus(a, b))
        image = round(dot(minus(self.center, mid), self.normal) / dot(self.rows[2], self.normal))
        mid = plus(mid, times(image, self.rows[2]))
        if abs(dot(minus(mid, self.center), self.normal)) <= .45 * self.extents[2]:
            self.center = self.on_plane(mid)
            return True
        return False

    def point(self, x, y, z):
        return plus(self.center, plus(times(x, self.across), plus(times(y, self.depth), times(z, self.normal))))

    def corners(self):
        return [self.point(*[s * h for s, h in zip(signs, self.extents)]) for signs in product((-1, 1), repeat=3)]

    def offset_coords(self, xyz):
        delta = minus(xyz, self.center)
        return dot(delta, self.right), -dot(delta, self.up)

    def project(self, xyz):
        return plus(self.screen_center, times(self.scale, self.offset_coords(xyz)))

    def samples(self, sites):
        # Exact enclosing fractional box, followed by the oriented physical crop.
        box = list(zip(*(fractional(xyz, self.rows) for xyz in self.corners())))
        ranges = [(min(values), max(values)) for values in box]
        result = []
        for site in sites:
            image_ranges = [range(math.ceil(low - f - 1e-7), math.floor(high - f + 1e-7) + 1)
                            for (low, high), f in zip(ranges, site["fractional_coordinates"], strict=True)]
            if math.prod(len(r) for r in image_ranges) * len(sites) > 2_000_000:
                raise ValueError("Physical window exceeds the two-million site/image search budget")
            for shift in product(*image_ranges):
                xyz = plus(site["cartesian_coordinates"], cartesian(shift, self.rows))
                delta = minus(xyz, self.center)
                if all(abs(dot(delta, axis)) <= extent + 1e-7
                       for axis, extent in zip((self.across, self.depth, self.normal), self.extents, strict=True)):
                    result.append((dot(delta, self.front), site, shift, xyz))
        return sorted(result, key=lambda a: (a[0], a[1]["derived_atom_id"], a[2]))


def draw_site(group, view, sample, row, transform):
    _, site, shift, xyz = sample
    side, ident = site["side"], site["derived_atom_id"]
    token = hashlib.sha256(ident.encode("utf-8")).hexdigest()[:20]
    key = "site." + token + "." + ".".join(map(str, shift))
    x, y = view.project(xyz)
    parent_shift = plus(row["image_shift"], cartesian(shift, transform["full_period_matrix"]))
    position = minus(xyz, view.center)
    depth_weight = (1 + dot(position, view.depth) / view.extents[1]) / 2
    radius = (.88 if view.mode == "section" else .72) + .20 * depth_weight
    part(group, "circle", key, cx=x, cy=y, r=radius, fill=PAINT[side], stroke="#FFFFFF",
         **{"stroke-width": .19, "fill-opacity": .66 + .34 * depth_weight,
            "data-atom-id": ident, "data-side": side, "data-scientific-id": row["atom_lineage_id"],
            "data-parent-atom-id": row["parent_atom_id"], "data-parent-crystal-id": row["crystal_id"],
            "data-parent-revision": row["crystal_revision"], "data-transform-id": row["transformation_id"],
            "data-parent-image-shift": triplet(parent_shift), "data-output-image-shift": triplet(shift),
            "data-xyz-angstrom": triplet(xyz), "data-element": " ".join(i["element"] for i in site["species"])})


def draw_plane(group, view, geometry):
    hx, hy, _ = view.extents
    attrs = {"data-normal-lab": triplet(view.normal), "data-plane-point-angstrom": triplet(view.center),
             "data-plane-hkl-a": triplet(geometry["plane_hkl"]["A"]),
             "data-plane-hkl-b": triplet(geometry["plane_hkl"]["B"])}
    if view.mode == "section":
        ends = [view.project(view.point(x, 0, 0)) for x in (-hx, hx)]
        line(group, "boundary-trace", *ends, PAINT["plane"], .48, **attrs)
    else:
        corners = [view.point(sx * hx, sy * hy, 0) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        points = " ".join(f"{x:.8g},{y:.8g}" for x, y in map(view.project, corners))
        part(group, "polygon", "boundary-plane", points=points, stroke=PAINT["plane"], fill="#91BDAD",
             **{"stroke-width": .44, "fill-opacity": .35, "data-vertices-angstrom": json.dumps(corners)}, **attrs)


def draw_contacts(group, view, samples, contacts):
    by_atom = {}
    for _, site, shift, xyz in samples:
        by_atom.setdefault(site["derived_atom_id"], {})[shift] = xyz
    visible = []
    for index, contact in enumerate(contacts):
        first, second = (contact[k]["derived_atom_id"] for k in ("first", "second"))
        target = by_atom.get(second, {})
        for shift, a in by_atom.get(first, {}).items():
            other = plus(shift, contact["pair_pbc_shift"])
            if other not in target:
                continue
            b = target[other]
            if not math.isclose(math.dist(a, b), contact["distance_angstrom"], abs_tol=1e-5):
                raise ValueError("Highlighted periodic contact disagrees with archived distance")
            midpoint = times(.5, plus(a, b))
            visible.append((math.dist(midpoint, view.center), index, contact, a, b, first, second, shift, other))
    if not visible:
        return None
    _, index, contact, a, b, first, second, shift, other = min(visible, key=lambda row: row[:2])
    endpoints = [view.project(v) for v in (a, b)]
    line(group, "short-contact", *endpoints, PAINT["contact"], .8,
         **{"data-first-atom": first, "data-second-atom": second, "data-contact-index": index,
            "data-distance-angstrom": contact["distance_angstrom"], "data-first-output-image-shift": triplet(shift),
            "data-second-output-image-shift": triplet(other)})
    for i, (x, y) in enumerate(endpoints):
        part(group, "circle", f"short-contact-end-{i}", cx=x, cy=y, r=1.48, fill="none",
             stroke=PAINT["contact"], **{"stroke-width": .41})
    return contact


def draw_defect(group, annotations, view, overlay):
    ends = overlay["line_endpoints_cartesian_angstrom"]
    core = overlay["core_cartesian_angstrom"]
    burg = overlay["burgers_cartesian_angstrom"]
    source = {"data-defect-id": overlay["dislocation_id"], "data-source-locator": overlay["source"]["locator"]}
    line(group, "dislocation-line", *map(view.project, ends), PAINT["defect"], .63,
         **source, **{"data-endpoints-angstrom": json.dumps(ends), "stroke-dasharray": "2.4 .65"})
    center, tip = map(view.project, (core, plus(core, burg)))
    arrow(group, "burgers-vector", center, tip, PAINT["defect"], .7, **source,
          **{"data-b-angstrom": triplet(burg), "data-start-angstrom": triplet(core)})
    part(group, "circle", "dislocation-core", cx=center[0], cy=center[1], r=1.24, fill="white",
         stroke=PAINT["defect"], **{"stroke-width": .48, "data-core-angstrom": triplet(core)}, **source)
    label(annotations, "burgers-label", tip[0], tip[1] - 1.85, "b", 3.1, PAINT["defect"],
          **{"font-style": "italic"})


def draw_directions(annotations, view, g, candidate):
    # Use the same parent direction on each side, choosing a low-index family
    # whose projections distinguish the orientations without foreshortening to zero.
    options = ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, -1, 0), (1, 0, -1), (0, 1, -1))
    def vectors(uvw):
        result = []
        for side in ("a", "b"):
            parent = cartesian(uvw, candidate["crystal_" + side]["lattice_vectors"])
            direction = unit(tuple(dot(row, parent) for row in candidate["orientation_" + side]))
            result.append((direction, (dot(direction, view.right), -dot(direction, view.up))))
        return result
    def score(uvw):
        (_, a), (_, b) = vectors(uvw)
        length = min(math.hypot(*a), math.hypot(*b))
        return length * math.dist(a, b), length
    selected = max(options, key=score)
    label(annotations, "direction-heading", 113, 54.4, "Parent direction  " + miller(selected, "[]"), 3.05)
    for side, (v, xy), x in zip("AB", vectors(selected), (117, 142), strict=True):
        start = (x + 7, 64.2)
        arrow(annotations, "direction-" + side, start, plus(start, times(6.5, xy)), PAINT[side],
              **{"data-uvw": triplet(selected), "data-unit-direction-lab": triplet(v)})
        label(annotations, "direction-label-" + side, x, 65.3, side, 2.8, PAINT[side])


def annotations(root, view, name, p, g, contact):
    candidate = p["candidate"]
    label(root, "title", 5, 8.3, p["title"], 5.1, **{"font-weight": "bold"})
    sigma = f"Σ{g['sigma']}" if p["spec"]["qa"]["checks"]["sigma"]["status"] == "pass" else "CSL index unverified"
    angle = f"{g['angle_deg']:.2f}°" if g.get("angle_deg") is not None else "Rotation angle unresolved"
    uvw = g["axis_uvw"].get("A")
    axis_index = f"rotation axis {miller(uvw, '[]')} in A" if uvw else "rotation axis indices unresolved"
    subtitle = "   ·   ".join((sigma,angle,axis_index))
    label(root, "subtitle", 5, 14, subtitle, 3.15, PAINT["muted"])
    if name != "grain_boundary_local_zoom":
        label(root, "plane-heading", 113, 24.4, "Boundary planes", 3.65, **{"font-weight": "bold"})
        for side, y in zip("AB", (31.5, 37.8)):
            part(root, "circle", "legend-dot-" + side, cx=114.2, cy=y-1, r=1.15,
                 fill=PAINT[side], stroke="none")
            label(root, "plane-index-" + side, 118, y,
                  f"Grain {side}    " + miller(g["plane_hkl"][side], "()"), 3.2)
        direction_glyph(root, "boundary-normal", view, view.normal, (114.2,47), PAINT["plane"], 5.7, .48,
                        **{"data-normal-lab": triplet(view.normal)})
        label(root, "normal-label", 118, 46, "Shared plane normal  n", 2.85, PAINT["plane"])
        draw_directions(root, view, g, candidate)
        axis_text = "Rotation axis unresolved"
        if g.get("axis_lab") is not None:
            axis = unit(g["axis_lab"])
            axis_text = "Rotation axis" + direction_glyph(root, "rotation-axis", view, axis, (114.2,75),
                                      PAINT["ink"], 5.7, .46, **{"data-axis-lab": triplet(axis)})
        label(root, "axis-label", 119, 75.8, axis_text, 2.85)
    else:
        for side, x in zip("AB", (117, 146)):
            part(root, "circle", "legend-dot-" + side, cx=x, cy=77.5, r=1, fill=PAINT[side], stroke="none")
            label(root, "plane-index-" + side, x + 2.7, 78.4,
                  side + "  " + miller(g["plane_hkl"][side], "()"), 2.7)
    mode_text = "Edge-on section" if view.mode == "section" else "Oblique orthographic view"
    label(root, "view-caption", 5, 79.4, mode_text, 2.9, PAINT["muted"])
    bar_start, bar_end = (78, 78.5), (78 + 5 * view.scale, 78.5)
    line(root, "scale-bar", bar_start, bar_end, PAINT["ink"], .53,
         **{"data-length-angstrom": 5})
    label(root, "scale-label", (bar_start[0] + bar_end[0]) / 2, 76.6, "5 Å", 2.7,
          **{"text-anchor": "middle"})
    line(root, "footer-rule", (5, 82.4), (174, 82.4), "#CED7D7", .22)
    if contact:
        message = f"Short contact   {contact['distance_angstrom']:.3f} Å"
        if "reference_distance_angstrom" in contact and "distance_ratio" in contact:
            message += (f"    ·    parent reference {contact['reference_distance_angstrom']:.3f} Å"
                        f"    ·    ratio {contact['distance_ratio']:.3f}")
        else:
            message += "    ·    parent reference unresolved"
        label(root, "contact-evidence", 5, 87.3, message, 3.0, PAINT["contact"])
    elif candidate["qa"]["short_contacts"]:
        label(root, "contact-evidence", 5, 87.3, "Short contacts in candidate outside displayed crop",
              3.0, PAINT["contact"])
    elif name == "grain_boundary_defect_overlay":
        support = {"ideal":"Ideal", "file_backed":"File-supported", "conceptual":"Conceptual"}.get(
                    p["overlay"]["model_type"], p["overlay"]["model_type"])
        label(root, "overlay-caption", 5, 87.3,
              support + " dislocation overlay   ·   dashed line: dislocation   ·   ring: core   ·   b: Burgers vector",
              2.92, PAINT["defect"])
    elif name == "grain_boundary_local_zoom":
        label(root, "inset-caption", 5, 87.3, "Inset reuses the projected mother sites and boundary trace.", 2.95)
    else:
        legend = "Boundary trace" if view.mode == "section" else "Boundary plane"
        label(root, "plane-caption", 5, 87.3, legend + " in green    ·    periodic images of the two parent grains",
              2.95, PAINT["muted"])
    support = "File-supported geometry" if p["spec"]["evidence_status"] == "file_supported" else "Generated candidate"
    review = p["spec"]["qa"]["status"].replace("_", " ")
    label(root, "review-label", 5, 92.1,
          f"{support}    ·    boundary QA {review}    ·    scientific review pending",
          2.85, PAINT["muted"])


def render_regions(p, anchors):
    spec = p["spec"]
    root = ET.Element("g", {"transform":"translate(" + triplet(anchors["origin"]) + ")",
                            "data-boundary-id":spec["grain_boundary_id"], "data-evidence":"conceptual",
                            "data-source-locator":spec["source"]["locator"], "data-review":"pending"})
    label(root, "title", 5, 8.3, p["title"], 5.1, **{"font-weight":"bold"})
    label(root, "subtitle", 5, 14, "Conceptual grain regions", 3.15, PAINT["muted"])
    regions = [("A", "12,24 83,24 94,67 12,67", "#D4E4EB", 35),
               ("B", "83,24 164,24 164,67 94,67", "#F1E2D1", 112)]
    for side, points, fill, x in regions:
        part(root, "polygon", "region-" + side, points=points, fill=fill, stroke="none",
             **{"data-parent-crystal-id":spec["crystal_" + side.lower() + "_id"],"data-side":side})
        label(root, "region-label-" + side, x, 47, "Grain " + side, 4.1, PAINT[side])
    line(root, "conceptual-boundary", (83,24), (94,67), PAINT["plane"], .65)
    label(root, "review-label", 5, 82, "Schematic boundary    ·    orientation and atomic positions unspecified",
          3.05, PAINT["muted"])
    label(root, "review-status", 5, 91, "Scientific review pending", 2.85, PAINT["muted"])
    return root


def render_indexed(p, g, anchors):
    """Draw two measured/declared basis frames and a free plane through an arbitrary origin."""
    from types import SimpleNamespace
    spec, settings = p["spec"], p["view"]
    normal = unit(g["boundary_normal_lab"])
    lab = {}
    for side in "AB":
        rot = spec["grain_" + side.lower() + "_orientation"]
        lab[side] = [tuple(dot(row, v) for row in rot) for v in spec["parent_lattice_vectors_angstrom"][side]]
    candidate_tangents = [minus(v,times(dot(v,normal),normal)) for v in lab["A"]]
    u = unit(max(candidate_tangents,key=lambda v: math.hypot(*v)))
    v = unit(cross(normal,u))
    section = settings["mode"] == "section"
    front = unit(settings.get("camera_lab",v if section else plus(v,plus(times(.4,u),times(.62,normal)))))
    edge = abs(dot(front,normal)) < 1e-7
    if section != edge:
        raise ValueError("Choose section for an edge-on indexed plane and spatial for an oblique or face-on view")
    up_hint = settings.get("up_lab",normal if abs(dot(front,normal)) < .99999 else v)
    right = unit(cross(front,up_hint))
    up = unit(cross(right,front))
    frame = SimpleNamespace(right=right,up=up,front=front)
    root = ET.Element("g",{"transform":"translate(" + triplet(anchors["origin"]) + ")",
                 "data-boundary-id":spec["grain_boundary_id"],"data-evidence":spec["evidence_status"],
                 "data-geometry-scope":"indexed_only","data-review":"pending","data-source-locator":spec["source"]["locator"]})
    label(root,"title",5,8.3,p["title"],5.1,**{"font-weight":"bold"})
    source = "File-supported" if spec["source"]["kind"] == "file_supported" else "Declared"
    label(root,"subtitle",5,14,source + " indexed geometry   ·   plane drawn through a display origin",3.15,PAINT["muted"])
    region = part(root,"g","plane-diagram")
    origin = (42,45)
    attrs = {"data-normal-lab":triplet(normal), "data-plane-hkl-a":triplet(g["plane_hkl"]["A"]),
             "data-plane-hkl-b":triplet(g["plane_hkl"]["B"]), "data-origin-kind":"arbitrary_display_origin"}
    if section:
        tangent = unit(cross(front,normal))
        xy = (dot(right,tangent),-dot(up,tangent))
        line(region,"boundary-trace",plus(origin,times(-30,xy)),plus(origin,times(30,xy)),PAINT["plane"],.58,**attrs)
    else:
        points = []
        for x,y in ((-26,-14),(26,-14),(26,14),(-26,14)):
            delta = plus(times(x,u),times(y,v))
            points.append(plus(origin,(dot(delta,right),-dot(delta,up))))
        part(region,"polygon","boundary-plane", points=" ".join(f"{x:.8g},{y:.8g}" for x,y in points),
             fill="#D4E7DD",stroke=PAINT["plane"],**{"stroke-width":.52},**attrs)
    direction_glyph(region,"boundary-normal",frame,normal,origin,PAINT["plane"],14,.51,**{"data-normal-lab":triplet(normal)})
    n_tip = plus(origin, times(14, (dot(normal,right),-dot(normal,up))))
    label(region,"normal-label",n_tip[0]+2,n_tip[1]-1.3,"n",3.1,PAINT["plane"],**{"font-style":"italic"})
    label(root,"plane-label",6,68,"A  " + miller(g["plane_hkl"]["A"],"()") + "    /    B  " +
          miller(g["plane_hkl"]["B"],"()"),3.2)
    scale = 13 / max(math.hypot(*a) for axes in lab.values() for a in axes)
    label(root,"basis-title",87,24,"Parent lattice bases",3.65,**{"font-weight":"bold"})
    for side, cx in zip("AB",(107,151)):
        parent = spec["parent_crystals"][side]
        group = part(root,"g","basis-"+side,**{"data-parent-id":parent["crystal_id"],
                     "data-parent-revision":parent["revision"],"data-orientation-lab":json.dumps(
                     spec["grain_"+side.lower()+"_orientation"])})
        cy = 49
        for axis, vec in zip("abc",lab[side]):
            scaled = times(scale,vec)
            end = plus((cx,cy),(dot(scaled,right),-dot(scaled,up)))
            direction_glyph(group,"basis-"+side+"-"+axis,frame,unit(vec),(cx,cy),PAINT[side],scale*math.hypot(*vec),.48,
                            **{"data-vector-angstrom":triplet(vec)})
            dx,dy = minus(end,(cx,cy))
            label_x = end[0]-1.1 if dx < -.1 else end[0]+1.1
            label_y = end[1]+2.8 if dy > .1 else end[1]-1.1
            if math.hypot(dx,dy) < 1e-6:
                label_x,label_y = cx+1.8,cy+3.6
            label(group,"label-"+side+"-"+axis,label_x,label_y,axis,2.85,PAINT[side],
                  **{"text-anchor":"end" if dx < -.1 else "start"})
        name = parent["crystal_id"]
        display_name = name if len(name) <= 20 else name[:19] + "…"
        label(group,"parent-"+side,cx,67,side+"  ·  "+display_name,3.1,PAINT[side],**{"text-anchor":"middle"})
    termination = spec["qa"]["checks"]["termination"]
    termination_note = (str(termination["chemical_termination"]) if termination["status"] == "pass"
                        else "unresolved")
    label(root,"indexed-scope",5,79,"Interface atom positions and plane offset unspecified.",3.05)
    label(root,"termination-status",5,85,"Chemical termination  ·  " + termination_note,2.92,PAINT["muted"])
    label(root,"review-label",5,92.1,"Indexed geometry only    ·    scientific review pending",2.85,PAINT["muted"])
    child(root,"metadata").text=json.dumps(dict(grain_boundary_id=spec["grain_boundary_id"],revision=spec["revision"],
            source=spec["source"],view_basis_lab=dict(right=right,up=up,front=front),basis_scale_mm_per_angstrom=scale,
            plane_offset_angstrom=None,scientific_review="pending"),ensure_ascii=False,allow_nan=False)
    return root


def render(name, p, anchors, *, require_confirmed=False):
    g, p = validate_component(name, p, require_confirmed=require_confirmed)
    candidate, spec = p["candidate"], p["spec"]
    if candidate is None:
        return render_regions(p,anchors) if spec["source"]["kind"] == "schematic" else render_indexed(p,g,anchors)
    root = ET.Element("g", {"transform": "translate(" + triplet(anchors["origin"]) + ")",
                            "data-boundary-id": spec["grain_boundary_id"], "data-candidate-id": candidate["candidate_id"],
                            "data-output-sha256": candidate["output_sha256"], "data-review": "pending",
                            "data-evidence": candidate["evidence_status"]})
    source = part(root, "g", "mother", **{"data-source-scene-id": p["source_scene_id"],
                                         "data-source-revision": p["source_revision"]})
    view = View(g, candidate, p["view"], p.get("overlay"))
    sites = {s["derived_atom_id"]: s for s in candidate["structure"]["sites"]}
    rows = {r["derived_atom_id"]: r for r in candidate["atom_lineage"]}
    contacts = candidate["qa"]["short_contacts"]
    if contacts and "overlay" not in p:
        for contact in contacts:
            if view.shift_center_to_pair(contact, sites):
                break
    samples = view.samples(sites.values())
    if {s["side"] for _, s, _, _ in samples} != {"A", "B"}:
        raise ValueError("Viewing window must include both grains")
    def draw_subset(subset):
        for sample in subset:
            site = sample[1]
            side = site["side"].lower()
            draw_site(source, view, sample, rows[site["derived_atom_id"]], candidate["transformation_" + side])
    sign = 1 if dot(view.front,view.normal) >= 0 else -1
    if view.mode == "spatial":
        draw_subset(s for s in samples if sign * dot(minus(s[3], view.center), view.normal) < 0)
    draw_plane(source, view, g)
    draw_subset(s for s in samples if view.mode == "section" or sign * dot(minus(s[3], view.center), view.normal) >= 0)
    contact = draw_contacts(source, view, samples, contacts)
    notes = part(root, "g", "annotations")
    if "overlay" in p:
        draw_defect(source, notes, view, p["overlay"])
    records = []
    if "zooms" in p:
        from grain_boundary_zoom import append_grain_boundary_zooms
        from svg_document import matrix
        from grain_boundary_zoom import ZoomMapping
        mapping = ZoomMapping.from_spec(p["zooms"][0]).panel_transform
        source.set("transform", matrix(mapping))
        if [getattr(mapping,key) for key in "abcdef"] != [1,0,0,1,0,0]:
            notes.set("transform", matrix(mapping))
        records = append_grain_boundary_zooms(root, source, p["zooms"], source_scene_id=p["source_scene_id"],
                                               source_revision=p["source_revision"])
    annotations(notes, view, name, p, g, contact)
    metadata = dict(candidate_id=candidate["candidate_id"], candidate_output_sha256=candidate["output_sha256"],
                    candidate_structural_qa=candidate["qa_status"], boundary_qa=spec["qa"]["status"],
                    grain_boundary_id=spec["grain_boundary_id"], revision=spec["revision"],
                    source=candidate["source"]["inputs"], camera_unit=view.front, screen_right=view.right,
                    screen_up=view.up, projection_center_angstrom=view.center, screen_center_mm=view.screen_center,
                    mm_per_angstrom=view.scale, half_extents_angstrom=view.extents,
                    crop_axes_lab=[view.across, view.depth, view.normal], zooms=records)
    child(root, "metadata", **{"data-kind": "grain-boundary-view"}).text = json.dumps(metadata, allow_nan=False)
    return root
