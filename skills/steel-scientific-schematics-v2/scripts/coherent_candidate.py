"""Bounded pymatgen ZSL and coherent-interface candidates. All lengths are angstrom.

Parent cells and their integer images use row lattice vectors. Stored affine maps
act on Cartesian columns. Geometry/provenance alone implies no relaxed interface.
"""
from importlib.metadata import version
from itertools import product
import math

import numpy as np
from pymatgen.analysis.interfaces.coherent_interfaces import CoherentInterfaceBuilder
from pymatgen.analysis.interfaces.zsl import ZSLGenerator
from pymatgen.core.surface import SlabGenerator
from scipy.linalg import polar


def _unit(v):
    return v / np.linalg.norm(v)


def _bounds(max_area, max_length_tol, max_angle_tol, max_area_ratio_tol, bidirectional):
    values = dict(max_area=max_area, max_length_tol=max_length_tol, max_angle_tol=max_angle_tol,
                  max_area_ratio_tol=max_area_ratio_tol)
    if any(isinstance(x, bool) or not math.isfinite(x) or x < 0 for x in values.values()) or max_area == 0:
        raise ValueError("ZSL bounds must be finite, with positive area and nonnegative tolerances")
    if type(bidirectional) is not bool:
        raise ValueError("bidirectional must be boolean")
    return dict(values, bidirectional=bidirectional)


def _surface_vectors(vectors):
    v = np.asarray(vectors, dtype=float)
    if v.shape != (2, 3) or not np.isfinite(v).all() or np.linalg.matrix_rank(v) != 2:
        raise ValueError("Expected two independent finite Cartesian lattice vectors (angstrom)")
    return v


def _integer_matrix(matrix):
    integer = np.rint(matrix).astype(int)
    if not np.allclose(matrix, integer, atol=1e-8, rtol=0):
        raise ValueError("Surface lattice transformation is not integral in the stated basis")
    return integer


def _surface_matrix(basis, reduced):
    transform = _integer_matrix(reduced @ np.linalg.pinv(basis))
    if not np.allclose(transform @ basis, reduced, atol=1e-7, rtol=0):
        raise ValueError("Surface cell cannot reproduce the reduced match vectors")
    return transform


def _angle(net):
    return math.degrees(math.atan2(np.linalg.norm(np.cross(*net)), np.dot(*net)))


def _metric_difference(film, substrate):
    f_length = np.linalg.norm(film, axis=1)
    s_length = np.linalg.norm(substrate, axis=1)
    return {"reference": "substrate vector lengths and included angle",
            "length_fraction": (f_length / s_length - 1).tolist(),
            "angle_difference_degrees": _angle(film) - _angle(substrate)}


def _match_record(match, index, film_atoms, substrate_atoms):
    f = np.asarray(match.film_sl_vectors)
    s = np.asarray(match.substrate_sl_vectors)
    deformation = np.asarray(match.match_transformation)
    counts = {}
    sides = {}
    for name, base, reduced, hnf, n in (
            ("film", np.asarray(match.film_vectors), f, match.film_transformation, film_atoms),
            ("substrate", np.asarray(match.substrate_vectors), s, match.substrate_transformation, substrate_atoms)):
        transform = _surface_matrix(base, reduced)
        sides[name] = {
            "input_vectors_angstrom": base.tolist(), "vectors_angstrom": reduced.tolist(),
            "area_angstrom2": float(np.linalg.norm(np.cross(*reduced))),
            "enumeration_matrix": _integer_matrix(hnf).tolist(), "supercell_matrix": transform.tolist()}
        counts[name] = "unknown" if n is None else n * abs(round(np.linalg.det(transform)))
    return {"match_index": index, **sides, "atom_counts": counts,
            "natural_mismatch": _metric_difference(f, s),
            "required_coherency": {
                "reference": "unstrained film reduced vectors, rigid substrate",
                "film_to_substrate_cartesian_matrix": deformation.tolist(),
                "film_length_change_fraction": (np.linalg.norm(s, axis=1) / np.linalg.norm(f, axis=1) - 1).tolist(),
                "film_green_lagrange_dimensionless": ((deformation.T @ deformation - np.eye(3)) / 2).tolist()},
            "applied_strain": {"status": "not_applied", "reason": "surface-net search only"},
            "residual_mismatch": {"status": "not_measured", "reason": "surface-net search only"}}


