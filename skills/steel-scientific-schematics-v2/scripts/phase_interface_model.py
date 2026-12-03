"""Reassess phase-interface geometry, provenance and the scope of every candidate label.

A and B are the matrix and precipitate, respectively. All Cartesian coordinates
are in angstrom. Resource digests use the canonical M3.3.1 JSON convention.
Only records with a bound QA receipt can be consumed by a drawing backend.
"""
from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path

from crystal_structure import validate_structure
from interface_adapter import digest
from interface_candidate_qa import SEVERITY


TENSORS = ("natural_mismatch", "applied_strain", "residual_mismatch")
SIDES = (("A", "matrix"), ("B", "precipitate"))
RESOURCE_KINDS = {
    "matrix_crystal": "CrystalStructure", "precipitate_crystal": "CrystalStructure",
    "candidate_reference": "InterfaceCandidate", "ZSL_candidate": "ZSLMatch",
    "provider_reference": "ProviderMeasurement", "atom_lineage_reference": "AtomLineage",
    "registry_reference": "IndexedSurfaceRegistry", "orientation_relationship": "OrientationRelationship",
    "misfit_dislocation_reference": "BoundM32Dislocation", "misfit_definition_reference": "M32Definition",
    **{key: key for key in TENSORS},
}
CHECKS = ("references", "source", "parent_structures", "orientations_planes", "orientation_relationship",
          "zsl", "tensor_chain", "atom_lineage", "termination", "cross_interface_geometry",
          "periodic_contact_coverage", "contact_reference", "registry", "misfit_dislocation")
UNKNOWN = "requires_confirmation"
NA = "not_applicable"
ERRORS = (KeyError, ValueError, TypeError, IndexError, AttributeError, OSError, ArithmeticError)


def _require(test, message):
    if not test:
        raise ValueError(message)


def resolve_reference(ref, resources, kind=None):
    """Resolve an exact ID/revision/content digest; a named newer version cannot substitute."""
    _require(isinstance(ref, dict) and set(ref) == {"id", "revision", "sha256"},
             "Supply resource ID, revision and SHA-256")
    _require(all(isinstance(x, str) and x.strip() for x in ref.values()), "Empty resource identifier")
    entry = resources[ref["id"]]
    _require(entry["id"] == ref["id"] and entry["revision"] == ref["revision"]
             and digest(entry["data"]) == ref["sha256"], "Changed resource identity, revision or SHA-256")
    _require(kind is None or entry["kind"] == kind, "Wrong resource kind")
    return entry["data"]


def _record_binding(spec, report):
    return digest(dict(spec={k: v for k, v in spec.items() if k != "qa"},
                       qa={k: v for k, v in report.items() if k != "record_binding_sha256"}))


def verify_phase_binding(spec, resources):
    """Lightweight archival verification for rendering. Science is rerun by assess_phase_interface."""
    report = spec.get("qa", {})
    _require(report.get("record_binding_sha256") == _record_binding(spec, report),
             "Phase-interface specification or evidence receipt changed")
    for field, kind in RESOURCE_KINDS.items():
        if spec.get(field) is not None:
            try:
                resolve_reference(spec[field], resources, kind)
            except KeyError as exc:
                raise ValueError(f"Missing referenced resource {exc}") from exc
    return report


def _check(status="pass", **values):
    return dict(status=status, **values)


def _arrays_match(actual, expected, tolerance=1e-8):
    import numpy as np
    a, b = np.asarray(actual), np.asarray(expected)
    return a.shape == b.shape and a.dtype.kind in "fiu" and b.dtype.kind in "fiu" and np.allclose(
        a, b, rtol=0, atol=tolerance, equal_nan=False)


def _orientations(spec, parents):
    import numpy as np
    from grain_boundary_model import _array, _indices, _rotation, _unit
    normal = _array(spec["interface_normal"], (3,))
    _require(_arrays_match(normal, _unit(normal)), "Normal requires unit lab Cartesian components")
    rotations = {}
    for side, label in SIDES:
        rotations[side] = _rotation(spec[label + "_orientation"])
        hkl = _indices(spec[label + "_interface_plane"])
        rows = parents[side]["lattice_vectors"]
        reciprocal = np.linalg.solve(rows, hkl)
        _require(_arrays_match(rotations[side] @ _unit(reciprocal), normal),
                 "Signed reciprocal plane normal disagrees with the common Cartesian normal")
    return rotations


