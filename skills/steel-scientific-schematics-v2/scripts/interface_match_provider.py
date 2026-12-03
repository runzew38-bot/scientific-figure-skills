"""Audit the bounded M3.3.1 pymatgen controls in the qualified materials environment.

Source/returned nets are two Cartesian rows in angstrom. The strain API takes
two projected columns. Geometry here describes generated, unrelaxed structures.
"""
from importlib.metadata import version
from pathlib import Path

import numpy as np

from interface_strain import (calculate_applied_strain, calculate_natural_mismatch,
                              calculate_residual_mismatch, project_interface_net)


INPUT_HASHES = {"substrate": "db5220e10f4e6e32a0f2b089bea74cf0ceddc27385c94d45dbb0caed301e04e6",
                "film": "0bfddc9a897834fd14826fadd0be97cc3a477af53658edc6f60ba2b086c7a005"}
SIDES = {"A": "substrate", "B": "film"}
PLANE = (0, 0, 1)
LENGTH_TOL = 1e-7  # angstrom
TENSOR_TOL = 1e-9  # dimensionless


def _error(x, y):
    return float(np.max(np.abs(np.asarray(x) - np.asarray(y))))


class EvidenceMismatch(ValueError):
    """A measured discrepancy with enough data to review both operands."""

    def __init__(self, message, **evidence):
        super().__init__(message)
        self.evidence = evidence


def _check_close(x, y, name, tol=LENGTH_TOL):
    if np.shape(x) != np.shape(y) or not np.allclose(x, y, rtol=0, atol=tol):
        raise EvidenceMismatch(f"{name} differs from independent reconstruction",
                               observed=np.asarray(x).tolist(), comparison=np.asarray(y).tolist(),
                               max_abs_difference=_error(x, y) if np.shape(x) == np.shape(y) else None,
                               absolute_tolerance=tol)


def _integer(x, name):
    data = np.asarray(x)
    if data.shape != (2, 2) or data.dtype.kind not in "fiu" or not np.isfinite(data).all():
        raise ValueError(f"{name} requires a finite integer 2x2 matrix")
    rounded = np.rint(data)
    if _error(data, rounded) > 1e-9 or np.max(np.abs(rounded)) > 2**26:
        raise ValueError(f"{name} is nonintegral or out of range")
    return rounded.astype(int)


def _net(x):
    a = np.asarray(x, dtype=float)
    if a.shape != (2, 3) or not np.isfinite(a).all() or np.linalg.matrix_rank(a) != 2:
        raise ValueError("two finite independent Cartesian surface rows required")
    return a


def _unit(x):
    return x / np.linalg.norm(x)


def _area(rows):
    return float(np.linalg.norm(np.cross(*rows)))


def _angle(rows):
    return float(np.degrees(np.arctan2(_area(rows), rows[0] @ rows[1])))