def generate_zsl_matches(film_vectors, substrate_vectors, *, max_area, max_length_tol, max_angle_tol,
                         max_area_ratio_tol, bidirectional=False, film_atoms_per_cell=None,
                         substrate_atoms_per_cell=None, area_budget=None):
    """Return every match yielded by this bounded search, including zero matches.

    Optional atom counts are for the supplied 2-D surface cells at a specified
    slab thickness. A net alone does not specify how many atoms occupy it.
    """
    bounds = _bounds(max_area, max_length_tol, max_angle_tol, max_area_ratio_tol, bidirectional)
    film, substrate = map(_surface_vectors, (film_vectors, substrate_vectors))
    for count in (film_atoms_per_cell, substrate_atoms_per_cell):
        if count is not None and (type(count) is not int or count <= 0):
            raise ValueError("A supplied surface-cell atom count must be a positive integer")
    executed = dict(bounds)
    if area_budget is not None:
        if isinstance(area_budget, bool) or not math.isfinite(area_budget) or area_budget <= 0:
            raise ValueError("area_budget must be positive, finite and in square angstrom")
        executed["max_area"] = min(max_area, area_budget)
    truncated = executed["max_area"] < max_area
    matches = [_match_record(match, index, film_atoms_per_cell, substrate_atoms_per_cell)
               for index, match in enumerate(ZSLGenerator(**executed)(film, substrate, lowest=False))]
    result = {"search_bounds": bounds, "area_unit": "angstrom^2", "tolerance_unit": "dimensionless",
            "film_vectors_angstrom": film.tolist(), "substrate_vectors_angstrom": substrate.tolist(),
            "match_count": len(matches), "matches": matches, "truncated": truncated,
            "enumeration": "all pymatgen ZSL matches within the stated bounds",
            "pymatgen_version": version("pymatgen")}
    if area_budget is not None:
        result.update(executed_search_bounds=executed, area_budget_angstrom2=area_budget,
                      enumeration="all matches within the executed area bound",
                      truncation_reason="caller area budget" if truncated else None)
    return result


def _species_key(species):
    return tuple(sorted((element, round(float(occupancy), 12)) for element, occupancy in species.items()))


def _parent_data(parent):
    structure = parent["structure"].copy()
    record = parent["record"]
    rows = np.asarray(record["lattice_vectors"], dtype=float)
    if not np.allclose(rows, structure.lattice.matrix, rtol=0, atol=1e-8):
        raise ValueError("Structure and registered parent lattices differ")
    if not all(record["pbc"]):
        raise ValueError("Each bulk parent requires three periodic lattice directions")
    if record.get("source", {}).get("sha256", parent["sha256"]) != parent["sha256"]:
        raise ValueError("Registered parent SHA-256 differs from record")
    atoms = {}
    for site in record["atomic_sites"]:
        species = _species_key({item["element"]: item["occupancy"] for item in site["species"]})
        atoms[site["atom_id"]] = (np.array(site["fractional_coordinates"]), species)
    labels = structure.site_properties.get("parent_atom", [])
    if len(atoms) != len(record["atomic_sites"]) or len(labels) != len(atoms) or set(labels) != set(atoms):
        raise ValueError("Source parent labels must identify the registered atoms uniquely")
    for site in structure:
        frac, species = atoms[site.properties["parent_atom"]]
        delta = site.frac_coords - frac
        if (np.linalg.norm((delta - np.rint(delta)) @ rows) > 1e-7
                or species != _species_key(site.species.get_el_amt_dict())):
            raise ValueError("Source parent label disagrees with species or registered coordinates")
    return structure, rows, atoms