def _check_parent(record, ref, source_path):
    validate_structure(record)
    _require((record["crystal_id"], record["revision"]) == (ref["id"], ref["revision"]),
             "Parent identifier/revision mismatch")
    _require(record["pbc"] == [True, True, True], "Parent crystal requires three periodic directions")
    if record["structure_type"] == "file_backed":
        if source_path is None:
            return _check(UNKNOWN, reason="Original parent bytes unavailable", locator=record["source"]["locator"])
        observed = sha256(Path(source_path).read_bytes()).hexdigest()
        _require(observed == record["source"]["sha256"], "Original parent file SHA-256 differs")
        source = record["source"]
        if "interface_symmetry_candidate" in source:
            from interface_adapter import read_parent
            sym = source["interface_symmetry_candidate"]
            reread = read_parent(source_path,record["crystal_id"],record["revision"],fmt=source["format"],
                                 origin=source["origin"],symprec=sym["symprec_angstrom"],
                                 angle_tolerance=sym["angle_tolerance_deg"])["record"]
        else:
            from structure_adapter import read_structure
            reread = read_structure(source_path,backend=source["adapter"],fmt=source["format"],
                                    crystal_id=record["crystal_id"],revision=record["revision"],origin=source["origin"])
        _require(all(reread[k] == record[k] for k in ("lattice_vectors","atomic_sites","pbc")),
                 "Parent lattice, occupancy, site coordinates or IDs differ from raw structural input")
    return _check(site_count=len(record["atomic_sites"]), origin=record["source"]["origin"])


def _check_origin(spec, parents, paths):
    kind = spec["source"]["kind"]
    source = spec["source"]
    scopes = {"atomic_candidate": "generated_candidate", "ideal_indexed": "ideal_geometry",
              "file_indexed": "file_supported", "schematic": "conceptual"}
    _require(kind in scopes and spec["evidence_status"] == scopes[kind] and source["locator"].strip(),
             "Inconsistent source type, evidence status or locator")
    origin = source["origin"]
    _require(origin in ("synthetic_fixture", "defined_model", "experimental_reported", "computed", "unverified"),
             "Unknown source origin")
    if any(p["source"]["origin"] == "synthetic_fixture" for p in parents.values()):
        _require(origin == "synthetic_fixture", "Synthetic parents cannot support real-material provenance")
    if kind == "ideal_indexed":
        _require(origin in ("synthetic_fixture", "defined_model"), "Declared registry must be identified as ideal")
    if kind == "file_indexed":
        if paths.get("characterization") is None:
            return _check(UNKNOWN, reason="Independent indexed characterization bytes unavailable")
        raw = Path(paths["characterization"]).read_bytes()
        obs = json.loads(raw)
        _require(sha256(raw).hexdigest() == source["sha256"] and obs["kind"] == "indexed_phase_interface"
                 and obs["method"].strip() and obs["locator"] == source["locator"] and obs["origin"] == origin,
                 "Characterization identity or provenance differs")
        for key in ("interface_id", "revision", "matrix_phase", "precipitate_phase", "matrix_crystal",
                    "precipitate_crystal", "matrix_orientation", "precipitate_orientation",
                    "matrix_interface_plane", "precipitate_interface_plane", "interface_normal", "termination"):
            _require(obs[key] == spec[key], f"Characterization conflicts with {key}")
    return _check(kind=kind, origin=origin, locator=source["locator"])


def _face_registry(candidate, normal, tolerance):
    """Compare the actual opposing terminating layers in the periodic surface cell."""
    import numpy as np
    from ase.geometry import find_mic
    n = np.asarray(normal)
    cell = np.asarray(candidate["structure"]["lattice_vectors"])
    _require(_arrays_match(np.cross(*cell[:2]) / np.linalg.norm(np.cross(*cell[:2])), n),
             "Emitted surface basis disagrees with the registered plane normal")
    sites = candidate["structure"]["sites"]
    sides = [[s for s in sites if s["side"] == side] for side in ("A", "B")]
    # This provider places the substrate below the film and retains one explicit gap.
    faces = []
    levels = []
    for group, extremum in zip(sides, (max, min)):
        heights = [n @ s["cartesian_coordinates"] for s in group]
        level = extremum(heights)
        levels.append(float(level))
        faces.append([s for h, s in zip(heights, group) if abs(h-level) <= tolerance])
    _require(levels[1] > levels[0], "No registered, separated opposing terminations")
    _require(len(faces[0]) == len(faces[1]) > 0, "No complete bijection between projected face motifs")
    matched = []
    for a in faces[0]:
        deltas = np.asarray([s["cartesian_coordinates"] for s in faces[1]]) - a["cartesian_coordinates"]
        deltas -= np.outer(deltas @ n, n)
        _, distances = find_mic(deltas, cell=cell, pbc=[True, True, False])
        indices = np.flatnonzero(distances <= tolerance)
        _require(len(indices) == 1, "Projected termination lacks a unique in-register counterpart")
        j = indices[0]
        matched.append(dict(A=a["derived_atom_id"], B=faces[1][j]["derived_atom_id"],
                            lateral_residual_angstrom=float(distances[j])))
    _require(len({r["B"] for r in matched}) == len(matched), "Termination registry is not bijective")
    return _check(method="registered supercell and projected occupied termination-site bijection",
                  tolerance_angstrom=tolerance, pairs=matched, face_levels_angstrom=levels,
                  plane_point_lab_angstrom=(n * np.mean(levels)).tolist(),
                  maximum_lateral_residual_angstrom=max(r["lateral_residual_angstrom"] for r in matched))


