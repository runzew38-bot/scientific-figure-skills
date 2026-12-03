"""Finite in-plane strain for registered, corresponding interface repeat vectors.

In the common orthonormal interface frame each (2, 2) basis stores the two
vectors in columns, in angstrom. A is substrate and B is film in allocation
policies. Tensor components are dimensionless. C and E use the reference
configuration. Principal values are in ascending order.
"""
import math
from numbers import Real

import numpy as np


# Forming F.T @ F squares the condition number of F.
_CONDITION_LIMIT = np.finfo(float).eps ** -0.5
_FRAME_TOL = 1e-10
_STANDARD_FRAME = dict(origin_angstrom=[0, 0, 0], ex=[1, 0, 0],
                       ey=[0, 1, 0], normal=[0, 0, 1])


def _array(value, shape, name):
    entries = np.asarray(value, dtype=object)
    if entries.shape != shape or any(isinstance(x, (bool, np.bool_)) or
                                     not isinstance(x, Real) for x in entries.flat):
        raise ValueError(f"{name} requires real numbers in shape {shape}")
    try:
        array = np.asarray(entries, dtype=float)
    except OverflowError as exc:
        raise ValueError(f"{name} exceeds floating-point range") from exc
    if not np.isfinite(array).all():
        raise ValueError(f"{name} must be finite")
    return array


def _frame(frame):
    if frame is None:
        frame = _STANDARD_FRAME
    if not isinstance(frame, dict):
        raise ValueError("frame requires origin_angstrom, ex, ey, and normal")
    try:
        origin = _array(frame.get("origin_angstrom", frame.get("origin")), (3,), "origin_angstrom")
        axes = np.stack([_array(frame[key], (3,), key) for key in ("ex", "ey", "normal")])
    except KeyError as exc:
        raise ValueError(f"missing interface-frame axis {exc.args[0]}") from exc
    if "origin" in frame and not np.array_equal(origin, _array(frame["origin"], (3,), "origin")):
        raise ValueError("conflicting frame origins")
    if (np.max(np.abs(axes)) > 1 + _FRAME_TOL or
            not np.allclose(axes @ axes.T, np.eye(3), rtol=0, atol=_FRAME_TOL) or
            not np.allclose(np.cross(axes[0], axes[1]), axes[2], rtol=0, atol=_FRAME_TOL)):
        raise ValueError("frame requires right-handed orthonormal ex, ey, normal")
    return dict(origin_angstrom=origin.tolist(), ex=axes[0].tolist(),
                ey=axes[1].tolist(), normal=axes[2].tolist())


def _basis(value, name):
    basis = _array(value, (2, 2), name)
    try:
        with np.errstate(over="ignore", invalid="ignore", divide="ignore", under="ignore"):
            area = np.linalg.det(basis)
            condition = np.linalg.cond(basis)
    except np.linalg.LinAlgError as exc:
        raise ValueError(f"{name} conditioning could not be established") from exc
    if not (np.isfinite(area) and area > 0 and np.isfinite(condition)
            and condition < _CONDITION_LIMIT):
        raise ValueError(f"{name} must be right-handed, nonsingular and well-conditioned "
                         "with representable positive area")
    return basis


def project_interface_net(vectors, *, frame=None):
    """Project two 3D Cartesian displacement ROWS into frame-component COLUMNS.

    The origin locates the frame in space. Translating it does not change a
    displacement vector. Require both input vectors to lie in its plane.
    """
    axes = _frame(frame)
    rows = _array(vectors, (2, 3), "Cartesian vector rows")
    lengths = np.hypot(np.hypot(rows[:, 0], rows[:, 1]), rows[:, 2])
    if (not np.isfinite(lengths).all() or np.any(lengths == 0) or
            np.any(np.abs((rows / lengths[:, None]) @ axes["normal"]) > _FRAME_TOL)):
        raise ValueError("both nonzero interface vectors must lie in the stated frame plane")
    return _basis(np.array([axes["ex"], axes["ey"]]) @ rows.T, "projected net").tolist()


def _angle_degrees(basis):
    """Included angle in degrees between the two columns of a validated basis."""
    first, second = basis[:, 0], basis[:, 1]
    unit = np.column_stack((first / np.hypot(*first), second / np.hypot(*second)))
    return math.degrees(math.atan2(float(np.linalg.det(unit)), float(unit[:, 0] @ unit[:, 1])))


def _gradient(reference, target):
    # Solve F @ reference = target without explicitly forming the inverse.
    try:
        with np.errstate(over="ignore", invalid="ignore", divide="ignore", under="ignore"):
            gradient = np.linalg.solve(reference.T, target.T).T
    except np.linalg.LinAlgError as exc:
        raise ValueError("deformation gradient could not be solved") from exc
    return _basis(gradient, "deformation gradient")


