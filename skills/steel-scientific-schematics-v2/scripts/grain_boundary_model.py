"""Boundary crystallography, evidence and read-only preflight for GrainBoundary v1.

Rows are direct lattice vectors in angstrom. Orientations actively map a parent
Cartesian column to the common lab. A and B share a prescribed reference
Cartesian gauge before their two independent rotations. No atom is generated
here. Geometry calculations run in the materials environment; archive integrity
verification requires only the standard library.
"""
from fractions import Fraction
import hashlib
import itertools
import json
import math
from pathlib import Path

from crystal_structure import check_prototype, validate_structure
from interface_adapter import digest
from interface_candidate_qa import SEVERITY, validate_interface_candidate

SIDES = ("A", "B")
CHECKS = ("orientations", "rotation_axis", "rotation_angle", "boundary_planes",
          "interface_normal", "sigma", "atom_identity", "periodic_images",
          "cross_boundary_contacts", "atom_overlap", "termination", "boundary_translation",
          "lattice_matching", "source_integrity", "atom_deletions", "revision_consistency")
CONVENTION = {
    "length_unit": "angstrom", "angle_unit": "degree", "lattice_vectors": "rows",
    "parent_coordinates": "x_parent=(f+image_shift)@L",
    "orientation": "active Cartesian columns, x_lab=R_side@x_parent+t_side",
    "relative_rotation": "R_B@R_A.T in lab, common reference Cartesian axes",
    "normal": "oriented unit vectors, R_side@solve(L_side,hkl) normalized",
    "translation": "t_B-t_A in lab; provider ab_shift moves A in output a,b",
}
ERRORS = (KeyError, TypeError, ValueError, IndexError, ArithmeticError)
UNKNOWN = "requires_confirmation"


def _binding(spec, candidate, report):
    inputs = {k: v for k, v in spec.items() if k != "qa"}
    evidence = {k: v for k, v in report.items() if k != "record_binding_sha256"}
    return digest({"specification": inputs, "candidate": digest(candidate), "report": evidence})


def verify_record_binding(spec, candidate=None):
    """Detect changed science inputs, candidate or QA before drawing archived geometry."""
    report = spec.get("qa", {})
    if report.get("record_binding_sha256") != _binding(spec, candidate, report):
        raise ValueError("Grain boundary specification, candidate or QA changed; recalculate before rendering")
    return True


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _array(values, shape):
    import numpy as np
    data = np.asarray(values)
    _require(data.shape == shape and data.dtype.kind in "fiu" and np.isfinite(data).all(),
             f"Expected finite numerical data of shape {shape}")
    return data.astype(float)


def _indices(values):
    _require(isinstance(values, (list, tuple)) and len(values) == 3 and
             all(type(v) is int for v in values) and any(values), "Expected three nonzero-direction integer indices")
    return values


def _unit(x):
    import numpy as np
    length = np.linalg.norm(x)
    _require(length > 0 and np.isfinite(length), "Zero or nonfinite direction")
    return x / length


def _rotation(values):
    import numpy as np
    matrix = _array(values, (3, 3))
    _require(np.allclose(matrix.T @ matrix, np.eye(3), rtol=0, atol=1e-9)
             and abs(np.linalg.det(matrix)-1) < 1e-9, "Expected proper SO(3) orientation")
    return matrix


def _same(a, b, tol=1e-8):
    import numpy as np
    return np.shape(a) == np.shape(b) and np.allclose(a, b, rtol=0, atol=tol)


def _check(status="pass", **evidence):
    return {"status": status, **evidence}


def _worst(*states):
    return max(states, key=SEVERITY.__getitem__)


def _signed_permutations():
    import numpy as np
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((-1, 1), repeat=3):
            yield np.diag(signs) @ np.eye(3, dtype=int)[list(perm)]


def _fcc_pair(parents):
    """Authorize cubic symmetry equivalence only for verified equivalent fcc motifs."""
    if parents is None:
        return False
    import numpy as np
    for parent in parents.values():
        try:
            check_prototype("fcc", parent)
        except ValueError:
            return False
    return (parents["A"]["atomic_sites"][0]["species"] == parents["B"]["atomic_sites"][0]["species"]
            and np.isclose(parents["A"]["lattice_parameters"]["a"], parents["B"]["lattice_parameters"]["a"],
                           rtol=1e-9, atol=1e-8))