def _coherent(spec, values, parents, paths, checks):
    import numpy as np
    from interface_match_provider import (_analyzer, _basis_setup, _fit_points, _side_points, _match_object,
                                          _provider_comparison, _register_analyzer, validate_supercell_match,
                                          LENGTH_TOL, TENSOR_TOL, PLANE)
    from interface_match_qa import assess_interface_match
    from interface_strain import calculate_natural_mismatch, calculate_applied_strain, calculate_residual_mismatch
    c = values["candidate_reference"]
    if c is None or values["provider_reference"] is None:
        checks["registry"] = _check(UNKNOWN, reason="Emitted structure and its registered provider measurement required")
        return None
    _require(values["registry_reference"] is None and values["misfit_dislocation_reference"] is None
             and values["misfit_definition_reference"] is None, "Cannot attach ideal disregistry to a coherent atomic candidate")
    _require((c["interface_id"], c["interface_revision"]) == (spec["interface_id"], spec["revision"]),
             "Candidate interface ID or revision differs")
    for side, label in SIDES:
        suffix = side.lower()
        _require(c["crystal_" + suffix] == parents[side] and c["orientation_"+suffix] == spec[label+"_orientation"]
                 and c["interface_plane_"+suffix] == spec[label+"_interface_plane"], "Candidate side binding differs")
    _require(c["interface_normal"] == spec["interface_normal"], "Candidate normal differs")
    expected_origin = {"synthetic":"synthetic_fixture", "ideal_interface_candidate":"defined_model"}
    _require(expected_origin.get(c["source"]["model_type"]) == spec["source"]["origin"]
             and spec["source"]["locator"] == c["candidate_id"],
             "Candidate model provenance or locator differs from declared origin")
    if values["atom_lineage_reference"] is None:
        checks["atom_lineage"] = _check(UNKNOWN, reason="No bound Atom Lineage")
        return None
    _require(c["atom_lineage"] == values["atom_lineage_reference"], "Atom Lineage differs from assembled candidate")
    measurement = values["provider_reference"]
    qa = assess_interface_match(measurement, c, source_paths=paths)
    structure = qa["evidence"]["structural_checks"]
    checks["atom_lineage"] = _check(max((v for k,v in structure.items() if k != "cross_interface_distances"),
                                        key=SEVERITY.__getitem__), structural_checks=structure,
                                    count=len(c["atom_lineage"]), audit_source_status=qa["source_status"])
    distance = qa["evidence"]["distance_reference"]
    checks["cross_interface_geometry"] = _check(qa["cross_interface_geometry_status"],
        pairs_evaluated=distance["cross_pairs_evaluated"], exact_coverage=distance["exact_cross_pairs_complete"])
    # Geometric registry can be judged with an unknown unlike-pair radius. Preserve the original
    # contact classification and allow only the specifically identified missing-reference condition.
    groups = distance["pair_statistics"]
    complete = (distance["exact_cross_pairs_complete"] and distance["expected_cross_pairs"] > 0
                and distance["cross_pairs_evaluated"] == distance["expected_cross_pairs"]
                and not distance["issues"] and not distance["prerequisite_issues"])
    missing_only = (complete and groups and all(set(g["reference_states"]) <= {"available","missing"}
                    and set(g["decision_counts"]) <= {"pass", UNKNOWN} for g in groups)
                    and any("missing" in g["reference_states"] for g in groups))
    coverage = qa["cross_interface_geometry_status"] if complete else max(UNKNOWN,qa["cross_interface_geometry_status"],
                                                                          key=SEVERITY.__getitem__)
    checks["periodic_contact_coverage"] = _check("pass" if complete and (
        coverage == "pass" or missing_only) else coverage,
        exact_coverage=complete, reference_only_gap=bool(missing_only),
        shortest_distance_angstrom=min((o["distance_angstrom"] for o in distance["contacts"].values()), default=None))
    checks["contact_reference"] = _check(qa["reference_distance_status"], pair_statistics=distance["pair_statistics"])
    _require(c["termination"] == spec["termination"] == measurement["termination"], "Termination binding differs")
    checks["termination"] = _check(selection=c["termination"], scope="provider termination on unrelaxed synthetic or ideal geometry")
    if values["ZSL_candidate"] is None or any(values[key] is None for key in TENSORS):
        checks["registry"] = _check(UNKNOWN, reason="Missing registered ZSL or tensor evidence")
        return None
    params = c["source"]["parameters"]
    match = values["ZSL_candidate"]
    _require(match == params["match"] and measurement["match_index"] == match["match_index"],
             "ZSL candidate differs from the assembled supercell")
    supercell = validate_supercell_match(match, bounds=params["search_bounds"])
    _require(all(measurement["supercell"][k] == v for k,v in supercell.items() if k != "post_build_residual"),
             "Supercell receipt differs from independently rebuilt signed ZSL matrices")
    checks["zsl"] = _check(indices={s: supercell[name]["area_index"] for s,name in (("A","substrate"),("B","film"))},
                            bounded_search=params["search_bounds"], match_index=match["match_index"])
    for key in TENSORS:
        _require(values[key] == measurement[key] and qa[key+"_status"] == "pass", f"Inconsistent {key} provider receipt")
    _require(qa["independent_recalculation_status"] == qa["source_status"] == "pass",
             "Source binding or independent provider tensor comparison incomplete")
    rows = {s: np.asarray(match[k]["vectors_angstrom"]) for s,k in (("A","substrate"),("B","film"))}
    frame, rotations, bases = _basis_setup(rows, np.asarray(c["structure"]["lattice_vectors"])[:2])
    from pymatgen.analysis.interfaces.substrate_analyzer import SubstrateMatch
    from pymatgen.core import Lattice, Structure
    structures = {side:Structure(Lattice(p["lattice_vectors"]),
        [{s.get("species_label",s["element"]):s["occupancy"] for s in a["species"]} for a in p["atomic_sites"]],
        [a["fractional_coordinates"] for a in p["atomic_sites"]]) for side,p in parents.items()}
    film = structures["B"]
    submatch = SubstrateMatch.from_zsl(_match_object(match),film,params["film_miller"],params["substrate_miller"])
    independent = measurement["independent_recalculation"]
    replayed = _provider_comparison(submatch,film,bases,frame,rotations["B"],
                                    builder_strain=independent["emitted_builder_strain"])
    _require(replayed["status"] == "pass" and all(
        _arrays_match(v, independent.get(k), TENSOR_TOL) if isinstance(v,(list,float)) else independent.get(k) == v
        for k,v in replayed.items()), "Independent provider tensor comparison differs on replay")
    run = spec["source"].get("provider_run",{})
    analyzer_bounds = run.get("substrate_analyzer_search_bounds")
    if analyzer_bounds is not None:
        _require(tuple(params["film_miller"]) == tuple(params["substrate_miller"]) == PLANE,
                 "M3.3.2.1 analyzer replay is scoped to its recorded (001) control")
        analyzer = _analyzer(film,structures["A"],analyzer_bounds)
        links = _register_analyzer(rows,analyzer,c["candidate_id"],replayed)
        _require(len(analyzer) == run["substrate_analyzer_count"]
                 and links == independent["analyzer_correspondences"], "Analyzer link or signed common reindex differs")
    elif independent.get("analyzer_correspondences"):
        checks["tensor_chain"] = _check(UNKNOWN,reason="No search bounds supplied for the recorded analyzer links")
        return None
    final = {}
    witnesses = {}
    for s in rows:
        points = _side_points(c, s, rotations[s], frame)
        f, rank = _fit_points(points)
        archived = measurement["applied_strain"]["side_witnesses"][s]
        _require(rank == archived["original_rank"] and archived["fit_rank"] == 2 and archived["status"] == "pass",
                 "Side displacement registry has insufficient rank or contradictory witnesses")
        if rank < 2:
            # Full-rank tagged replay may have sampled additional pre-deformation atoms.
            # No extrapolation from cell rows alone is accepted.
            checks["registry"] = _check(UNKNOWN, reason="Direct emitted-site fit is rank deficient for this candidate")
            return None
        x, y = (p - p.mean(axis=0) for p in points)
        error = float(np.max(np.linalg.norm(x @ f.T - y, axis=1)))
        _require(error <= LENGTH_TOL and _arrays_match(f, archived["gradient_from_atom_differences"], TENSOR_TOL),
                 "Emitted sites disagree with the side deformation witness")
        final[s] = f @ bases[s]
        _require(_arrays_match(final[s], archived["measured_net_columns_angstrom"], LENGTH_TOL)
                 and _arrays_match(final[s], measurement["applied_strain"]["emitted_cell_columns_angstrom"], LENGTH_TOL),
                 "Emitted atom-based surface net differs from the registered common supercell")
        witnesses[s] = dict(fit_rank=rank, count=len(x), maximum_residual_angstrom=error)
    expected = [calculate_natural_mismatch(bases["A"], bases["B"], frame=frame),
                calculate_applied_strain(bases["A"], bases["B"], final["A"], final["B"], frame=frame),
                calculate_residual_mismatch(final["A"], final["B"], frame=frame)]
    for key, numerical in zip(TENSORS, expected):
        _require(all(measurement[key].get(k) == v for k,v in numerical.items() if k != "status"),
                 f"Reconstructed tensor evidence differs for {key}")
    _require(_arrays_match(final["A"], final["B"], LENGTH_TOL) and
             _arrays_match(expected[2]["deformation_gradient_F_res"], np.eye(2), TENSOR_TOL),
             "Residual mismatch exceeds coherency tolerances")
    checks["tensor_chain"] = _check(mapping_closure=qa["evidence"]["mapping_closure"], side_witnesses=witnesses,
         length_tolerance_angstrom=LENGTH_TOL, gradient_tolerance=TENSOR_TOL)
    checks["registry"] = _face_registry(c, spec["interface_normal"], LENGTH_TOL)
    return "coherent_candidate"