def validate_supercell_match(match, *, bounds=None):
    """Verify M3.3.1 surface records against the ordered, signed upstream ZSL reduction.

    Enumeration H is positive row-HNF. Reduced M=U H may have either sign.
    A negative det(M) is an observed reindex, never a physical 2-D reflection.
    Invalid, inconsistent or ambiguous dimensions raise ValueError.
    """
    from pymatgen.analysis.interfaces.zsl import reduce_vectors

    report = {"status": "pass", "dimension": 2,
              "convention": "row vectors in 3D; H enumerates the sublattice, M reproduces ordered reduced rows"}
    for side in SIDES.values():
        row = match[side]
        base, observed = _net(row["input_vectors_angstrom"]), _net(row["vectors_angstrom"])
        h, m = (_integer(row[k], k) for k in ("enumeration_matrix", "supercell_matrix"))
        if not (h[1, 0] == 0 and min(h.diagonal()) > 0 and 0 <= h[0, 1] < h[1, 1]):
            raise ValueError("enumeration matrix is not the upstream positive row HNF")
        signed_det = int(round(np.linalg.det(m)))
        hdet = int(h[0, 0] * h[1, 1])
        if abs(signed_det) != hdet:
            raise ValueError("supercell determinant disagrees with enumeration area index")
        reindex = _integer(np.linalg.solve(h.T.astype(float), m.T).T, "reduction reindex")
        _check_close(reindex @ h, m, "integer sublattice")
        _check_close(m @ base, observed, "ordered reduced Cartesian rows")
        regenerated = np.array(reduce_vectors(*(h @ base)))
        _check_close(regenerated, observed, "orientation and signed upstream reduction")
        expected_area = hdet * _area(base)
        _check_close(expected_area, _area(observed), "area from determinant")
        _check_close(expected_area, row["area_angstrom2"], "reported area")
        report[side] = dict(enumeration_matrix=h.tolist(), reduced_supercell_matrix=m.tolist(),
                            reduction_reindex=reindex.tolist(), signed_determinant=signed_det, area_index=hdet,
                            input_vectors_angstrom=base.tolist(), vectors_angstrom=observed.tolist(),
                            lengths_angstrom=np.linalg.norm(observed, axis=1).tolist(), angle_deg=_angle(observed),
                            area_angstrom2=_area(observed), normal_from_ordered_rows=_unit(np.cross(*observed)).tolist(),
                            reconstruction_max_abs_angstrom=_error(m @ base, observed))
    film, sub = report["film"], report["substrate"]
    s_f = np.array(sub["lengths_angstrom"]) / np.array(film["lengths_angstrom"])
    angle_ratio = sub["angle_deg"] / film["angle_deg"]
    scale = sub["area_angstrom2"] / film["area_angstrom2"]
    report["cross_side"] = dict(substrate_over_film_area_ratio=scale,
                                substrate_over_film_length_change=(s_f - 1).tolist(),
                                substrate_over_film_relative_angle_change=angle_ratio - 1,
                                substrate_minus_film_angle_deg=sub["angle_deg"] - film["angle_deg"])
    report["post_build_residual"] = dict(status="not_measured", reason="only unstrained surface rows supplied")
    if bounds is not None:
        valid_lengths_angles = [max(abs(s_f - 1)) <= bounds["max_length_tol"] + 1e-12 and
                                abs(angle_ratio - 1) <= bounds["max_angle_tol"] + 1e-12]
        if bounds.get("bidirectional", False):
            valid_lengths_angles.append(max(abs(1 / s_f - 1)) <= bounds["max_length_tol"] + 1e-12 and
                                        abs(1 / angle_ratio - 1) <= bounds["max_angle_tol"] + 1e-12)
        base_ratio = _area(_net(film["input_vectors_angstrom"])) / _area(_net(sub["input_vectors_angstrom"]))
        index_ratio = sub["area_index"] / film["area_index"]
        area_deltas = [abs(base_ratio - index_ratio), abs(1/base_ratio - 1/index_ratio)]
        if (not any(valid_lengths_angles) or min(area_deltas) >= bounds["max_area_ratio_tol"]
                or max(film["area_angstrom2"], sub["area_angstrom2"]) >= bounds["max_area"]):
            raise EvidenceMismatch("returned match violates declared ZSL search bounds",
                                   bounds=bounds, cross_side=report["cross_side"], area_ratio_deltas=area_deltas,
                                   areas_angstrom2=[film["area_angstrom2"], sub["area_angstrom2"]])
        report["checked_search_bounds"] = bounds.copy()
    return report


def _frame(output):
    ex = _unit(output[0])
    normal = _unit(np.cross(*output))
    ey = np.cross(normal, ex)
    return dict(origin_angstrom=[0., 0., 0.], ex=ex.tolist(), ey=ey.tolist(), normal=normal.tolist())