def _tensor(reference, target, gradient_key):
    gradient = _gradient(reference, target)
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise", under="ignore"):
            cauchy_green = gradient.T @ gradient
            # Scaling preserves definiteness while avoiding overflow in the eigensolver.
            scale = float(np.max(np.abs(cauchy_green)))
            if not math.isfinite(scale) or scale == 0 or np.linalg.eigvalsh(cauchy_green / scale)[0] <= 0:
                raise ValueError("right Cauchy-Green tensor must be finite and positive definite")
            strain = 0.5 * (cauchy_green - np.eye(2))
            stretches = np.linalg.svd(gradient, compute_uv=False)[::-1]
            principal = 0.5 * (stretches - 1) * (stretches + 1)
            reference_angle, target_angle = _angle_degrees(reference), _angle_degrees(target)
            area_ratio = float(np.linalg.det(gradient))
            measures = {"area_ratio": area_ratio, "area_mismatch": area_ratio - 1,
                        "reference_area_angstrom2": float(np.linalg.det(reference)),
                        "target_area_angstrom2": float(np.linalg.det(target)),
                        "angle_change": target_angle - reference_angle}
            angles = {"reference_included_angle_deg": reference_angle, "target_included_angle_deg": target_angle,
                      "angle_change_deg": measures["angle_change"], "green_lagrange_E_xy": float(strain[0, 1]),
                      "twice_green_lagrange_E_xy": float(cauchy_green[0, 1])}
            summary = {"max_abs_principal_strain": float(np.max(np.abs(principal))),
                       "max_abs_stretch_minus_one": float(np.max(np.abs(stretches - 1)))}
    except (np.linalg.LinAlgError, FloatingPointError, OverflowError) as exc:
        raise ValueError("strain tensors or summaries are outside stable numeric range") from exc
    tensors = {gradient_key: gradient, "right_Cauchy_Green_tensor": cauchy_green,
               "Green_Lagrange_strain": strain, "principal_stretches": stretches, "principal_strains": principal}
    if not all(np.isfinite(v).all() for v in (*tensors.values(), *measures.values(), *angles.values(),
                                               *summary.values())):
        raise ValueError("strain tensors, area ratios and shear summaries must all be finite")
    return {**{key: value.tolist() for key, value in tensors.items()}, **measures,
            "angle_change_unit": "degree", "angle_shear_summary": angles, "scalar_summary": summary}


def calculate_natural_mismatch(A0, B0, *, frame=None, mapping_direction="A_to_B"):
    """Geometrical mismatch of the two unstrained, registered nets, A0 -> B0."""
    if mapping_direction != "A_to_B":
        raise ValueError("natural mismatch uses mapping_direction='A_to_B' (A0 as reference)")
    axes = _frame(frame)
    a, b = _basis(A0, "A0"), _basis(B0, "B0")
    return {"A0": a.tolist(), "B0": b.tolist(), "reference_lattice_A": a.tolist(),
            "reference_lattice_B": b.tolist(), "reference_frame": axes, "length_unit": "angstrom",
            "mapping_direction": mapping_direction, **_tensor(a, b, "deformation_gradient_F0")}


def calculate_applied_strain(A0, B0, A1, B1, *, frame=None):
    """Compare supplied pre/post nets. Their acquisition or construction is caller provenance."""
    axes = _frame(frame)
    a0, b0, a1, b1 = [_basis(v, name) for v, name in zip((A0, B0, A1, B1),
                                                            ("A0", "B0", "A1", "B1"))]
    return {"status": "calculated_from_supplied_bases", "reference_frame": axes,
            "length_unit": "angstrom", "A0": a0.tolist(), "B0": b0.tolist(),
            "A1": a1.tolist(), "B1": b1.tolist(),
            "A": {"mapping_direction": "A0_to_A1", **_tensor(a0, a1, "deformation_gradient_F")},
            "B": {"mapping_direction": "B0_to_B1", **_tensor(b0, b1, "deformation_gradient_F")}}


def calculate_residual_mismatch(A1, B1, *, frame=None):
    """Mismatch A1 -> B1 between supplied post-allocation nets."""
    axes = _frame(frame)
    a, b = _basis(A1, "A1"), _basis(B1, "B1")
    return {"status": "calculated_from_supplied_bases", "reference_frame": axes,
            "length_unit": "angstrom", "A1": a.tolist(), "B1": b.tolist(),
            "mapping_direction": "A1_to_B1", **_tensor(a, b, "deformation_gradient_F_res")}


def _positive(value, name):
    number = float(_array(value, (), name))
    if number <= 0:
        raise ValueError(f"{name} must be positive")
    return number