def _natural_rows(parent, orientation, surface_translations):
    """A fractional surface translation must permute the occupied periodic parent motif."""
    import numpy as np
    from grain_boundary_model import _array
    coeffs = _array(surface_translations, (2, 3))
    rows = np.asarray(parent["lattice_vectors"])
    sites = parent["atomic_sites"]
    for v in coeffs:
        used = set()
        for site in sites:
            targets = []
            for target in sites:
                delta = np.asarray(site["fractional_coordinates"]) + v - target["fractional_coordinates"]
                if (np.linalg.norm((delta-np.rint(delta)) @ rows) < 1e-7
                        and site["species"] == target["species"]):
                    targets.append(target["atom_id"])
            _require(len(targets) == 1 and targets[0] not in used, "Invalid periodic parent surface translation")
            used.add(targets[0])
    return coeffs @ rows @ orientation.T


def indexed_tensors(reg, parents, rotations, normal):
    from interface_strain import (calculate_applied_strain, calculate_natural_mismatch,
                                  calculate_residual_mismatch, project_interface_net)
    frame = dict(origin_angstrom=reg["plane_point_lab_angstrom"], ex=reg["axes_lab"][0],
                 ey=reg["axes_lab"][1], normal=normal)
    natural, final = {}, {}
    for s,label in SIDES:
        rows = _natural_rows(parents[s], rotations[s], reg[label+"_translation_coefficients"])
        natural[s] = project_interface_net(rows, frame=frame)
        final[s] = project_interface_net(reg[label+"_rows_lab_angstrom"], frame=frame)
    tensors = (calculate_natural_mismatch(natural["A"], natural["B"], frame=frame),
               calculate_applied_strain(natural["A"], natural["B"], final["A"], final["B"], frame=frame),
               calculate_residual_mismatch(final["A"], final["B"], frame=frame))
    return dict(zip(TENSORS, tensors))