def _normal_registration(rows, frame):
    """Minimal proper rotation of the *normal only*, with explicit antiparallel gauge.

    No fitting of either in-plane angle, polar rotation, or shear. Common
    Cartesian azimuth is retained for parallel normals. For oppositely ordered
    normals use a declared pi turn about frame.ex, never a 2-D reflection.
    """
    n = _unit(np.cross(*rows))
    target = np.asarray(frame["normal"])
    cross = np.cross(n, target)
    cosine = np.clip(n @ target, -1, 1)
    if np.linalg.norm(cross) < 1e-12:
        ex = np.asarray(frame["ex"])
        rotation = np.eye(3) if cosine > 0 else 2 * np.outer(ex, ex) - np.eye(3)
    else:
        axis = _unit(cross)
        x, y, z = axis
        skew = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
        rotation = np.eye(3) + np.linalg.norm(cross) * skew + (1-cosine) * (skew @ skew)
    _check_close(rotation @ n, target, "registered oriented normal", TENSOR_TOL)
    _check_close(np.linalg.det(rotation), 1., "proper normal registration", TENSOR_TOL)
    return rotation


def _basis_setup(rows, output):
    frame = _frame(output)
    rotations = {s: _normal_registration(net, frame) for s, net in rows.items()}
    bases = {s: np.array(project_interface_net(net @ rotations[s].T, frame=frame)) for s, net in rows.items()}
    return frame, rotations, bases


def _provider_comparison(submatch, film, bases, frame, film_rotation, builder_strain=None):
    """Undo the actual from_zsl IEEE rotation, then project into registered film coordinates."""
    from pymatgen.analysis.elasticity.strain import Strain
    from pymatgen.core.surface import SlabGenerator

    oriented = SlabGenerator(film, submatch.film_miller, 20, 15, primitive=False).get_slab().oriented_unit_cell
    rotation = np.asarray(Strain.get_ieee_rotation(oriented))
    _check_close(rotation.T @ rotation, np.eye(3), "IEEE rotation metric", TENSOR_TOL)
    _check_close(np.linalg.det(rotation), 1., "IEEE proper rotation", TENSOR_TOL)
    raw_ieee = np.asarray(submatch.strain)
    source_cart = rotation.T @ raw_ieee @ rotation
    axes = np.array([frame["ex"], frame["ey"], frame["normal"]])
    transform = axes @ film_rotation
    projected = transform @ source_cart @ transform.T
    # The hypothetical B0 -> A0 map is not the natural A0 -> B0 tensor.
    v2 = calculate_applied_strain(bases["A"], bases["B"], bases["A"], bases["A"], frame=frame)["B"]
    v2_lift = np.zeros((3, 3))
    v2_lift[:2, :2] = v2["Green_Lagrange_strain"]
    error = _error(projected, v2_lift)
    builder_error = None if builder_strain is None else _error(source_cart, builder_strain)
    status = "pass" if max(error, builder_error or 0.) <= TENSOR_TOL else "blocked"
    return dict(status=status, source="pymatgen.SubstrateMatch.from_zsl and independent V2 film-reference map",
                mapping_direction="B0_to_A0", elastic_constants_supplied=False, strain_unit="dimensionless",
                provider_convention="3D Green-Lagrange strain in film IEEE axes; unit out-of-plane stretch",
                ieee_rotation_from_match_cartesian=rotation.tolist(), film_cartesian_to_registered_frame=transform.tolist(),
                provider_ieee_tensor=raw_ieee.tolist(), provider_registered_tensor_3d=projected.tolist(),
                v2_film_reference_tensor_2d=v2["Green_Lagrange_strain"],
                provider_von_mises_strain=float(submatch.von_mises_strain),
                max_abs_tensor_difference=error, tolerance=TENSOR_TOL,
                emitted_builder_strain=None if builder_strain is None else np.asarray(builder_strain).tolist(),
                emitted_builder_strain_max_abs_difference=builder_error)