def _fcc_csl(rot, rows):
    """Index of the intersection of two primitive FCC translation lattices.

    For x_A integral, x_B = D x_A must be integral. Smith invariant factors
    s_i of qD give the kernel index product(q/gcd(q,s_i)); for a 3x3 integer
    matrix they follow from gcd of entries, 2x2 minors, and the determinant.
    """
    import numpy as np
    face = np.array([[0., .5, .5], [.5, 0., .5], [.5, .5, 0.]])
    primitive = {s: rot[s] @ (face @ rows[s]).T for s in SIDES}
    d = np.linalg.solve(primitive["B"], primitive["A"])
    rational = [Fraction(float(x)).limit_denominator(256) for x in d.flat]
    q = math.lcm(*(x.denominator for x in rational))
    if q > 256 or max(abs(float(f)-v) for f,v in zip(rational, d.flat)) > 1e-10:
        return None
    nums = [int(f*q) for f in rational]
    a, b, c = nums[:3], nums[3:6], nums[6:]
    minors = [u[i]*v[j] - u[j]*v[i] for u,v in ((a,b),(b,c),(a,c))
              for i,j in ((0,1),(1,2),(0,2))]
    det = sum(a[i]*(b[(i+1)%3]*c[(i+2)%3]-b[(i+2)%3]*c[(i+1)%3]) for i in range(3))
    g1, g2 = math.gcd(*nums), math.gcd(*minors)
    _require(abs(det) == q**3 and g1 and g2, "Distinct primitive volumes or singular CSL map")
    factors = [g1, g2//g1, abs(det)//g2]
    return dict(index=math.prod(q//math.gcd(q,s) for s in factors),
                method="primitive FCC translation-lattice intersection, integer Smith invariants",
                primitive_B_inverse_A_numerator=[a,b,c], denominator=q, smith_invariants=factors,
                rational_reconstruction_tolerance=1e-10, maximum_denominator=256)


def _cubic_symmetry(rot, rows, normal, twin):
    import numpy as np
    from scipy.spatial.transform import Rotation
    axes = {s: rot[s] @ np.vstack([_unit(v) for v in rows[s]]).T for s in SIDES}
    mirror = np.eye(3) - 2*np.outer(normal, normal)
    operator = axes["B"].T @ mirror @ axes["A"]
    equivalents = list(_signed_permutations())
    symmetric = any(_same(operator, op) for op in equivalents)
    alternative = None
    if twin and symmetric:
        for op in equivalents:
            if np.linalg.det(op) < 0:
                continue
            matrix = axes["B"] @ op @ axes["A"].T
            rv = Rotation.from_matrix(matrix).as_rotvec()
            angle = math.degrees(np.linalg.norm(rv))
            if angle < 1e-6 or abs(_unit(rv) @ normal) > 1e-8:
                continue
            uvw = axes["A"].T @ _unit(rv)
            scaled = uvw / max(abs(uvw))
            if not _same(np.sort(abs(scaled)), [0,1,1]):
                continue
            if alternative is None or angle < alternative["angle_deg"] - 1e-6:
                alternative = dict(angle_deg=angle, axis_lab=_unit(rv).tolist(),
                                   axis_uvw_A=np.rint(scaled).astype(int).tolist(),
                                   proper_cubic_reindex_B=op.tolist(), matrix_lab=matrix.tolist(),
                                   convention="G_B S_B G_A.T, G columns are oriented conventional cubic axes")
    return dict(mirror_lattice_equivalence=symmetric, mirror_operator_B_from_A=operator.tolist(),
                equivalent_symmetric_tilt=alternative,
                scope="lattice-orientation relation; microscopic translation and termination separate")


def _character(geometry, rot, rows, parents, candidate, spec):
    import numpy as np
    from scipy.spatial.transform import Rotation
    checks = {}
    relative = rot["B"] @ rot["A"].T
    rv = Rotation.from_matrix(relative).as_rotvec()
    magnitude = float(np.linalg.norm(rv))
    angle = math.degrees(magnitude)
    axis = _unit(rv) if magnitude > 1e-9 else None
    axis_decl = spec["rotation_axis"]
    _require(axis_decl["side"] in SIDES and axis_decl["basis"] == "direct_lattice",
             "Rotation axis needs side-specific direct lattice indices")
    side = axis_decl["side"]
    stated = _unit(rot[side] @ (_indices(axis_decl["indices"]) @ rows[side]))
    requested_angle = spec["misorientation_angle"]
    _require(type(requested_angle) in (float,int) and 0 <= requested_angle <= 180, "Angle must be in [0,180] degrees")
    checks["rotation_angle"] = _check("pass" if abs(angle-requested_angle) < 1e-6 else "blocked",
                                      computed_deg=angle, declared_deg=requested_angle, relative_matrix_lab=relative.tolist())
    if axis is None:
        checks["rotation_axis"] = _check(UNKNOWN, reason="Axis undefined for the identity rotation")
    else:
        # Sign is arbitrary at exactly pi; at other angles use an oriented axis.
        if abs(angle-180) < 1e-6 and axis @ stated < 0:
            axis = -axis
        checks["rotation_axis"] = _check("pass" if _same(stated,axis,1e-7) else "blocked",
                                         measured_lab=axis.tolist(), declared_lab=stated.tolist(),
                                         side=side, direct_indices=axis_decl["indices"])
    normals = {s: _unit(rot[s] @ np.linalg.solve(rows[s], _indices(spec["plane_"+s.lower()]))) for s in SIDES}
    normal = _array(spec["interface_normal"], (3,))
    common = _same(normals["A"], normals["B"])
    checks["boundary_planes"] = _check("pass" if common else "blocked",
                                        reciprocal_normals_lab={s:n.tolist() for s,n in normals.items()})
    checks["interface_normal"] = _check("pass" if all(_same(normal,n) for n in normals.values()) else "blocked",
                                         declared_lab=normal.tolist(), oriented_planes=True)
    normal = _unit(normal)
    fcc = _fcc_pair(parents)
    sigma = _fcc_csl(rot,rows) if fcc else None
    proposed = spec["sigma_value"]
    checks["sigma"] = _check(UNKNOWN, reason="No independently verified CSL index")
    if sigma is not None:
        witness = {} if candidate is None else candidate["source"]["parameters"]
        reported = [] if candidate is None else [witness.get("sigma"), witness.get("sigma_from_site_prop")]
        agrees = all(type(s) is int and s == sigma["index"] for s in [proposed, *reported] if s is not None)
        complete = proposed is not None and all(s is not None for s in reported)
        checks["sigma"] = _check("blocked" if not agrees else "pass" if complete else UNKNOWN, declared=proposed,
                                 provider_values=reported, independent=sigma)
    dot_axis = None if axis is None else abs(float(axis @ normal))
    is_twist = axis is not None and np.linalg.norm(np.cross(axis,normal)) < 1e-7
    is_tilt = axis is not None and dot_axis < 1e-7
    def family111(s):
        values = np.abs(spec["plane_"+s.lower()])
        return min(values)>0 and max(values)==min(values)
    twin = (fcc and sigma is not None and sigma["index"] == 3 and all(family111(s) for s in SIDES))
    symmetry = _cubic_symmetry(rot,rows,normal,twin) if fcc else {}
    twin = bool(twin and common and symmetry.get("mirror_lattice_equivalence"))
    kind = ("indeterminate" if axis is None else "twist" if is_twist else "symmetric_tilt"
            if is_tilt and symmetry.get("mirror_lattice_equivalence") else "tilt" if is_tilt else "mixed")
    claims = {"fcc_sigma3_twin":twin, "twist":is_twist, "symmetric_tilt":kind=="symmetric_tilt",
              "tilt":is_tilt, "mixed":kind=="mixed", "unspecified":True}
    valid = claims.get(spec["boundary_type"],False)
    checks["boundary_planes"]["declared_boundary_type"] = spec["boundary_type"]
    checks["boundary_planes"]["verified_boundary_type"] = bool(valid)
    if not valid:
        checks["boundary_planes"]["status"] = "blocked" if candidate is not None or not is_tilt else UNKNOWN
    indices = {}
    if axis is not None:
        for s in SIDES:
            coeff = np.linalg.solve(rows[s].T, rot[s].T @ axis)
            scaled = coeff / max(abs(coeff))
            fr = [Fraction(float(x)).limit_denominator(32) for x in scaled]
            q = math.lcm(*(x.denominator for x in fr))
            ints = [int(x*q) for x in fr]
            indices[s] = ints if q<=32 and _same(scaled,np.asarray(ints)/q) else None
    geometry.update(boundary_normal_lab=normal.tolist(), axis_lab=None if axis is None else axis.tolist(),
                    angle_deg=angle, plane_hkl={s:spec["plane_"+s.lower()] for s in SIDES},
                    axis_uvw=indices, boundary_character=kind, twin_geometry=twin,
                    sigma=None if sigma is None else sigma["index"], symmetry=symmetry,
                    absolute_axis_normal_dot=dot_axis)
    return checks


def _plane_guide(candidate, normal):
    """Mid-gap guide at the interior cut; no assertion of microscopic termination."""
    import numpy as np
    sites = candidate["structure"]["sites"]
    levels = {s: [float(normal @ p["cartesian_coordinates"]) for p in sites if p["side"] == s] for s in SIDES}
    low, high = sorted(SIDES, key=lambda s: np.median(levels[s]))
    faces = [max(levels[low]),min(levels[high])]
    _require(faces[0] <= faces[1]+1e-7, "Grain heights overlap; interior plane guide unresolved")
    mid = sum(faces)/2
    center = np.sum(candidate["structure"]["lattice_vectors"],axis=0)/2
    point = center + (mid-normal@center)*normal
    return dict(plane_point_lab_angstrom=point.tolist(), plane_offset_angstrom=mid,
                facing_layer_offsets_angstrom=faces, side_order_low_to_high=[low,high],
                plane_point_convention="cell center projected onto midpoint of facing interior layers; periodic partner distinct")


def _match(candidate, rot, rows, normal):
    """Fit independent side maps from actual parent-image/emitted coordinates."""
    import numpy as np
    from interface_strain import (project_interface_net, calculate_natural_mismatch,
                                  calculate_applied_strain, calculate_residual_mismatch)
    cell = _array(candidate["structure"]["lattice_vectors"], (3,3))[:2]
    ex = _unit(cell[0])
    ey = np.cross(normal,ex)
    frame = dict(origin_angstrom=[0,0,0], ex=ex.tolist(), ey=ey.tolist(), normal=normal.tolist())
    observed_cell = np.array(project_interface_net(cell,frame=frame))
    before, after, receipts = {}, {}, {}
    tol = candidate["source"]["parameters"]["lineage_tolerance_angstrom"]
    _require(0 < tol <= 1e-3, "Unqualified fitting tolerance")
    actual_sites = {site["derived_atom_id"]:site for site in candidate["structure"]["sites"]}
    _require(len(actual_sites)==len(candidate["structure"]["sites"]), "Duplicate emitted site identity")
    for s in SIDES:
        transform = candidate["transformation_"+s.lower()]
        h = np.asarray(transform["supercell_matrix"])
        _require(h.shape == (3,3) and h.dtype.kind in "iu", "Expected integer CSL supercell")
        unstrained = (h[:2] @ rows[s]) @ rot[s].T
        before[s] = np.array(project_interface_net(unstrained,frame=frame))
        lineages = [p for p in candidate["atom_lineage"] if p["side"]==s]
        if any(p["mapping_status"] != "resolved" for p in lineages):
            return _check(UNKNOWN, reason="Unresolved lattice-fit atom identities", side=s)
        pre = np.asarray([rot[s] @ p["original_coordinates"]["cartesian"] for p in lineages])
        emitted = [actual_sites[p["derived_atom_id"]] for p in lineages]
        _require(all(site["side"]==s and _same(site["cartesian_coordinates"],p["final_coordinates"]["cartesian"])
                     for site,p in zip(emitted,lineages)), "Emitted atom identities or coordinates disagree with lineage")
        post = np.asarray([site["cartesian_coordinates"] for site in emitted])
        x,y = pre-pre.mean(axis=0),post-post.mean(axis=0)
        fit,_,rank,_ = np.linalg.lstsq(x,y,rcond=None)
        if rank != 3:
            return _check(UNKNOWN, reason="Insufficient independent site differences for 3D fit", side=s, rank=int(rank))
        residual = float(np.linalg.norm(x@fit-y,axis=1).max())
        net = unstrained @ fit
        # Surface normal mismatch is logged before projected in-plane components.
        axes = np.array([ex,ey])
        after[s] = axes @ net.T
        error = float(np.abs(after[s]-observed_cell).max())
        tilt_error = float(np.max(np.abs(net@normal)))
        receipts[s] = dict(site_count=len(lineages), fit_rank=int(rank), parent_to_final_fit=fit.T.tolist(),
                           max_centered_atom_residual_angstrom=residual, inplane_net_error_angstrom=error,
                           out_of_plane_error_angstrom=tilt_error, unstrained_rows_angstrom=unstrained.tolist(),
                           measured_rows_angstrom=net.tolist(),
                           status="pass" if max(residual,error,tilt_error) <= 2*tol else "blocked")
    natural = calculate_natural_mismatch(before["A"],before["B"],frame=frame)
    applied = calculate_applied_strain(before["A"],before["B"],after["A"],after["B"],frame=frame)
    residual = calculate_residual_mismatch(after["A"],after["B"],frame=frame)
    return _check(_worst(*(r["status"] for r in receipts.values())), method="M3.3.2 registered 2D tensors; actual parent-image/emitted-site fit",
                  frame=frame, side_witnesses=receipts, absolute_tolerance_angstrom=2*tol,
                  natural_mismatch=natural,applied_strain=applied,residual_mismatch=residual)


def _verify_characterization(spec, candidate, path):
    """A characterized interface needs a hash-bound side-labelled bicrystal file."""
    if path is None:
        return _check(UNKNOWN, reason="Original characterization file not supplied")
    src = spec["source"]
    data = Path(path).read_bytes()
    _require(src["sha256"] == hashlib.sha256(data).hexdigest(), "Characterization file hash differs")
    record = json.loads(data)
    _require(src["method"].strip() and record["method"]==src["method"], "Missing or inconsistent characterization method")
    fields = ("grain_boundary_id","revision","grain_a_orientation","grain_b_orientation","plane_a","plane_b","interface_normal")
    _require(all(spec[k] == record[k] for k in fields), "Characterization record does not support declared geometry")
    if src.get("characterization_scope")=="indexed_geometry":
        _require(candidate is None and spec.get("atom_lineage_reference") is None and "structure" not in record,
                 "Indexed-geometry characterization has no atomistic correspondence")
        _require(src["origin"] == record["origin"] and record["origin"] in ("experimental_reported","computed"),
                 "File-backed characterization needs an identified experimental or computational origin")
        _require(record["locator"] == src["locator"] and bool(record["locator"].strip()), "Characterization locator missing")
        fields = ("interface_id","coordinate_convention","crystal_a_id","crystal_b_id","crystal_a_revision","crystal_b_revision",
                  "rotation_axis","misorientation_angle","boundary_type","boundary_translation","sigma_value","termination")
        _require(all(spec[k]==record[k] for k in fields), "Characterization fields or source crystal revisions differ")
        return _check(method=src["method"], locator=src["locator"], sha256=src["sha256"],
                      scope="identified indexed geometry in supplied file; original interpretation pending")
    _require(candidate is not None and digest(record["structure"]) == digest(candidate["structure"]),
             "Characterization and candidate refer to different side-labelled structures")
    _require(candidate["source"]["model_type"] != "synthetic", "Synthetic candidate cannot be characterized file evidence")
    return _check(method=src["method"], locator=src["locator"], sha256=src["sha256"],
                  scope="characterization record and exact structure correspondence; interpretation pending")


def _receipt(spec,candidate,report):
    report["record_binding_sha256"] = _binding(spec,candidate,report)
    return report


def build_grain_boundary(spec, candidate=None, *, source_paths=None):
    """Calculate all sixteen gates. No automatic scientific acceptance or repair.

    source_paths is an explicit map with A/B parent paths; for file_supported
    add 'characterization' for the independently characterized bicrystal JSON.
    Ideal/schematic geometry may omit the atom candidate entirely.
    """
    checks = {k:_check(UNKNOWN, reason="No atomistic or independent geometry evidence supplied") for k in CHECKS}
    geom = {}
    paths = {} if source_paths is None else source_paths
    report = dict(policy="grain-boundary-qa/1", scientific_review="pending", checks=checks, geometry=geom)
    def finish():
        report["status"] = _worst(*(v["status"] for v in checks.values()))
        return _receipt(spec,candidate,report)
    mode = spec["source"]["kind"]
    _require(mode in {"schematic","ideal_model","file_supported"}, "Unknown boundary evidence mode")
    _require(spec.get("contract_version")=="1.0" and spec.get("coordinate_convention")==CONVENTION,
             "Unexpected contract version or Cartesian convention")
    expected = {"schematic":"conceptual", "ideal_model":"ideal_geometry", "file_supported":"file_supported"}
    identifiers = ("grain_boundary_id","interface_id","revision","crystal_a_id","crystal_b_id",
                   "crystal_a_revision","crystal_b_revision")
    good_ids = all(isinstance(spec.get(k),str) and spec[k].strip() for k in identifiers)
    checks["revision_consistency"] = _check("pass" if good_ids else "blocked", keys=list(identifiers))
    source_ok = bool(spec["source"].get("locator")) and spec["evidence_status"]==expected[mode]
    checks["source_integrity"] = _check("pass" if source_ok else "blocked", kind=mode,locator=spec["source"].get("locator"))
    if mode == "schematic":
        no_atoms = (candidate is None and spec.get("atom_lineage_reference") is None
                    and not any(k in spec for k in ("atoms","sites","structure","atomic_sites","atom_lineage","parent_crystals")))
        checks["atom_identity"] = _check(UNKNOWN if no_atoms else "blocked", reason="Conceptual regions have no atomic identities")
        if spec.get("sigma_value") is not None:
            checks["sigma"] = _check(UNKNOWN, reason="Schematic label only; CSL not established")
        geom["boundary_character"] = "schematic"
        return finish()

    import numpy as np
    parents = spec.get("parent_crystals")
    if candidate is None and mode in ("ideal_model","file_supported"):
        if parents is None:
            checks["source_integrity"] = _check(UNKNOWN,reason="Parent crystal records not supplied")
        else:
            try:
                for s in SIDES:
                    parent = validate_structure(parents[s])
                    _require(digest(parent)==spec["source"]["parent_record_sha256"][s],
                             "Declared parent record digest differs")
                    if not (parent["crystal_id"] == spec["crystal_"+s.lower()+"_id"] and
                            parent["revision"] == spec["crystal_"+s.lower()+"_revision"]):
                        checks["revision_consistency"].update(status="blocked",reason="Parent ID/revision mismatch")
                    if parent["structure_type"]=="file_backed":
                        if s not in paths:
                            checks["source_integrity"]["status"] = _worst(checks["source_integrity"]["status"],UNKNOWN)
                            checks["source_integrity"]["reason"] = "Original parent file not supplied"
                        else:
                            _require(hashlib.sha256(Path(paths[s]).read_bytes()).hexdigest()==parent["source"]["sha256"],
                                     "Parent file SHA-256 differs")
            except (*ERRORS,OSError) as exc:
                checks["source_integrity"] = _check("blocked",reason=str(exc))
    if candidate is not None:
        original = candidate["qa"]
        policy = original["policy"]
        qa = validate_interface_candidate(candidate,source_paths={s:paths[s] for s in SIDES if s in paths},
                distance_tolerance=policy["distance_tolerance_angstrom"], normal_tolerance_deg=policy["normal_tolerance_deg"],
                short_contact_ratio=policy["short_contact_ratio"], advisory_contact_ratio=policy["advisory_contact_ratio"],
                max_image_shifts_per_pair=policy["max_image_shifts_per_pair"])
        report["m331"] = dict(archived_status=original["status"], recomputed_status=qa["status"],
                              checks={k:v["status"] for k,v in qa["checks"].items()}, policy=policy,
                              archived_short_contacts=original["short_contacts"], short_contacts=qa["short_contacts"])
        def inherit(key,*names):
            statuses = {n:qa["checks"][n]["status"] for n in names}
            archived = {n:original["checks"][n]["status"] for n in names}
            checks[key] = _check(_worst(*statuses.values(),*archived.values()),
                                 m331_checks=statuses, archived_checks=archived)
        inherit("atom_identity","atom_ids","atom_sources","species_occupancies")
        inherit("periodic_images","periodic_images")
        inherit("atom_deletions","deletions")
        checks["atom_deletions"].update(receipt=qa["checks"]["deletions"],logged=len(candidate["deletion_log"]))
        inherit("cross_boundary_contacts","cross_interface_distances")
        checks["cross_boundary_contacts"].update(minimum_pair=qa["checks"]["cross_interface_distances"].get("minimum_pair"),
                                                short_contacts=qa["short_contacts"],archived_count=len(original["short_contacts"]))
        if original["short_contacts"] or qa["short_contacts"]:
            checks["cross_boundary_contacts"]["status"]="blocked"
        inherit("atom_overlap","overlap")
        overlapping = qa["checks"]["overlap"]
        checks["atom_overlap"].update(minimum_pair=overlapping.get("minimum_pair"),
            screening_scope="M3.3.1 exact coincidence and parent-relative near contacts across all sites",
            finding_reasons=[dict(reason=v.get("reason",v.get("message")),distance_angstrom=v.get("distance_angstrom"))
                             for v in overlapping.get("findings",[])])
        inherit("source_integrity","sha256","coordinate_frames","cell_volume")
        if not source_ok:
            checks["source_integrity"]["status"] = "blocked"
        if spec["source"].get("candidate_sha256") != digest(candidate):
            checks["source_integrity"].update(status="blocked",reason="Candidate bytes/contents disagree with recorded digest")
        bound = spec["source"]
        if (bound.get("parent_file_evidence") != candidate["source"]["inputs"] or
                bound.get("versions") != candidate["source"]["versions"] or
                bound.get("model_type") != candidate["source"]["model_type"] or
                (mode=="ideal_model" and bound.get("locator") != candidate["candidate_id"])):
            checks["source_integrity"].update(status="blocked",reason="Source records disagree with bound candidate")
        parents = {s:candidate["crystal_"+s.lower()] for s in SIDES}
        lineage_ref = spec["atom_lineage_reference"]
        valid = (good_ids and spec["interface_id"]==candidate["interface_id"] and spec["revision"]==candidate["interface_revision"]
                 and all(spec["crystal_"+s.lower()+"_id"]==p["crystal_id"] and
                         spec["crystal_"+s.lower()+"_revision"]==p["revision"] for s,p in parents.items())
                 and isinstance(lineage_ref,dict) and lineage_ref.get("candidate_id")==candidate["candidate_id"]
                 and lineage_ref.get("atom_lineage_sha256")==digest(candidate["atom_lineage"])
                 and lineage_ref.get("output_sha256")==digest(candidate["structure"]))
        checks["revision_consistency"] = _check("pass" if valid else "blocked",candidate_id=candidate["candidate_id"])
    if mode=="file_supported":
        try:
            evidence = _verify_characterization(spec,candidate,paths.get("characterization"))
        except (*ERRORS,OSError) as exc:
            evidence = _check("blocked",reason=str(exc))
        checks["source_integrity"]["characterization"] = evidence
        checks["source_integrity"]["status"] = _worst(checks["source_integrity"]["status"],evidence["status"])
    if candidate is None and spec.get("atom_lineage_reference") is not None:
        checks["atom_identity"] = _check("blocked",reason="Atom-lineage reference is not bound to a candidate")
    try:
        rot = {s:_rotation(spec["grain_"+s.lower()+"_orientation"]) for s in SIDES}
        rows = {s:_array(spec["parent_lattice_vectors_angstrom"][s],(3,3)) for s in SIDES}
        _require(all(np.linalg.det(l)>0 for l in rows.values()),"Invalid parent cell handedness")
        checks["orientations"] = _check(matrices={s:r.tolist() for s,r in rot.items()})
        if parents is not None:
            _require(all(_same(rows[s],parents[s]["lattice_vectors"]) for s in SIDES),
                     "Declared bases differ from versioned crystal records")
        if candidate is not None:
            for s in SIDES:
                suffix = s.lower()
                _require(_same(rot[s],candidate["orientation_"+suffix]) and
                         _same(rot[s],candidate["transformation_"+suffix]["matrix"]) and
                         _same(rows[s],parents[s]["lattice_vectors"]), "Candidate and declared rigid orientations/bases differ")
            _require(qa["checks"]["orientations"]["status"]=="pass","Candidate orientation validation failed")
    except ERRORS as exc:
        checks["orientations"] = _check("blocked",reason=str(exc))
        return finish()
    try:
        checks.update(_character(geom,rot,rows,parents,candidate,spec))
        normal = _array(geom["boundary_normal_lab"],(3,))
        if candidate is not None:
            for s in SIDES:
                if spec["plane_"+s.lower()] != candidate["interface_plane_"+s.lower()]:
                    checks["boundary_planes"].update(status="blocked",reason="Provider and declaration disagree")
            output = _array(candidate["structure"]["lattice_vectors"], (3,3))
            if not _same(_unit(np.cross(*output[:2])),normal) or not _same(candidate["interface_normal"],normal):
                checks["interface_normal"].update(status="blocked",reason="Output cell does not support signed normal")
            geom.update(_plane_guide(candidate,normal))
    except ERRORS as exc:
        checks["boundary_planes"] = _check("blocked",reason=str(exc))
    try:
        t = spec["boundary_translation"]
        a,b = [_array(t["side_"+s.lower()+"_angstrom"],(3,)) for s in SIDES]
        rel = b-a
        _require(_same(rel,t["b_minus_a_angstrom"]), "Relative translation disagrees with side origins")
        receipt = dict(b_minus_a_angstrom=rel.tolist())
        if candidate is not None:
            p = candidate["source"]["parameters"]
            for s,v in zip(SIDES,(a,b)):
                _require(_same(v,candidate["transformation_"+s.lower()]["translation_angstrom"]),
                         "Translations disagree with candidate affine map")
            uv = _array(t["added_shift_A_fractional_ab"],(2,))
            net = np.asarray(candidate["structure"]["lattice_vectors"])[:2]
            whole_c = np.asarray(candidate["structure"]["lattice_vectors"])[2]
            _require(_same(uv,p["ab_shift"]) and _same(uv@net,t["added_shift_A_cartesian_angstrom"]),
                     "Provider in-plane shift components disagree")
            # This explicit convention belongs to the M3.3.1 no-vacuum top/bottom constructor.
            top_from_cut = .5 * whole_c * (1 + p["pymatgen_c_adjust_fraction_of_half_c"])
            _require(_same(a-b,top_from_cut+uv@net), "Relative placement fails provider construction replay")
            _require(qa["checks"]["displacements"]["status"]=="pass" and qa["checks"]["transformations"]["status"]=="pass",
                     "Candidate displacement/affine history failed")
            receipt.update(added_shift_A_fractional_ab=uv.tolist(), added_shift_A_cartesian_angstrom=(uv@net).tolist(),
                           cut_and_edge_alignment_angstrom=top_from_cut.tolist())
        checks["boundary_translation"] = _check(**receipt)
        geom["translation_b_minus_a_angstrom"] = rel.tolist()
    except ERRORS as exc:
        if candidate is None and spec["boundary_translation"] is None:
            checks["boundary_translation"] = _check(UNKNOWN,reason="Microscopic translation not supplied")
        else:
            checks["boundary_translation"] = _check("blocked",reason=str(exc))
    termination = spec["termination"]
    if candidate is not None and termination != candidate["termination"]:
        checks["termination"] = _check("blocked",reason="Termination changed from traced provider selection")
    elif isinstance(termination,dict) and termination.get("selection"):
        verified_source = (mode=="file_supported" and checks["source_integrity"]["status"]=="pass"
                           and spec["source"].get("characterization_scope")=="indexed_geometry")
        unresolved = termination.get("chemical_termination") in (None,"unknown") or not verified_source
        checks["termination"] = _check(UNKNOWN if unresolved else "pass",selection=termination["selection"],
                        chemical_termination=termination.get("chemical_termination"), scope="geometric cut, chemical identity separate")
    if candidate is not None and "boundary_normal_lab" in geom:
        try:
            checks["lattice_matching"] = _match(candidate,rot,rows,np.asarray(geom["boundary_normal_lab"]))
        except (*ERRORS,np.linalg.LinAlgError) as exc:
            checks["lattice_matching"] = _check("blocked",reason=str(exc))
    return finish()