def _elastic_target(a, b, elastic):
    """Minimize quadratic equibiaxial elastic energy for both registered repeats."""
    if not isinstance(elastic, dict):
        raise ValueError("elastic_weighted needs sourced A/B biaxial moduli, thicknesses and strain limit")
    limit = _positive(elastic.get("max_abs_engineering_strain"), "max_abs_engineering_strain")
    inputs = {}
    try:
        for side in ("A", "B"):
            data = elastic[side]
            record = {key: _positive(data[key], key) for key in ("biaxial_modulus_GPa", "thickness_angstrom")}
            for key in ("modulus_source", "thickness_source"):
                if not isinstance(data[key], str) or not data[key].strip():
                    raise ValueError(f"{side}.{key} requires a nonempty source locator")
                record[key] = data[key]
            inputs[side] = record
    except (KeyError, TypeError) as exc:
        raise ValueError("each side needs biaxial_modulus_GPa, thickness_angstrom and both sources") from exc
    gradient = _gradient(a, b)
    scale = float(gradient[0, 0])
    if scale <= 0 or not np.allclose(gradient / scale, np.eye(2), rtol=0, atol=1e-10):
        raise ValueError("elastic_weighted supports only aligned isotropic equibiaxial dilation")
    weights = [record["biaxial_modulus_GPa"] * record["thickness_angstrom"] for record in inputs.values()]
    total = sum(weights)
    if not math.isfinite(total) or min(weights) <= 0:
        raise ValueError("elastic stiffness-thickness products must have representable positive values")
    common_scale = 1 + weights[1] / total * (scale - 1)
    engineering = np.array([common_scale - 1, common_scale / scale - 1])
    if np.max(np.abs(engineering)) > limit:
        raise ValueError("target exceeds the supplied elastic model strain-validity limit")
    areas = np.array([np.linalg.det(a), np.linalg.det(b)])
    with np.errstate(over="ignore", invalid="ignore"):
        energy = float(areas @ (weights * engineering**2))
        # Derivative wrt common_scale; second derivative is 2*area_A*(wA+wB)>0.
        derivative = float(2 * areas[0] * (weights[0]*engineering[0] + weights[1]*scale*engineering[1]))
    if not (math.isfinite(energy) and math.isfinite(derivative)):
        raise ValueError("elastic model energy or derivative exceeds floating-point range")
    return common_scale * a, {
        "model": "flat isotropic plane-stress equibiaxial membranes; quadratic engineering-strain energy",
        "energy_expression": "sum(area0_i * thickness0_i * biaxial_modulus_i * engineering_strain_i**2)",
        "energy_basis": "one matched repeat on each side; each uses its own stress-free area and thickness",
        "inputs": inputs, "max_abs_engineering_strain": limit,
        "energy_GPa_angstrom3": energy, "energy_derivative_wrt_common_scale_GPa_angstrom3": derivative,
        "engineering_strains": dict(zip(("A", "B"), engineering.tolist()))}


def allocate_strain(A0, B0, scheme, *, frame=None, elastic=None):
    """Plan a common target net. Application to atoms and post-build measurements are separate.

    The geometric midpoint takes the shortest in-plane rotation halfway and
    halves the logarithmic principal stretches. For the 180 degree tie it
    chooses +90 degrees around the frame normal. It implies no energy model.
    """
    axes = _frame(frame)
    a, b = _basis(A0, "A0"), _basis(B0, "B0")
    aliases = {"fixed_substrate": "substrate_fixed", "fixed_film": "film_fixed"}
    scheme = aliases.get(scheme, scheme)
    if scheme != "elastic_weighted" and elastic is not None:
        raise ValueError("elastic inputs are only consumed by elastic_weighted")
    model = None
    if scheme == "substrate_fixed":
        reference_side, target, assumption = "A", a, "hold substrate A at A0"
    elif scheme == "film_fixed":
        reference_side, target, assumption = "B", b, "hold film B at B0"
    elif scheme == "geometric_shared":
        reference_side = "both"
        left, stretches, right_t = np.linalg.svd(_gradient(a, b))
        rotation = left @ right_t
        angle = math.atan2(rotation[1, 0], rotation[0, 0])
        if abs(abs(angle) - math.pi) <= 4 * np.finfo(float).eps:
            angle = math.pi
        cosine, sine = math.cos(angle / 2), math.sin(angle / 2)
        half_rotation = np.array([[cosine, -sine], [sine, cosine]])
        half_stretch = (right_t.T * np.sqrt(stretches)) @ right_t
        target = half_rotation @ half_stretch @ a
        assumption = "half polar rotation and half logarithmic principal stretches; geometric choice"
    elif scheme == "elastic_weighted":
        reference_side = "both"
        target, model = _elastic_target(a, b, elastic)
        assumption = model["model"]
    else:
        raise ValueError("unknown strain allocation scheme")
    applied = calculate_applied_strain(a, b, target, target, frame=axes)
    residual = calculate_residual_mismatch(target, target, frame=axes)
    applied["status"] = residual["status"] = "planned"
    result = {"status": "planned", "scheme": scheme, "reference_side": reference_side,
              "applied_strain_references": {"A": "A0", "B": "B0"},
              "assumption": assumption, "reference_frame": axes,
              "target_basis_angstrom": target.tolist(), "planned_applied_strain": applied,
              "planned_residual_mismatch": residual}
    if model is not None:
        result["elastic_model"] = model
    return result