def _match_object(record):
    from pymatgen.analysis.interfaces.zsl import ZSLMatch

    kwargs = {}
    for side in SIDES.values():
        for field, key in (("vectors", "input_vectors_angstrom"), ("sl_vectors", "vectors_angstrom"),
                           ("transformation", "enumeration_matrix")):
            kwargs[f"{side}_{field}"] = np.asarray(record[side][key])
    return ZSLMatch(**kwargs)


def _correspondence(source, target):
    """One unimodular reindex must reproduce BOTH ordered nets in parent Cartesian axes."""
    transforms = []
    for side in SIDES:
        ref, test = source[side], target[side]
        u = test @ np.linalg.pinv(ref)
        integer = np.rint(u)
        if (_error(u, integer) > 1e-8 or abs(round(np.linalg.det(integer))) != 1
                or _error(integer @ ref, test) > LENGTH_TOL):
            return None
        transforms.append(integer.astype(int))
    if not np.array_equal(*transforms):
        return None
    return transforms[0].tolist()


def _analyzer(film, substrate, bounds):
    from coherent_candidate import _match_record
    from pymatgen.analysis.interfaces.substrate_analyzer import SubstrateAnalyzer
    from pymatgen.core.surface import SlabGenerator

    # The analyzer reorients its slab lattice. Bring each of its Cartesian nets
    # back to the explicitly unreoriented parent axes before testing GL(2,Z).
    back = {}
    for side, structure in (("A", substrate), ("B", film)):
        matrices = [SlabGenerator(structure, PLANE, 20, 15, primitive=False, reorient_lattice=flag)
                    .get_slab().oriented_unit_cell.lattice.matrix for flag in (True, False)]
        back[side] = np.linalg.solve(*matrices)
        _check_close(back[side].T @ back[side], np.eye(3), "analyzer axes metric", TENSOR_TOL)
        _check_close(np.linalg.det(back[side]), 1., "analyzer parent axes rotation", TENSOR_TOL)
    results = []
    for index, m in enumerate(SubstrateAnalyzer(**bounds).calculate(
            film, substrate, film_millers=[PLANE], substrate_millers=[PLANE], lowest=False)):
        record = _match_record(m, index, None, None)
        rows = {s: np.asarray(record[k]["vectors_angstrom"]) for s, k in SIDES.items()}
        frame, rotations, bases = _basis_setup(rows, rows["A"])
        results.append(dict(analyzer_index=index, supercell=validate_supercell_match(record, bounds=bounds),
                            independent_recalculation=_provider_comparison(m, film, bases, frame, rotations["B"]),
                            match_index=index, natural_mismatch=_natural(frame, rotations, bases),
                            applied_strain=_state_only()[0], residual_mismatch=_state_only()[1],
                            parent_cartesian_rows={s: (net @ back[s]).tolist() for s, net in rows.items()},
                            analyzer_to_parent_row_rotation={s: r.tolist() for s, r in back.items()},
                            linked_candidate_ids=[]))
    return results


def _register_analyzer(rows, analyzer, candidate_id, comparison):
    links = []
    for item in analyzer:
        source = {s: np.asarray(net) for s, net in item["parent_cartesian_rows"].items()}
        u = _correspondence(source, rows)
        if u is not None:
            item["linked_candidate_ids"].append(candidate_id)
            calc = item["independent_recalculation"]
            ieee = np.asarray(calc["ieee_rotation_from_match_cartesian"])
            back = np.asarray(item["analyzer_to_parent_row_rotation"]["B"])
            transform = np.asarray(comparison["film_cartesian_to_registered_frame"]) @ back.T @ ieee.T
            film_tensor = transform @ calc["provider_ieee_tensor"] @ transform.T
            delta = _error(film_tensor, comparison["provider_registered_tensor_3d"])
            links.append(dict(analyzer_index=item["analyzer_index"], common_reindex=u,
                              analyzer_film_reference_in_candidate_frame=film_tensor.tolist(),
                              max_abs_tensor_difference=delta, tolerance=TENSOR_TOL,
                              status="pass" if delta <= TENSOR_TOL and calc["status"] == "pass" else "blocked"))
    return links

