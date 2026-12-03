"""Indexed ORs between two crystal frames. Matrix basis rows, active Cartesian column rotations."""
import math

from crystal_projection import indices
from crystal_structure import cartesian, cross, dot, scalar, unit, validate_structure, vector

DAMASK = "https://damask-multiphysics.org/_modules/damask/_crystal.html"
BAKER_NUTTING = "https://www.sciencedirect.com/science/article/pii/S0921509301017294"
IDENTITY = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
# Each value is a selected signed variant (plane, in-plane direction) for each role.
# Local identifiers do not claim to reproduce the numbering in any publication.
EXEMPLARS = {
    "K-S": (("fcc", [1, 1, 1], [-1, 0, 1]), ("bcc", [0, 1, 1], [-1, -1, 1]), DAMASK),
    "N-W": (("fcc", [1, 1, 1], [2, -1, -1]), ("bcc", [0, 1, 1], [0, -1, 1]), DAMASK),
    "Baker-Nutting": (("bcc", [0, 0, 1], [1, 1, 0]), ("B1", [0, 0, 1], [1, 0, 0]), BAKER_NUTTING),
}


def exemplar_relationship(name, *, matrix_role):
    """Return a selected conventional-cell variant; choose which phase is the matrix explicitly."""
    name = name.replace("–", "-")
    first, second, source = EXEMPLARS[name]
    if matrix_role == second[0]:
        first, second = second, first
    if matrix_role != first[0]:
        raise ValueError("Matrix role is incompatible with the selected example")
    def side(item):
        role, plane, direction = item
        return dict(role=role, plane=list(plane), direction=list(direction))
    return dict(name=name, variant_id="indexed-example-1", source=source,
                matrix=side(first), precipitate=side(second))


def rotation(matrix):
    if not isinstance(matrix, (tuple, list)) or len(matrix) != 3:
        raise ValueError("Expected three rotation rows")
    rows = [list(vector(row)) for row in matrix]
    if (abs(dot(rows[0], cross(rows[1], rows[2])) - 1) > 1e-8 or
        any(abs(dot(a, b) - (i == j)) > 1e-8
            for i, a in enumerate(rows) for j, b in enumerate(rows))):
        raise ValueError("Orientation must be a finite proper Cartesian rotation")
    return rows


def _frame(crystal, side):
    validate_structure(crystal)
    if not all(crystal["pbc"]) or crystal["lattice_vectors"] == "unknown":
        raise ValueError("An indexed OR requires a periodic three-dimensional basis")
    a, b, c = crystal["lattice_vectors"]
    hkl, uvw = indices(side["plane"]), indices(side["direction"])
    if dot(hkl, uvw) != 0:
        raise ValueError("The specified direction must lie in the plane (zone law)")
    normal = unit(cartesian(hkl, [cross(b, c), cross(c, a), cross(a, b)]))
    direction = unit(cartesian(uvw, [a, b, c]))
    return [direction, unit(cross(normal, direction)), normal]