def _stripe_registry(spec, reg, values, parents, tensors, checks):
    import numpy as np
    from phase_misfit import bind_interface_misfit
    a0, b0 = map(np.asarray, (tensors["natural_mismatch"]["A0"], tensors["natural_mismatch"]["B0"]))
    a, b = map(np.asarray, (tensors["residual_mismatch"]["A1"], tensors["residual_mismatch"]["B1"]))
    for mat in (a0,b0,a,b):
        _require(_arrays_match(mat, np.diag(np.diag(mat))) and min(np.diag(mat)) > 0,
                 "This stripe witness needs positive pitches along orthogonal transverse and line axes")
    _require(_arrays_match(a,a0) and abs(a[1,1]-b[1,1]) <= 1e-8 and abs(b[0,0]-b0[0,0]) <= 1e-8,
             "Declared single-family registry requires a matched line repeat and free transverse B repeat")
    m,t = np.asarray(reg["axes_lab"])
    origin_a, origin_b, plane = (np.asarray(reg[k]) for k in (
        "origin_matrix_lab_angstrom", "origin_precipitate_lab_angstrom", "plane_point_lab_angstrom"))
    n = np.asarray(spec["interface_normal"])
    _require(abs((origin_a-plane) @ n) < 1e-8 and abs((origin_b-plane) @ n) < 1e-8,
             "Indexed surface origins must lie in the registered interface plane")
    rate = 1/a[0,0] - 1/b[0,0]
    _require(rate > 0, "Stripe construction expects a positive excess matrix cycle count along m")
    period = 1/rate
    _require(math.isclose(period, reg["period_angstrom"], rel_tol=1e-10), "Declared defect period differs from row beats")
    phase0 = (plane-origin_a) @ m/a[0,0] - (plane-origin_b) @ m/b[0,0]
    t_offset = (origin_b-origin_a) @ t/a[1,1]
    _require(abs(t_offset-round(t_offset)) < 1e-8, "No translational registry along the line direction")
    phase = lambda x: phase0 + rate*x
    cores = reg["core_positions_angstrom"]
    patches = reg["patch_centers_angstrom"]
    tol = reg["registry_tolerance_cycles"]
    _require(0 < tol < 0.25 and math.isclose(reg["patch_half_width_angstrom"], period*tol,
             rel_tol=1e-9), "Unjustified registry-width or patch threshold")
    _require(len(cores) >= 2 and len(patches) == len(cores)-1 and
             _arrays_match(np.diff(cores), np.full(len(patches),period)) and
             _arrays_match(patches, (np.asarray(cores[1:])+cores[:-1])/2),
             "Incomplete or mismatched core and registry patch locations")
    _require(all(abs(phase(x)-round(phase(x))) < 1e-8 for x in patches) and
             all(abs(abs(phase(x)-round(phase(x)))-.5) < 1e-8 for x in cores),
             "Patch or slip location does not have the stated relative phase")
    _require(math.isclose(cores[0],0,abs_tol=1e-8) and
             math.isclose(cores[-1],reg["window_extent_angstrom"][0],abs_tol=1e-8)
             and reg["window_extent_angstrom"][1] > 0, "Registry witness and drawing window differ")
    count_a,count_b = (round(period/net[0,0]) for net in (a,b))
    _require(count_a-count_b == 1 and _arrays_match([count_a*a[0,0],count_b*b[0,0]], [period,period]),
             "Repeat period does not close with one signed lattice translation")
    checks["registry"] = _check(method="declared indexed surface nets; signed phase measured along m, matched t repeat",
        period_angstrom=period, phase_offset_cycles=float(phase0), registry_tolerance_cycles=tol,
        patch_centers_angstrom=list(patches), patch_half_width_angstrom=reg["patch_half_width_angstrom"],
        matrix_repeats=count_a, precipitate_repeats=count_b, core_positions_angstrom=list(cores),
        plane_point_lab_angstrom=reg["plane_point_lab_angstrom"], scope="ideal projected stripe registry; no resolved core atoms")
    if values["misfit_dislocation_reference"] is None or values["misfit_definition_reference"] is None:
        checks["misfit_dislocation"] = _check(UNKNOWN, reason="Missing M3.2 dislocation or placements")
        return None
    definition = values["misfit_definition_reference"]
    overlay = bind_interface_misfit(parents["A"], definition, interface_id=spec["interface_id"],
        interface_revision=spec["revision"], normal_lab=spec["interface_normal"], plane_point_angstrom=plane.tolist(),
        parent_to_lab=spec["matrix_orientation"], translation_angstrom=origin_a.tolist())
    _require(overlay == values["misfit_dislocation_reference"], "Bound M3.2 overlay or signed geometry differs")
    _require(_arrays_match(overlay["spacing_direction_lab"],m) and _arrays_match(overlay["line_direction_lab"],t)
             and math.isclose(overlay["spacing_angstrom"],period,rel_tol=1e-9)
             and math.isclose(overlay["signed_relief_component_angstrom"],a[0,0],rel_tol=1e-9),
             "M3.2 signed relief disagrees with indexed surface phase-slip construction")
    actual = [float((np.asarray(o["core_cartesian_angstrom"])-plane) @ m) for o in overlay["occurrences"]]
    _require(_arrays_match(actual,cores), "Actual M3.2 core projection disagrees with phase-slip locations")
    checks["misfit_dislocation"] = _check(dislocation_id=overlay["dislocation_id"], model_type=overlay["model_type"],
        signed_relief_component_angstrom=overlay["signed_relief_component_angstrom"], spacing_angstrom=period,
        occurrences=len(actual), scope="ideal imposed disregistry; line and slip signs fixed")
    return "semi_coherent_candidate"


