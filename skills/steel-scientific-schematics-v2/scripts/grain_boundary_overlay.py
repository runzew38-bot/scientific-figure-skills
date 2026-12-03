"""Place an explicitly supplied M3.2 straight dislocation in an interface candidate.

Parent coordinates use the M3.1 row lattice in angstroms. M3.3.1 stores the
parent-to-candidate map as a matrix acting on Cartesian column vectors, then
a translation. A vector has no translation. This rigid-host interface does
not infer defects, apply a displacement field, or move any candidate atoms.
"""
import math
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

from crystal_structure import cross, dot, scalar, unit, vector
from dislocation_model import add, mul, resolve, sub

CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "dislocation-v1.schema.json"


@lru_cache(maxsize=1)
def _validator():
    from jsonschema import Draft202012Validator
    return Draft202012Validator(json.loads(CONTRACT.read_text(encoding="utf-8")))


def bind_boundary_defect(candidate, definition, *, plane_point_angstrom):
    """Resolve an M3.2 definition against its actual host and designated boundary plane.

    The boundary model supplies a point on the chosen periodic interface.
    The core must already lie on that plane. The returned endpoints delimit
    an annotation of the given physical length, not a measured defect length.
    """
    side = definition["host_side"]
    if side not in ("A", "B"):
        raise ValueError("A defect overlay needs a specific host side A or B")
    suffix = side.lower()
    transform = candidate["transformation_" + suffix]
    return resolve_planar_defect(candidate["crystal_" + suffix], definition,
        normal_lab=candidate["interface_normal"], plane_point_angstrom=plane_point_angstrom,
        parent_to_lab=transform["matrix"], translation_angstrom=transform["translation_angstrom"],
        binding=dict(candidate_id=candidate["candidate_id"], transformation_id=transform["transformation_id"]))


def resolve_planar_defect(host, definition, *, normal_lab, plane_point_angstrom,
                          parent_to_lab, translation_angstrom, binding):
    """Resolve the same M3.2 geometry for a rigid, explicitly positioned interface host."""
    side = definition["host_side"]
    if side not in ("A", "B"):
        raise ValueError("A defect overlay needs a specific host side A or B")
    model = definition["model"]
    _validator().validate(model)
    kind = model["dislocation_type"]
    if kind not in ("edge", "screw"):
        raise ValueError("An interface overlay requires a supported edge or screw DislocationSpec")
    params = dict(prototype=definition["prototype"], model=model, structure=host,
                  window=definition["window"])
    if "observed_structure" in definition:
        params["observed_structure"] = definition["observed_structure"]
    frame = resolve(kind + "_dislocation", params)
    length = scalar(definition["line_length_angstrom"])
    if length <= 0:
        raise ValueError("The displayed dislocation interval must have positive length")
    point = vector(plane_point_angstrom)
    normal = unit(normal_lab)
    matrix = tuple(vector(row) for row in parent_to_lab)
    if (len(matrix) != 3 or
            abs(dot(cross(matrix[0], matrix[1]), matrix[2]) - 1) > 1e-8 or
            any(abs(dot(left, right) - (i == j)) > 1e-8
                for i, left in enumerate(matrix) for j, right in enumerate(matrix))):
        raise ValueError("Overlay requires a proper rigid host mapping; a strained host needs a separate model")

    def rotate(v):
        return tuple(dot(row, v) for row in matrix)

    direction = unit(rotate(frame.t))
    burgers = rotate(frame.burgers)
    core = add(rotate(frame.core), vector(translation_angstrom))
    if abs(dot(direction, normal)) > math.sin(math.radians(model["angular_tolerance_deg"])):
        raise ValueError("The dislocation line is outside the boundary plane")
    distance = dot(sub(core, point), normal)
    if abs(distance) > model["length_tolerance_angstrom"]:
        raise ValueError("The supplied core misses the selected boundary plane")
    half = mul(0.5 * length, direction)
    return dict(dislocation_id=model["dislocation_id"], dislocation_revision=model["revision"],
                crystal_id=host["crystal_id"], crystal_revision=host["revision"], host_side=side,
                **binding,
                source=deepcopy(model["source"]), model_type=model["model_type"], evidence_status=model["evidence_status"],
                dislocation_type=kind, burgers_vector=deepcopy(model["burgers_vector"]),
                core_cartesian_angstrom=list(core), burgers_cartesian_angstrom=list(burgers),
                line_endpoints_cartesian_angstrom=[list(sub(core, half)), list(add(core, half))],
                plane_point_angstrom=list(point), signed_core_distance_angstrom=distance,
                line_normal_dot=dot(direction, normal), scientific_review="pending",
                definition=deepcopy(definition))