def _side_points(candidate, side, rotation, frame):
    """Resolve pre-build sites from registered parent images, post sites from the emitted structure."""
    from ase.cell import Cell

    parent = candidate["crystal_" + side.lower()]
    parent_sites = {r["atom_id"]: r for r in parent["atomic_sites"]}
    emitted = {r["derived_atom_id"]: r for r in candidate["structure"]["sites"]}
    output_cell = Cell(candidate["structure"]["lattice_vectors"])
    source_cell = Cell(parent["lattice_vectors"])
    axes = np.array([frame["ex"], frame["ey"]])
    x, y = [], []
    lineages = [r for r in candidate["atom_lineage"] if r["side"] == side]
    ids = {r["derived_atom_id"] for r in lineages}
    if (len(emitted) != len(candidate["structure"]["sites"]) or len(ids) != len(lineages)
            or ids != {key for key, r in emitted.items() if r["side"] == side}):
        raise ValueError("side site/lineage bijection failed")
    for row in lineages:
        if row["mapping_status"] != "resolved":
            raise ValueError("an unresolved parent image cannot witness a side displacement")
        actual = emitted[row["derived_atom_id"]]
        if actual["side"] != side or actual["species"] != row["final_species"]:
            raise ValueError("lineage contradicts emitted side or species")
        pre_frac = np.asarray(parent_sites[row["parent_atom_id"]]["fractional_coordinates"]) + row["image_shift"]
        pre = source_cell.cartesian_positions(pre_frac)
        post = output_cell.cartesian_positions(actual["fractional_coordinates"])
        _check_close(pre, row["original_coordinates"]["cartesian"], "ASE parent image Cartesian position")
        _check_close(pre_frac, row["original_coordinates"]["fractional"], "parent image fractional position", 1e-9)
        _check_close(actual["fractional_coordinates"], row["final_coordinates"]["fractional"],
                     "emitted vs lineage fractional position", 1e-9)
        _check_close(post, row["final_coordinates"]["cartesian"], "ASE output vs lineage position")
        _check_close(post, actual["cartesian_coordinates"], "ASE output vs emitted Cartesian position")
        x.append(axes @ rotation @ pre)
        y.append(axes @ post)
    return np.asarray(x), np.asarray(y)


def _replicated_witness(candidate, parents, rows, frame, rotations):
    """Replay the stacking operation with 2x2 replication BEFORE deformation.

    New tagged, physical atoms span the missing direction of a one-repeat
    sample. No post-build translations by the common interface cell are fitted.
    """
    from pymatgen.core.interface import Interface
    from pymatgen.core.surface import SlabGenerator

    axes = np.array([frame["ex"], frame["ey"]])
    params = candidate["source"]["parameters"]
    slabs, pre = {}, {}
    for side, name in SIDES.items():
        primitive = SlabGenerator(parents[name]["structure"], PLANE, params[name + "_thickness"], 3,
                                  in_unit_planes=params["in_layers"], primitive=True, center_slab=True,
                                  reorient_lattice=False).get_slab(shift=candidate["termination"][name + "_shift"])
        m = np.eye(3, dtype=int)
        m[:2, :2] = 2 * np.array(params["match"][name]["supercell_matrix"], dtype=int)
        primitive.make_supercell(m)
        _check_close(primitive.lattice.matrix[:2], 2 * rows[side], "doubled pre-stack net")
        tags = [f"{side}-{i}" for i in range(len(primitive))]
        primitive.add_site_property("probe_tag", tags)
        pre.update({tag: axes @ rotations[side] @ site.coords for tag, site in zip(tags, primitive, strict=True)})
        slabs[side] = primitive
    extended = Interface.from_slabs(slabs["A"], slabs["B"], gap=params["gap"],
                                    vacuum_over_film=params["vacuum_over_film"])
    _check_close(extended.lattice.matrix[:2], 2 * np.asarray(candidate["structure"]["lattice_vectors"])[:2],
                 "replayed vs emitted in-plane cell")
    out = {}
    for side, name in SIDES.items():
        sites = [s for s in extended if s.properties["interface_label"] == name]
        tags = [s.properties["probe_tag"] for s in sites]
        if set(tags) != {k for k in pre if k.startswith(side + "-")} or len(tags) != len(set(tags)):
            raise ValueError("tagged pre-stack supercell sites failed bijection")
        out[side] = np.array([pre[k] for k in tags]), np.array([axes @ s.coords for s in sites])
    return out


