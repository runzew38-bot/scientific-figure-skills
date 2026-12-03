"""Finite 2-D affine geometry for the frozen M1.2 scene and viewport contracts."""
from dataclasses import dataclass, field
from fractions import Fraction
import math


class GeometryError(ValueError):
    """Invalid coordinates, singular transform or non-representable result."""


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        raise GeometryError("expected a finite number")
    try:
        value = float(value)
    except OverflowError as exc:
        raise GeometryError("number exceeds binary64 range") from exc
    if not math.isfinite(value):
        raise GeometryError("non-finite geometry")
    return value


def _point(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise GeometryError("expected a two-dimensional point")
    return _number(value[0]), _number(value[1])


@dataclass(frozen=True, slots=True)
class Affine:
    """Column-vector matrix [[a,c,e],[b,d,f],[0,0,1]]. first.then(second) applies first first."""
    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 1.0
    e: float = 0.0
    f: float = 0.0

    _inverse_values: tuple = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        for name in ("a", "b", "c", "d", "e", "f"):
            object.__setattr__(self, name, _number(getattr(self, name)))
        # Exact intermediate arithmetic avoids false singularities at very large or
        # small scales. Cache the representable inverse once, never per point.
        a, b, c, d, e, f = map(Fraction, (self.a, self.b, self.c, self.d, self.e, self.f))
        det = a * d - b * c
        if not det:
            raise GeometryError("singular affine transform")
        values = tuple(_number(v / det) for v in (d, -b, -c, a, c * f - d * e, b * e - a * f))
        ia, ib, ic, id_ = map(Fraction, values[:4])
        if ia * id_ == ib * ic:
            raise GeometryError("inverse is singular at binary64 precision")
        object.__setattr__(self, "_inverse_values", values)

    def apply(self, point):
        x, y = _point(point)
        return _point((self.a * x + self.c * y + self.e, self.b * x + self.d * y + self.f))

    def then(self, second):
        """Compose with another affine in application order."""
        return Affine(
            second.a * self.a + second.c * self.b, second.b * self.a + second.d * self.b,
            second.a * self.c + second.c * self.d, second.b * self.c + second.d * self.d,
            second.a * self.e + second.c * self.f + second.e,
            second.b * self.e + second.d * self.f + second.f,
        )

    def inverse(self):
        # Both directions were checked together. Re-inverting a rounded subnormal
        # coefficient could otherwise overflow for a valid forward transform.
        result = object.__new__(Affine)
        fields = ("a", "b", "c", "d", "e", "f")
        for name, value in zip(fields, self._inverse_values):
            object.__setattr__(result, name, value)
        object.__setattr__(result, "_inverse_values", tuple(getattr(self, name) for name in fields))
        return result


def compose_transform(transform):
    """Build a scene matrix: subtract pivot, scale, rotate, restore pivot, translate."""
    sx, sy = _point(transform["scale"])
    if sx <= 0 or sy <= 0:
        raise GeometryError("scene scale must be positive on both axes")
    px, py = _point(transform["pivot"])
    tx, ty = _point(transform["translate"])
    degrees = math.remainder(_number(transform["rotate_deg"]), 360)
    if degrees % 90 == 0:
        cosine, sine = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(degrees / 90) % 4]
    else:
        radians = math.radians(degrees)
        cosine, sine = math.cos(radians), math.sin(radians)
    a, b, c, d = cosine * sx, sine * sx, -sine * sy, cosine * sy
    return Affine(a, b, c, d, (1 - a) * px - c * py + tx, (1 - d) * py - b * px + ty)


def transform_point(point, transform):
    """Map a point using an Affine or an M1.2 node transform."""
    matrix = transform if isinstance(transform, Affine) else compose_transform(transform)
    return matrix.apply(point)


def transform_anchor(anchors, name, transform, *, default_anchors=None):
    """Resolve a local anchor by name, giving instance anchors precedence over defaults."""
    if name in anchors:
        point = anchors[name]
    elif default_anchors is not None and name in default_anchors:
        point = default_anchors[name]
    else:
        raise GeometryError(f"missing anchor {name}")
    return transform_point(point, transform)


def anchor_position(node, anchor, registry):
    """Return a named node anchor in panel-local coordinates."""
    defaults = None
    if node["node_type"] == "component":
        geom = node["geometry"]
        key = geom["component"], geom["component_version"]
        if key not in registry:
            raise GeometryError(f"{node['id']}: unregistered component {key}")
        defaults = registry[key]["default_anchors"]
    try:
        return transform_anchor(node["anchors"], anchor, node["transform"], default_anchors=defaults)
    except GeometryError as exc:
        raise GeometryError(f"connector anchor {node['id']}.{anchor}: {exc}") from exc


def _viewport_transform(scene, viewport):
    local = scene["panel_canvas"]
    w, h = _point((local["width_mm"], local["height_mm"]))
    width, height = _point((viewport["width_mm"], viewport["height_mm"]))
    if min(w, h, width, height) <= 0:
        raise GeometryError("canvas and viewport sizes must be positive")
    sx, sy = _point((width / w, height / h))
    if sx <= 0 or not math.isclose(sx, sy, rel_tol=1e-9):
        raise GeometryError("viewport requires a representable uniform scale")
    return Affine(a=sx, d=sx, e=viewport["x_mm"], f=viewport["y_mm"])


def panel_to_figure(scene, viewport, point):
    """Map panel-local coordinates to physical figure millimetres."""
    return _viewport_transform(scene, viewport).apply(point)


def figure_to_panel(scene, viewport, point):
    """Map physical figure millimetres back to the same panel's local coordinates."""
    return _viewport_transform(scene, viewport).inverse().apply(point)