def _rotated_registry(spec, reg, tensors, checks):
    """Certify a declared family of irrational square-net rotations and sample the indexed footprint."""
    import numpy as np
    a0,b0 = (np.asarray(tensors["natural_mismatch"][k]) for k in ("A0","B0"))
    a,b = (np.asarray(tensors["residual_mismatch"][k]) for k in ("A1","B1"))
    _require(_arrays_match(a0,a) and _arrays_match(b0,b), "Incommensurate control requires both nets unstrained")
    _require(_arrays_match(a,np.eye(2)*a[0,0]) and a[0,0]>0, "Witness requires a square indexed matrix net")
    cert = reg["irrational_rotation_witness"]
    i,j = cert["signed_integer_pair"]
    _require(type(i) is int and type(j) is int and i*j != 0, "Invalid signed rotation integers")
    denominator2 = i*i+j*j
    _require(math.isqrt(denominator2)**2 != denominator2, "Rotation denominator is rational")
    p,q = cert["precipitate_over_matrix_pitch_ratio"]
    _require(type(p) is int and type(q) is int and min(p,q)>0, "Missing exact rational parent pitch ratio")
    rotation = np.asarray([[i,-j],[j,i]])/math.sqrt(denominator2)
    _require(_arrays_match(b, a[0,0]*float(Fraction(p,q))*rotation,1e-9),
             "Exact rotation and pitch declaration disagree with oriented unstrained parents")
    # A nonzero integer vector remains a nonzero integer vector under [[i,-j],[j,i]].
    # Multiplication by (p/q)/sqrt(i²+j²) makes at least one component irrational.
    # Float agreement validates use of the source's exact construction; it cannot prove a measured angle irrational.
    _require(spec["source"]["kind"] == "ideal_indexed", "Exact construction is restricted to the ideal indexed model")
    size = reg["sample_grid_shape"]
    _require(len(size) == 2 and all(type(k) is int and 8 <= k <= 128 for k in size),
             "Invalid finite registry audit grid")
    tol = reg["registry_tolerance_cycles"]
    _require(0 < tol <= .1, "Finite registry threshold must resolve a tenth-cycle or less")
    axes = np.asarray(reg["axes_lab"])
    plane,oa,ob = (np.asarray(reg[k]) for k in ("plane_point_lab_angstrom","origin_matrix_lab_angstrom",
                                                  "origin_precipitate_lab_angstrom"))
    _require(_arrays_match(oa,plane) and abs((ob-plane) @ spec["interface_normal"]) < 1e-8
             and _arrays_match(reg["window_extent_angstrom"], (np.asarray(size)-1)*a[0,0]),
             "Sampling grid disagrees with surface origins or physical footprint")
    offsets = axes @ (oa-ob)
    grid = np.indices(size).reshape(2,-1)
    fractional = np.linalg.solve(b, a @ grid + offsets[:,None])
    distances = np.linalg.norm(b @ (fractional - np.rint(fractional)), axis=0)
    nearest = (distances <= tol*np.linalg.norm(b[:,0])).reshape(size)
    # Require distributed disregistry, not only the nonexistence of an exact reciprocal cell.
    fraction = float(nearest.mean())
    _require(fraction <= .10 and not (nearest[1:,:] & nearest[:-1,:]).any()
             and not (nearest[:,1:] & nearest[:,:-1]).any(),
             "Finite-window sites support contiguous registered rows or too much registered area")
    checks["registry"] = _check(method="exact incommensurate rotated square nets and nearest-site finite window",
        signed_integer_pair=[i,j], rational_pitch_ratio=[p,q], irrational_radical=denominator2,
        measured_registry_fraction=fraction, examined_sites=int(nearest.size), registered_sites=int(nearest.sum()),
        nearest_site_threshold_angstrom=float(tol*np.linalg.norm(b[:,0])), contiguous_registered_row=False,
        maximum_nearest_separation_angstrom=float(distances.max()), plane_point_lab_angstrom=plane.tolist(),
        scope="ideal unstrained indexed surfaces over the declared footprint; parent lattice constants fixed by construction")
    return "incoherent_candidate"