def _center(points):
    return points - points.mean(axis=0)


def _fit_points(points):
    x, y = map(_center, points)
    coefficients, _, rank, _ = np.linalg.lstsq(x, y, rcond=1e-10)
    return coefficients.T, int(rank)


def _observed(candidate, parents, rows, frame, rotations, bases):
    cell3 = np.asarray(candidate["structure"]["lattice_vectors"])[:2]
    cell = np.asarray(project_interface_net(cell3, frame=frame))
    samples = {s: _side_points(candidate, s, rotations[s], frame) for s in SIDES}
    original = {s: _fit_points(points) for s, points in samples.items()}
    replay = (_replicated_witness(candidate, parents, rows, frame, rotations)
              if any(rank < 2 for _, rank in original.values()) else {})
    receipts, final = {}, {}
    for side in SIDES:
        f, original_rank = original[side]
        source = "original parent-image/emitted-site pairs"
        points = samples[side]
        rank = original_rank
        if original_rank < 2:
            points = replay[side]
            f, rank = _fit_points(points)
            source = "pre-stack 2x2 tagged-slab replay plus original emitted pairs"
        if rank != 2 or np.linalg.det(f) <= 0:
            raise EvidenceMismatch("side-coordinate fit is rank deficient or reverses orientation",
                                   side=side, observed_rank=rank, required_rank=2, gradient=f.tolist(),
                                   determinant=float(np.linalg.det(f)))
        x, y = map(_center, points)
        x0, y0 = map(_center, samples[side])
        error = float(np.max(np.linalg.norm(x @ f.T - y, axis=1)))
        original_error = float(np.max(np.linalg.norm(x0 @ f.T - y0, axis=1)))
        final[side] = f @ bases[side]
        cell_error = _error(final[side], cell)
        state = "pass" if max(error, original_error, cell_error) <= LENGTH_TOL else "blocked"
        receipts[side] = dict(status=state, source=source, original_count=len(x0), original_rank=original_rank,
                              fit_count=len(x), fit_rank=rank, gradient_from_atom_differences=f.tolist(),
                              max_atom_residual_angstrom=error, max_original_atom_residual_angstrom=original_error,
                              measured_net_columns_angstrom=final[side].tolist(), emitted_cell_max_abs_angstrom=cell_error)
    return final, dict(side_witnesses=receipts, tolerance_angstrom=LENGTH_TOL, emitted_cell_columns_angstrom=cell.tolist())


def _state_only():
    return (dict(status="not_applied", reason="surface-net search has no emitted geometry"),
            dict(status="unknown", reason="no independently measured post-build nets"))


def _natural(frame, rotations, bases):
    return dict(calculate_natural_mismatch(bases["A"], bases["B"], frame=frame), status="pass",
                source="unstrained, ordered reduced surface rows",
                normal_registration="proper minimal rotation to the common normal; antiparallel half-turn about ex; no in-plane angular fit",
                parent_to_output_normal_rotation={s: r.tolist() for s, r in rotations.items()})


def _blocked(exc):
    return dict(status="blocked", reason=str(exc), **getattr(exc, "evidence", {}))