def _slab_state(parent, miller, thickness, in_layers, shift):
    """Establish the origin on the unreduced slab before primitive regrouping.

    Its source labels survive orientation, wrapping, stacking and centering.
    Primitive reduction may average or relabel equivalent sites. We never use
    those regrouped labels to pick a parent.
    """
    structure, rows, atoms = parent
    settings = dict(min_slab_size=thickness, min_vacuum_size=3, in_unit_planes=in_layers,
                    center_slab=True, reorient_lattice=False)
    full = SlabGenerator(structure, miller, primitive=False, **settings).get_slab(shift=shift)
    primitive = SlabGenerator(structure, miller, primitive=True, **settings).get_slab(shift=shift)
    origin_offsets = []
    for site in full:
        frac, _ = atoms[site.properties["parent_atom"]]
        origin_offsets.append(np.linalg.solve(rows.T, site.coords) - frac)
    # All independent unreduced sites must establish the same translation
    # modulo parent lattice. Use [0,1) as the reproducible parent-cell gauge.
    origin_frac = np.array(origin_offsets[0], copy=True)
    origin_frac -= np.floor(origin_frac + 1e-10)
    delta = np.array(origin_offsets) - origin_frac
    if np.max(np.linalg.norm((delta - np.rint(delta)) @ rows, axis=1)) > 1e-7:
        raise ValueError("Unreduced slab contradicts a common parent-to-slab origin")
    return primitive, origin_frac @ rows


def _expanded_slab(primitive, vectors):
    transform = np.eye(3, dtype=int)
    transform[:2, :2] = _surface_matrix(primitive.lattice.matrix[:2], vectors)
    slab = primitive.copy()
    slab.make_supercell(transform)
    lattice_before_orthogonalization = slab.lattice.matrix.copy()
    return slab.get_orthogonal_c_slab(), transform, lattice_before_orthogonalization


def _stack_offsets(slabs, gap):
    """Reproduce from_slabs height placement before its final species sort."""
    substrate, film = slabs["A"][0], slabs["B"][0]
    sub_z = substrate.frac_coords[:, 2] * substrate.lattice.c
    film_z = -film.frac_coords[:, 2] * film.lattice.c
    shift_a = -min(sub_z)
    shift_b = max(sub_z) + shift_a + gap - min(film_z)
    placed = np.concatenate((sub_z + shift_a, film_z + shift_b))
    return {"A": shift_a, "B": shift_b}, float(np.mean(placed))


def _transform(parent_rows, expanded, origin, out_lattice, side, shift):
    """Active Cartesian transformation, including any handedness change."""
    slab, enlargement, raw_lattice = expanded
    output = out_lattice.matrix
    c_out = _unit(output[2])
    sign = 1 if side == "A" else -1
    target = np.stack((output[0], output[1], sign * slab.lattice.c * c_out))
    matrix = np.linalg.solve(slab.lattice.matrix, target).T
    translation = matrix @ origin + shift * c_out
    # An improper affine includes a reflection relative to the input slab
    # normal. Remove it explicitly to define the proper polar rotation.
    source_normal = _unit(np.cross(*slab.lattice.matrix[:2]))
    reflection = np.eye(3)
    if np.linalg.det(matrix) < 0:
        reflection -= 2 * np.outer(source_normal, source_normal)
    orientation, _ = polar(matrix @ reflection)
    parent_to_slab = np.linalg.solve(parent_rows.T, raw_lattice.T).T
    integer = np.rint(parent_to_slab).astype(int)
    parent_integer = np.allclose(parent_to_slab, integer, rtol=0, atol=1e-8)
    result = {"matrix": matrix.tolist(), "translation_angstrom": translation.tolist(),
              "orientation": orientation.tolist(), "reflection_before_proper_polar": reflection.tolist(),
              "matrix_convention": "output_xyz = matrix @ parent_image_xyz + translation_angstrom",
              "supercell_matrix": enlargement.tolist(),
              "supercell_matrix_basis": "unstrained primitive slab rows, including construction vacuum",
              "parent_to_expanded_slab_rows": parent_to_slab.tolist(),
              "parent_integer_supercell_matrix": integer.tolist() if parent_integer else None,
              "parent_integer_supercell_reason": ("integral in bulk parent basis" if parent_integer else
                                                  "primitive surface rows need fractional bulk coefficients"),
              "parent_to_centered_slab_origin_angstrom": origin.tolist(),
              "unstrained_expanded_slab_lattice_angstrom": raw_lattice.tolist()}
    return result