def _indexed(spec,values,parents,rotations,checks):
    reg = values["registry_reference"]
    _require(all(values[key] is None for key in ("candidate_reference","atom_lineage_reference","provider_reference")),
             "Independent indexed nets cannot claim assembled atomic sites or fitted coherent provider results")
    _require(values["ZSL_candidate"] is None, "Indexed registry witness has no registered provider ZSL supercell")
    checks["zsl"] = _check(NA, reason="No provider-supercell claim for independently indexed surfaces")
    checks["atom_lineage"] = _check(NA, reason="Indexed planes and row vectors only; no assembled atomic sites")
    checks["cross_interface_geometry"] = _check(NA, reason="No assembled atom positions")
    checks["periodic_contact_coverage"] = _check(NA, reason="No assembled atom positions")
    checks["contact_reference"] = _check(NA, reason="No cross-interface atomic pairs")
    checks["termination"] = _check(UNKNOWN if spec["termination"] is None else "pass",
        scope="indexed geometry only", selection=spec["termination"])
    if reg is None or any(values[key] is None for key in TENSORS):
        checks["registry"] = _check(UNKNOWN, reason="Missing registry field or registered tensor evidence")
        return None
    tensors = indexed_tensors(reg, parents, rotations, spec["interface_normal"])
    for key in TENSORS:
        _require(values[key] == tensors[key], f"Ideal indexed nets contradict supplied {key}")
    checks["tensor_chain"] = _check(scope="exactly recomputed M3.3.2.1 tensors on defined indexed nets",
                                    measured_atom_displacements=False)
    if reg["kind"] == "periodic_disregistry_stripes":
        return _stripe_registry(spec, reg, values, parents, tensors, checks)
    if reg["kind"] == "rotated_unstrained_nets":
        _require(values["misfit_dislocation_reference"] is None and values["misfit_definition_reference"] is None,
                 "No dislocation family specified by the incommensurate-net witness")
        return _rotated_registry(spec, reg, tensors, checks)
    raise ValueError("Unrecognized registry construction")