def _assess_candidate(candidate, raw, parents, analyzer):
    from pymatgen.analysis.interfaces.substrate_analyzer import SubstrateMatch
    from interface_adapter import digest

    params = candidate["source"]["parameters"]
    match = params["match"]
    candidate_id = candidate["candidate_id"]
    result = dict(candidate_id=candidate_id, match_index=match["match_index"], termination_index=params["termination_index"],
                  termination=candidate["termination"], output_sha256=candidate["output_sha256"],
                  atom_lineage_sha256=digest(candidate["atom_lineage"]), parent_sha256=params["parent_sha256"])
    for field in ("natural_mismatch", "independent_recalculation", "applied_strain", "residual_mismatch"):
        result[field] = dict(status="requires_confirmation", reason="ordered net correspondence not established")
    try:
        provider_object = _match_object(match)
        properties = raw["structure"].interface_properties
        for key, matrix in vars(provider_object).items():
            _check_close(matrix, properties[key], f"assembled interface/ZSL correspondence {key}")
        result["supercell"] = validate_supercell_match(match, bounds=params["search_bounds"])
    except (ValueError, np.linalg.LinAlgError) as exc:
        result["supercell"] = dict(_blocked(exc), reported_nets={name: match[name] for name in SIDES.values()})
        return result
    rows = {s: np.asarray(match[name]["vectors_angstrom"]) for s, name in SIDES.items()}
    try:
        frame, rotations, bases = _basis_setup(rows, np.asarray(candidate["structure"]["lattice_vectors"])[:2])
        result["natural_mismatch"] = _natural(frame, rotations, bases)
    except (ValueError, np.linalg.LinAlgError) as exc:
        result["natural_mismatch"] = _blocked(exc)
        return result
    try:
        submatch = SubstrateMatch.from_zsl(provider_object, parents["film"]["structure"], PLANE, PLANE)
        comparison = _provider_comparison(submatch, parents["film"]["structure"], bases, frame, rotations["B"],
                                          builder_strain=properties["strain"])
        links = _register_analyzer(rows, analyzer, candidate_id, comparison)
        comparison["analyzer_correspondences"] = links
        if any(link["status"] != "pass" for link in links):
            comparison["status"] = "blocked"
    except (ValueError, np.linalg.LinAlgError) as exc:
        comparison = _blocked(exc)
    result["independent_recalculation"] = comparison
    try:
        final, observed = _observed(candidate, parents, rows, frame, rotations, bases)
        applied = calculate_applied_strain(bases["A"], bases["B"], final["A"], final["B"], frame=frame)
        residual = calculate_residual_mismatch(final["A"], final["B"], frame=frame)
    except (ValueError, np.linalg.LinAlgError) as exc:
        result["applied_strain"] = _blocked(exc)
        result["residual_mismatch"] = dict(status="requires_confirmation", reason="two side nets could not be verified")
        return result
    independent_film = calculate_applied_strain(bases["A"], bases["B"], bases["A"], bases["A"], frame=frame)["B"]
    film_error = _error(applied["B"]["Green_Lagrange_strain"], independent_film["Green_Lagrange_strain"])
    substrate_error = _error(applied["A"]["Green_Lagrange_strain"], np.zeros((2, 2)))
    sound = all(r["status"] == "pass" for r in observed["side_witnesses"].values())
    result["applied_strain"] = dict(applied, status="pass" if sound and max(film_error, substrate_error) <= TENSOR_TOL
                                    else "blocked", source="observed side displacements", **observed,
                                    rigid_substrate_max_abs_E=substrate_error,
                                    measured_film_vs_required_max_abs=film_error, tensor_tolerance=TENSOR_TOL)
    relative_error = _error(residual["deformation_gradient_F_res"], np.eye(2))
    result["residual_mismatch"] = dict(residual, status="pass" if sound and relative_error <= TENSOR_TOL else "blocked",
                                       source="two independently fitted side nets",
                                       max_abs_net_difference_angstrom=_error(final["A"], final["B"]),
                                       max_abs_F_res_minus_identity=relative_error, gradient_tolerance=TENSOR_TOL)
    result["supercell"]["post_build_residual"] = {k: result["residual_mismatch"][k] for k in (
        "status", "max_abs_net_difference_angstrom", "max_abs_F_res_minus_identity", "gradient_tolerance")}
    return result