def _family(v):
    gcd = math.gcd(*v)
    return tuple(sorted(abs(t // gcd) for t in v))


def _motif(crystal, role):
    """Check conventional cubic centering with occupancies; B1 additionally needs both salt sublattices."""
    params = crystal["lattice_parameters"]
    if (not all(math.isclose(params["a"], params[k], rel_tol=1e-6) for k in ("b", "c"))
            or any(abs(params[k] - 90) > 1e-5 for k in ("alpha", "beta", "gamma"))):
        raise ValueError("Named OR requires a conventional cubic Miller basis; transform primitive cells explicitly")
    sites = crystal["atomic_sites"]
    def signature(s):
        return tuple(sorted((sp["element"], sp["occupancy"]) for sp in s["species"]))
    def find_site(f, shift):
        matches = [s for s in sites if all(abs(math.remainder(x + y - z, 1.0)) < 1e-6
                   for x, y, z in zip(f, shift, s["fractional_coordinates"]))]
        if len(matches) != 1:
            raise ValueError("Conventional-cell sites contradict the named phase role")
        return matches[0]
    translations = [[.5, .5, .5]] if role == "bcc" else [[0, .5, .5], [.5, 0, .5], [.5, .5, 0]]
    for s in sites:
        for shift in translations:
            if signature(find_site(s["fractional_coordinates"], shift)) != signature(s):
                raise ValueError("Named OR role disagrees with translation-equivalent occupancies")
    if role == "B1":
        origin = sites[0]["fractional_coordinates"]
        offset = find_site(origin, [.5, 0, 0])
        if len(sites) != 8 or signature(sites[0]) == signature(offset):
            raise ValueError("Baker-Nutting B1 side needs two distinct interpenetrating fcc sublattices")
    elif len(sites) != (2 if role == "bcc" else 4):
        raise ValueError("Named OR expects a conventional bcc or fcc substitutional motif")


def _check_named(name, matrix, precipitate, sides):
    roles = [s["role"] for s in sides]
    expected = {"bcc", "B1"} if name == "Baker-Nutting" else {"fcc", "bcc"}
    if set(roles) != expected:
        raise ValueError("Named relation has incompatible phase roles")
    pairs = {side["role"]: (_family(side["plane"]), _family(side["direction"])) for side in sides}
    h100, h110, h111, h112 = (0, 0, 1), (0, 1, 1), (1, 1, 1), (1, 1, 2)
    possible = {
        "K-S": [{"fcc": (h111, h110), "bcc": (h110, h111)}],
        "N-W": [{"fcc": (h111, h112), "bcc": (h110, h110)},
                {"fcc": (h111, h110), "bcc": (h110, h100)}],
        "Baker-Nutting": [{"bcc": (h100, h110), "B1": (h100, h100)}],
    }
    if pairs not in possible[name]:
        raise ValueError("Indexed plane/direction families disagree with the named relation")
    for crystal, role in zip((matrix, precipitate), roles):
        _motif(crystal, role)


def _angle(a, b):
    return math.degrees(math.atan2(math.hypot(*cross(a, b)), dot(a, b)))


def evaluate_orientation_relationship(relationship, matrix, precipitate, observed_rotation, *, tolerance_deg=1.0):
    """Compare one explicit signed variant with an independently supplied rotation from precipitate to matrix.

    The tolerance is a reporting policy for this comparison; no variant search, symmetry
    minimization, phase identification or implicit acceptance takes place.
    """
    result = dict(status="requires_confirmation", ideal_rotation_matrix=None, plane_error_deg=None,
                  direction_error_deg=None, rotation_error_deg=None, tolerance_deg=tolerance_deg,
                  scientific_acceptance="pending")
    try:
        if not 0 <= scalar(tolerance_deg) < 180:
            raise ValueError("A comparison tolerance in [0,180) degrees is required")
        observed = None if observed_rotation is None else rotation(observed_rotation)
        if relationship is None or relationship.get("name") == "unknown":
            if relationship and any(relationship.get(k) is not None for k in ("matrix", "precipitate")):
                raise ValueError("Unknown relationship cannot assert a crystallographic correspondence")
            return dict(result, reason="No indexed relationship selected")
        name = relationship["name"].replace("–", "-")
        if name not in {"custom", *EXEMPLARS}:
            raise ValueError("Unrecognized OR; supply a custom indexed relation")
        if any(not isinstance(relationship.get(k), str) or not relationship[k].strip()
               for k in ("source", "variant_id")):
            raise ValueError("Indexed variants require a source and a variant identifier")
        sides = [relationship["matrix"], relationship["precipitate"]]
        if any(not isinstance(s.get("role"), str) or not s["role"].strip() for s in sides):
            raise ValueError("Supply the role on each side")
        if matrix is None or precipitate is None:
            return dict(result, reason="Both parent crystal records are required for the relative frame")
        a, b = [_frame(c, s) for c, s in zip((matrix, precipitate), sides)]
        if name != "custom":
            _check_named(name, matrix, precipitate, sides)
        # Row frames comprise (direction, normal x direction, normal). R=A.T @ B.
        ideal = rotation([[dot(col_a, col_b) for col_b in zip(*b)] for col_a in zip(*a)])
        result.update(ideal_rotation_matrix=ideal, name=name, variant_id=relationship["variant_id"],
                      source=relationship["source"], matrix_frame_rows=a, precipitate_frame_rows=b,
                      convention="signed hkl reciprocal normals and uvw direct vectors; x_matrix = R x_precipitate")
        if observed is None:
            return dict(result, reason="Indexed ideal rotation only; comparison rotation unavailable")
        mapped = [[dot(row, v) for row in observed] for v in b]
        residual = [[dot(row, col) for col in ideal] for row in observed]  # observed @ ideal.T
        skew = [residual[2][1] - residual[1][2], residual[0][2] - residual[2][0],
                residual[1][0] - residual[0][1]]
        angle = math.degrees(math.atan2(math.hypot(*skew), sum(residual[i][i] for i in range(3)) - 1))
        result.update(plane_error_deg=_angle(a[2], mapped[2]), direction_error_deg=_angle(a[0], mapped[0]),
                      rotation_error_deg=angle, observed_rotation_matrix=observed)
        max_error = max(result[k] for k in ("plane_error_deg", "direction_error_deg", "rotation_error_deg"))
        return dict(result, status="pass" if max_error <= tolerance_deg + 1e-10 else "warning")
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        return dict(result, status="blocked", reason=str(exc))