def assess_phase_interface(spec, resources, *, source_paths=None):
    """Rebuild applicable checks. A candidate label is confined to geometry in the sided source model."""
    parents, values = {}, {}
    checks = {k:_check(UNKNOWN, reason="Evidence not established") for k in CHECKS}
    checks["misfit_dislocation"] = _check(NA, reason="No dislocation family claimed")
    checks["orientation_relationship"] = _check(UNKNOWN, reason="No indexed OR declaration")
    label = None
    paths = source_paths or {}
    stage = "references"
    try:
        _require(all(isinstance(spec[k],str) and spec[k].strip() for k in (
            "interface_id","revision","matrix_phase","precipitate_phase")), "Missing interface or phase identity")
        _require(spec["contract_version"] == "1.0", "Unknown phase-interface contract version")
        for field,kind in RESOURCE_KINDS.items():
            ref = spec[field]
            values[field] = None if ref is None else resolve_reference(ref,resources,kind)
        checks[stage] = _check(count=sum(v is not None for v in values.values()))
        stage = "parent_structures"
        parents = {s:values[label+"_crystal"] for s,label in SIDES if values[label+"_crystal"] is not None}
        receipts = {s:_check_parent(parents[s],spec[label+"_crystal"],paths.get(s))
                    for s,label in SIDES if s in parents}
        checks[stage] = _check(max((v["status"] for v in receipts.values()),key=SEVERITY.__getitem__)
                               if len(receipts) == 2 else UNKNOWN, sides=receipts)
        stage = "source"
        checks[stage] = _check_origin(spec,parents,paths)
        mode = spec["source"]["kind"]
        if mode == "schematic":
            _require(not any(values[k] is not None for k in RESOURCE_KINDS if k not in
                        ("matrix_crystal","precipitate_crystal","orientation_relationship")),
                     "Schematic source cannot supply atomistic or registry evidence")
        elif checks["parent_structures"]["status"] == checks["source"]["status"] == "pass":
            stage = "orientations_planes"
            if all(spec[k] is not None for k in ("matrix_orientation","precipitate_orientation",
                   "matrix_interface_plane","precipitate_interface_plane","interface_normal")):
                rotations = _orientations(spec,parents)
                checks[stage] = _check(normal=spec["interface_normal"], convention="active parent Cartesian to lab")
                if values["orientation_relationship"] is not None:
                    from phase_orientation import evaluate_orientation_relationship
                    stage = "orientation_relationship"
                    checks[stage] = evaluate_orientation_relationship(values[stage],parents["A"],parents["B"],
                                                    (rotations["A"].T @ rotations["B"]).tolist())
                stage = "registry"
                if mode == "atomic_candidate":
                    label = _coherent(spec,values,parents,paths,checks)
                else:
                    label = _indexed(spec,values,parents,rotations,checks)
    except ERRORS as exc:
        checks[stage] = _check("blocked",reason=str(exc))
    geometry_gates = ["references","source","parent_structures","orientations_planes","orientation_relationship",
                      "registry","tensor_chain"]
    if spec.get("source",{}).get("kind") == "atomic_candidate":
        geometry_gates += ["zsl","atom_lineage","periodic_contact_coverage","termination"]
    if spec.get("misfit_dislocation_reference") is not None or label == "semi_coherent_candidate":
        geometry_gates.append("misfit_dislocation")
    geometry = max((checks[k]["status"] for k in geometry_gates if checks[k]["status"] != NA),key=SEVERITY.__getitem__)
    if label is None and geometry == "pass":
        geometry = UNKNOWN
    status = max((v["status"] for v in checks.values() if v["status"] != NA),key=SEVERITY.__getitem__)
    report = dict(policy="phase-interface-qa/1",classification=label if label and geometry == "pass" else "interface_only",
                  status=status,geometry_status=geometry,checks=checks,scientific_review="pending",
                  scope="Geometry of the declared source model; real-interface character, energy and stability require independent evidence")
    report["record_binding_sha256"] = _record_binding(spec,report)
    return report