def build_provider_report(inputs_directory):
    """Re-read the two exact audited M331 files, rerun both providers, retain all observations."""
    from coherent_candidate import generate_coherent_interface_candidates, generate_zsl_matches
    from interface_adapter import normalize_interface_output, read_parent, versions
    from pymatgen.analysis.interfaces.substrate_analyzer import SubstrateMatch

    directory = Path(inputs_directory)
    parents = {}
    for name, expected in INPUT_HASHES.items():
        p = read_parent(directory / f"synthetic-{name}.vasp", name, "fixture-1", origin="synthetic_fixture")
        if p["sha256"] != expected:
            raise ValueError(f"POSCAR does not match the audited M3.3.1 bytes: {name}")
        parents[name] = p
    film, substrate = (parents[k]["structure"] for k in ("film", "substrate"))
    search = {}
    for label, tol in (("three_percent", .03), ("half_percent", .005)):
        bounds = dict(max_area=25, max_length_tol=tol, max_angle_tol=.002, max_area_ratio_tol=.1, bidirectional=False)
        result = generate_zsl_matches(film.lattice.matrix[:2], substrate.lattice.matrix[:2], **bounds)
        for record in result["matches"]:
            obj = _match_object(record)
            m = SubstrateMatch.from_zsl(obj, film, PLANE, PLANE)
            rows = {s: np.asarray(record[name]["vectors_angstrom"]) for s, name in SIDES.items()}
            frame, rotations, bases = _basis_setup(rows, rows["A"])
            record["natural_mismatch"] = _natural(frame, rotations, bases)
            record["supercell"] = validate_supercell_match(record, bounds=bounds)
            record["independent_recalculation"] = _provider_comparison(m, film, bases, frame, rotations["B"])
            record["applied_strain"], record["residual_mismatch"] = _state_only()
        search[label] = result
    # M331 recorded max_area_ratio_tol=0.09 for the conventional analyzer
    # (the library default), vs 0.10 in the builder's explicit bounds.
    analyzer_bounds = dict(max_area=32, max_length_tol=.03, max_angle_tol=.002,
                           max_area_ratio_tol=.09, bidirectional=False)
    analyzer = _analyzer(film, substrate, analyzer_bounds)
    candidates = []
    for raw in generate_coherent_interface_candidates(parents["substrate"], parents["film"],
                                                     interface_id="coherent", interface_revision="1"):
        fresh = normalize_interface_output(raw, parents["substrate"], parents["film"])
        candidates.append(_assess_candidate(fresh, raw, parents, analyzer))
    for item in analyzer:
        item["correspondence_status"] = ("linked_by_both_parent_lattices" if item["linked_candidate_ids"]
                                         else "separately_enumerated_no_verified_coherent_correspondence")
    return dict(source_type="M3.3.1 synthetic unrelaxed POSCAR controls", input_sha256=INPUT_HASHES.copy(),
                source_files={s: str(p["path"].name) for s, p in parents.items()},
                versions=dict(versions(), numpy=version("numpy")), square_searches=search,
                coherent_search_bounds=dict(analyzer_bounds, max_area_ratio_tol=.1), candidates=candidates,
                substrate_analyzer=dict(search_bounds=analyzer_bounds, film_plane=list(PLANE), substrate_plane=list(PLANE),
                    lowest=False, match_count=len(analyzer), matches=analyzer,
                    correspondence="same absolute Cartesian sublattices and common integral unimodular row reindex on both sides"))