def _periodic_candidates(position, species, atoms, rows, transform, tol):
    """Enumerate all species-compatible integer images in a physical tolerance ball.

    An inverse-lattice bound gives a finite interval per integer coordinate
    even for skew cells. No nearest atom or first-hit tie break is used.
    """
    matrix = np.asarray(transform["matrix"])
    offset = np.asarray(transform["translation_angstrom"])
    forward = matrix @ np.asarray(rows).T
    inverse = np.linalg.inv(forward)
    source_frac = inverse @ (position - offset)
    bounds = np.linalg.norm(inverse, axis=1) * tol
    candidates = []
    for atom_id, (frac, key) in sorted(atoms.items()):
        if species != key:
            continue
        delta = source_frac - frac
        ranges = [range(math.ceil(d - b), math.floor(d + b) + 1) for d, b in zip(delta, bounds)]
        for shift in product(*ranges):
            residual = np.linalg.norm(forward @ (frac + shift) + offset - position)
            if residual <= tol:
                candidates.append({"parent_atom_id": atom_id, "image_shift": list(shift),
                                   "residual_angstrom": float(residual)})
    return candidates


def _miller(hkl):
    if len(hkl) != 3 or not any(hkl) or any(type(i) is not int for i in hkl):
        raise ValueError("Miller plane requires a nonzero integer triplet")
    return tuple(hkl)


def generate_coherent_interface_candidates(substrate, film, *, interface_id, interface_revision,
                                          substrate_miller=(0, 0, 1), film_miller=(0, 0, 1),
                                          substrate_thickness=2, film_thickness=2, gap=2,
                                          vacuum_over_film=10, in_layers=True, max_area=32,
                                          max_length_tol=.03, max_angle_tol=.002, max_area_ratio_tol=.1,
                                          bidirectional=False, termination_ftol=.25,
                                          filter_out_sym_slabs=True, mapping_tolerance_angstrom=1e-5):
    """Generate all builder terminations × all bounded ZSL matches.

    Terminations use indexed labels to avoid upstream dictionary-key collisions.
    Source labels on final sites are diagnostic only. Each candidate keeps all
    compatible periodic parents, including empty and multiply compatible sets.
    """
    bounds = _bounds(max_area, max_length_tol, max_angle_tol, max_area_ratio_tol, bidirectional)
    planes = {"A": _miller(substrate_miller), "B": _miller(film_miller)}
    if (min(gap, vacuum_over_film) < 0 or min(substrate_thickness, film_thickness, mapping_tolerance_angstrom) <= 0
            or not np.isfinite([gap, vacuum_over_film, substrate_thickness, film_thickness,
                                mapping_tolerance_angstrom]).all()):
        raise ValueError("Invalid coherent slab size, gap, vacuum or mapping tolerance")
    parents = {"A": _parent_data(substrate), "B": _parent_data(film)}
    builder = CoherentInterfaceBuilder(parents["A"][0], parents["B"][0], planes["B"], planes["A"],
                                       zslgen=ZSLGenerator(**bounds), termination_ftol=termination_ftol,
                                       label_index=True, filter_out_sym_slabs=filter_out_sym_slabs)
    params = dict(gap=gap, vacuum_over_film=vacuum_over_film, substrate_thickness=substrate_thickness,
                  film_thickness=film_thickness, in_layers=in_layers)
    thickness = {"A": substrate_thickness, "B": film_thickness}
    candidates = []
    if not builder.zsl_matches:
        return candidates
    for termination_index, labels in enumerate(builder.terminations):
        # Public labels do not expose the shifts selected by this exact builder.
        # Read its stored pair and independently reconstruct both pre-stack slabs.
        film_shift, substrate_shift = builder._terminations[labels]
        shifts = {"A": substrate_shift, "B": film_shift}
        termination = dict(substrate_label=labels[1], film_label=labels[0],
                           substrate_shift=float(substrate_shift), film_shift=float(film_shift),
                           shift_reference="fractional c of each unstrained oriented bulk cell")
        states = {k: _slab_state(parents[k], planes[k], thickness[k], in_layers, shifts[k]) for k in parents}
        interfaces = builder.get_interfaces(labels, **params)
        for index, (match, interface) in enumerate(zip(builder.zsl_matches, interfaces, strict=True)):
            nets = {"A": np.asarray(match.substrate_sl_vectors), "B": np.asarray(match.film_sl_vectors)}
            slabs = {k: _expanded_slab(states[k][0], nets[k]) for k in parents}
            offsets, mean = _stack_offsets(slabs, gap)
            center = interface.lattice.c / 2 - mean
            transforms = {k: _transform(parents[k][1], slabs[k], states[k][1], interface.lattice,
                                        k, offsets[k] + center) for k in parents}
            # Compare actual interface-labelled site multiplicities to both
            # replayed upstream supercells before allocating provenance rows.
            out_labels = interface.site_properties["interface_label"]
            if (out_labels.count("substrate"), out_labels.count("film")) != (len(slabs["A"][0]), len(slabs["B"][0])):
                raise ValueError("Reconstructed slab counts disagree with generated interface")
            sites = []
            for site in interface:
                side = {"substrate": "A", "film": "B"}[site.properties["interface_label"]]
                mapped = _periodic_candidates(site.coords, _species_key(site.species.get_el_amt_dict()),
                                              parents[side][2], parents[side][1], transforms[side],
                                              mapping_tolerance_angstrom)
                sites.append({"side": side, "source_label": site.properties["parent_atom"], "candidates": mapped})
            match_data = _match_record(match, index, len(states["B"][0]), len(states["A"][0]))
            placed = {k: nets[k] @ np.array(transforms[k]["matrix"]).T for k in parents}
            for net in placed.values():
                if not np.allclose(net, interface.lattice.matrix[:2], atol=1e-7, rtol=0):
                    raise ValueError("Applied coherent affine disagrees with generated interface lattice")
            match_data["applied_strain"] = {
                "status": "applied_in_generated_geometry", "reference": "each unstrained matched slab before joining",
                "film_green_lagrange_dimensionless": _green_lagrange(transforms["B"]["matrix"]),
                "substrate_green_lagrange_dimensionless": _green_lagrange(transforms["A"]["matrix"])}
            match_data["residual_mismatch"] = dict(
                status="measured_in_generated_geometry", **_metric_difference(placed["B"], placed["A"]),
                vector_difference_angstrom=(placed["B"] - placed["A"]).tolist())
            parameters = dict(**params, provider="pymatgen.CoherentInterfaceBuilder", search_bounds=bounds,
                              search_area_unit="angstrom^2", search_tolerance_unit="dimensionless",
                              thickness_unit="unit_planes" if in_layers else "angstrom", gap_and_vacuum_unit="angstrom",
                              substrate_miller=list(planes["A"]), film_miller=list(planes["B"]),
                              match=match_data, match_count=len(builder.zsl_matches), truncated=False,
                              termination_index=termination_index, termination_count=len(builder.terminations),
                              termination_ftol_angstrom=termination_ftol, filter_out_sym_slabs=filter_out_sym_slabs,
                              label_index=True, termination_options=[list(term) for term in builder.terminations],
                              slab_construction=dict(primitive=True, center_slab=True, reorient_lattice=False,
                                                     construction_vacuum_size=3,
                                                     construction_vacuum_unit="unit_planes" if in_layers else "angstrom"),
                              stack_construction=dict(center_slab=True, film_fractional_c_sign=-1,
                                                      in_plane_offset_fractional=[0, 0]),
                              translation_reference="film in-plane registry shift (output Cartesian angstrom)",
                              mapping_method="unreduced-slab origin and all species-compatible parent-cell images",
                              mapping_tolerance_angstrom=mapping_tolerance_angstrom,
                              parent_sha256={"A": substrate["sha256"], "B": film["sha256"]},
                              pymatgen_version=version("pymatgen"), pymatgen_core_version=version("pymatgen-core"))
            candidates.append(dict(structure=interface, sites=sites, transforms=transforms, normal=_unit(
                np.cross(*interface.lattice.matrix[:2])).tolist(), plane_a=list(planes["A"]), plane_b=list(planes["B"]),
                translation=[0.0, 0.0, 0.0], termination=termination, parameters=parameters, deletion_log=[],
                interface_id=interface_id, interface_revision=interface_revision))
    return candidates


def _green_lagrange(matrix):
    f = np.asarray(matrix)
    return ((f.T @ f - np.eye(3)) / 2).tolist()
