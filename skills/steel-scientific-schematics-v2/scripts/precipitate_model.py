"""PrecipitateSpec v1. An envelope, a parent-site projection and an atomistic selection are distinct records."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import math
from pathlib import Path
import re

from crystal_structure import cross, dot, scalar, validate_structure, vector
from interface_adapter import digest
from interface_candidate_qa import SEVERITY, validate_interface_candidate
from phase_orientation import IDENTITY, evaluate_orientation_relationship, rotation

MORPHOLOGIES = ("spherical", "ellipsoidal", "plate", "lath", "prism", "faceted", "custom")
MODES = ("morphology_envelope", "structure_projection", "atomistic")
UNITS = {"angstrom": 1, "nm": 10, "um": 10000}
EVIDENCE = {"synthetic_fixture": "synthetic_fixture", "ideal_definition": "defined_model",
            "conceptual_design": "schematic", "experimental_reported": "reported",
            "computed": "computed", "unverified": "unverified"}
REQUIRED = set("""contract_version precipitate_id precipitate_revision phase_id crystal_id crystal_revision
matrix_crystal_id matrix_revision structure_type crystal_structure_reference matrix_crystal_reference
morphology morphology_parameters dimensions orientation_matrix orientation_relationship
interface_reference lattice_mismatch_reference atomic_sites_reference atom_lineage_reference
source evidence_status revision geometry_mode atom_selection""".split())
ERRORS = (ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError)


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _record(parent):
    return parent.get("record", parent) if parent is not None else None


def _ref(parent):
    if parent is not None:
        return dict(id=parent["crystal_id"], revision=parent["revision"], sha256=digest(parent))


def _valid_ref(ref):
    _require(isinstance(ref, dict) and _text(ref["id"]) and _text(ref["revision"])
             and re.fullmatch("[0-9a-f]{64}", ref["sha256"]), "Expected an id, revision and SHA-256 resource reference")


def _dimensions(shape, dimensions):
    _require(shape in MORPHOLOGIES and dimensions["unit"] in UNITS, "Unknown morphology or physical unit")
    factor = UNITS[dimensions["unit"]]
    lengths = [scalar(scalar(dimensions[k]) * factor) for k in ("length", "width", "thickness")]
    length, width, thickness = lengths
    _require(length >= width >= thickness > 0, "Full dimensions must obey length >= width >= thickness > 0")
    if shape == "spherical":
        _require(math.isclose(length, thickness, rel_tol=1e-10), "Sphere diameters must agree")
    if shape == "plate":
        _require(width > thickness, "A plate must be thinner than its in-plane width")
    if shape == "lath":
        _require(length > width > thickness, "A lath needs a distinct long axis, width and thickness")
    return lengths


def _prism(lengths, n, source):
    # Counterclockwise positive-z polygon; two consistently oriented caps and n lateral faces.
    length, width, thickness = lengths
    if n == 4:
        ring = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    else:
        ring = [(math.cos(2 * math.pi * k / n), math.sin(2 * math.pi * k / n)) for k in range(n)]
    y_max = max(y for x, y in ring)
    verts = [[x * length / 2, y / y_max * width / 2, z * thickness / 2]
             for z in (-1, 1) for x, y in ring]
    faces = [list(reversed(range(n))), list(range(n, 2 * n))]
    faces += [[k, (k + 1) % n, (k + 1) % n + n, k + n] for k in range(n)]
    return dict(kind="polyhedron", source=source, vertices_angstrom=verts, faces=faces)


def _boundary(shape, lengths, source):
    if shape in ("spherical", "ellipsoidal", "plate"):
        return dict(kind="elliptic_cylinder" if shape == "plate" else "ellipsoid", source=source)
    if shape in ("lath", "prism"):
        return _prism(lengths, 4 if shape == "lath" else 6, source)
    raise ValueError("Faceted and custom envelopes require an explicitly sourced polyhedral boundary")


def _sub(p, q):
    return [x - y for x, y in zip(p, q)]


def _mesh(boundary, lengths):
    verts = [vector(p) for p in boundary["vertices_angstrom"]]
    faces = boundary["faces"]
    _require(len(verts) >= 4 and len(set(verts)) == len(verts) and len(faces) >= 4,
             "A closed polyhedron needs distinct finite vertices and faces")
    for axis, extent in enumerate(lengths):
        coord = [p[axis] for p in verts]
        _require(all(math.isclose(u, v, rel_tol=1e-8) for u, v in
                     zip([min(coord), max(coord)], [-extent / 2, extent / 2])),
                 "Envelope bounds disagree with centred local full dimensions")
    # Normalize by the three full extents to keep geometric tolerances scale-independent.
    v = [[x / extent for x, extent in zip(p, lengths)] for p in verts]
    edges = Counter()
    for face in faces:
        _require(isinstance(face, (list, tuple)) and len(face) >= 3 and len(set(face)) == len(face)
                 and all(type(k) is int and 0 <= k < len(v) for k in face), "Invalid face vertex indices")
        polygon = [v[k] for k in face]
        base = polygon[0]
        area_normal = cross(_sub(polygon[1], base), _sub(polygon[2], base))
        norm = math.hypot(*area_normal)
        _require(norm > 1e-12, "Face begins with collinear points")
        normal = [x / norm for x in area_normal]
        _require(all(abs(dot(normal, _sub(p, base))) < 1e-8 for p in polygon), "Nonplanar facet")
        heights = [dot(normal, _sub(p, base)) for p in v]
        _require(max(heights) < 1e-8 and min(heights) < -1e-8, "Require outward-oriented convex 3D envelope")
        for a, b in zip(face, face[1:] + face[:1]):
            edge = _sub(v[b], v[a])
            _require(all(dot(normal, cross(edge, _sub(p, v[a]))) >= -1e-9 for p in polygon),
                     "Facets must have a simple convex cyclic vertex order")
            edges[(a, b)] += 1
    _require(all(n == edges[(b, a)] == 1 for (a, b), n in edges.items()), "Mesh edges must join two opposite faces")
    _require({a for a, _ in edges} == set(range(len(v))) and len(v) - len(edges) // 2 + len(faces) == 2,
             "Mesh must be a closed, connected convex surface with every vertex used")


def _shape(spec):
    shape = spec["morphology"]
    lengths = _dimensions(shape, spec["dimensions"])
    params = spec["morphology_parameters"]
    _require(lengths == params["dimensions_angstrom"], "Normalized dimensions disagree with input and unit")
    rot = rotation(params["shape_rotation"])
    _require(vector(params["long_axis_matrix_cartesian"]) == tuple(row[0] for row in rot),
             "Envelope axis and orientation disagree")
    boundary = params["boundary"]
    expected = "ellipsoid" if shape in ("spherical", "ellipsoidal") else (
        "elliptic_cylinder" if shape == "plate" else "polyhedron")
    _require(boundary["kind"] == expected and _text(boundary["source"]), "Missing or incompatible envelope definition")
    if expected == "polyhedron":
        _mesh(boundary, lengths)
        if shape in ("prism", "lath"):
            # The cap on each z plane must be the same polygon, with paired vertical edges.
            vertices = boundary["vertices_angstrom"]
            bottom = {(x, y) for x, y, z in vertices if math.isclose(z, -lengths[2] / 2, rel_tol=1e-8)}
            top = {(x, y) for x, y, z in vertices if math.isclose(z, lengths[2] / 2, rel_tol=1e-8)}
            _require(bottom == top and len(bottom) * 2 == len(vertices), "Prism requires translated parallel caps")
            if shape == "lath":
                _require(bottom == {(a * lengths[0] / 2, b * lengths[1] / 2)
                                    for a in (-1, 1) for b in (-1, 1)}, "Lath uses its declared rectangular section")
    else:
        _require(set(boundary) == {"kind", "source"}, "Analytic envelopes cannot carry alternate geometry")
    return dict(status="pass", dimensions_angstrom=lengths, representation=expected,
                length_axis_unique=lengths[0] > lengths[1])


def _candidate_refs(candidate, side, precipitate, matrix, selection=None):
    _require(side in ("A", "B"), "Candidate side must be A or B")
    other = "B" if side == "A" else "A"
    for label, crystal in ((side, precipitate), (other, matrix)):
        _require(_ref(candidate["crystal_" + label.lower()]) == _ref(crystal), "Candidate binds a different parent")
    _require(digest(candidate["structure"]) == candidate["output_sha256"], "Candidate coordinates or output hash changed")
    base = dict(id=candidate["candidate_id"], revision=candidate["interface_revision"], sha256=digest(candidate), side=side)
    sites = {s["derived_atom_id"]: s for s in candidate["structure"]["sites"] if s["side"] == side}
    _require(isinstance(selection, (list, tuple)), "Supply explicitly selected candidate site IDs")
    selected = sorted(selection)
    _require(selected and len(set(selected)) == len(selected) and set(selected) <= sites.keys(), "Unknown or duplicate selected sites")
    by_id = {s["derived_atom_id"]: s for s in candidate["atom_lineage"] if s["side"] == side}
    lineage = [by_id[k] for k in selected]
    _require(all(s["mapping_status"] == "resolved" and _text(s["atom_lineage_id"]) for s in lineage),
             "Selected atoms need uniquely resolved original identities")
    return dict(base, site_ids=selected), dict(base, lineage_ids=[s["atom_lineage_id"] for s in lineage])


def _identities(spec):
    _require(REQUIRED <= spec.keys() and spec["contract_version"] == "1.0", "Missing PrecipitateSpec field or version")
    _require(all(_text(spec[k]) for k in ("precipitate_id", "phase_id", "revision"))
             and spec["revision"] == spec["precipitate_revision"], "Invalid identity or inconsistent revision")
    source = spec["source"]
    _require(_text(source["locator"]) and EVIDENCE[source["origin"]] == spec["evidence_status"], "Invalid provenance or evidence")
    _require(spec["structure_type"] in ("conceptual", "file_backed", "ideal") and spec["geometry_mode"] in MODES,
             "Unknown geometry or crystal evidence type")
    for key, id_key, rev_key in (("crystal_structure_reference", "crystal_id", "crystal_revision"),
                                 ("matrix_crystal_reference", "matrix_crystal_id", "matrix_revision")):
        ref = spec[key]
        if ref is not None:
            _valid_ref(ref)
        _require((spec[id_key], spec[rev_key]) == ((ref["id"], ref["revision"]) if ref else (None, None)),
                 "Crystal identity or revision disagrees with reference")
    if spec["orientation_matrix"] is not None:
        rotation(spec["orientation_matrix"])
    for key in ("interface_reference", "lattice_mismatch_reference"):
        if spec[key] is not None:
            _valid_ref(spec[key])
    return dict(status="pass")


def _parents(spec, matrix, precipitate, source_paths):
    pending = []
    file_bytes = {}
    for label, crystal, key in (("matrix", matrix, "matrix_crystal_reference"),
                                ("precipitate", precipitate, "crystal_structure_reference")):
        ref = spec[key]
        if crystal is None:
            if ref is not None:
                pending.append(label)
            elif label == "precipitate":
                _require(spec["structure_type"] == "conceptual", "Unsupported crystal type without source")
            continue
        validate_structure(crystal)
        _require(_ref(crystal) == ref, f"{label} crystal ID, revision or digest disagrees")
        if crystal["structure_type"] == "file_backed":
            file_bytes[label] = "not_supplied"
            if source_paths is not None and label in source_paths:
                try:
                    observed = sha256(Path(source_paths[label]).read_bytes()).hexdigest()
                except OSError:
                    pending.append(label + " input bytes")
                    file_bytes[label] = "unavailable"
                else:
                    _require(observed == crystal["source"]["sha256"], f"{label} source byte digest disagrees")
                    file_bytes[label] = observed
        if label == "precipitate":
            _require(spec["structure_type"] == crystal["structure_type"], "Crystal evidence classification changed")
    return dict(status="requires_confirmation" if pending else "pass", unavailable_records=pending,
                source_file_bytes=file_bytes, scope="normalized record digests and optionally supplied original file bytes")


def _geometry(spec, matrix, precipitate, candidate, source_paths):
    mode = spec["geometry_mode"]
    sites, lineages = spec["atomic_sites_reference"], spec["atom_lineage_reference"]
    if mode == "morphology_envelope":
        _require(sites is None and lineages is None and spec["atom_selection"] is None,
                 "A morphology envelope must not imply atom positions")
        return dict(status="pass", site_count=0)
    _require(spec["structure_type"] in ("file_backed", "ideal") and spec["crystal_structure_reference"] is not None,
             "Atom-resolved geometry needs an explicit sourced crystal structure")
    if mode == "structure_projection":
        _require(lineages is None and spec["atom_selection"] is None, "Direct parent sites use their original IDs")
        _valid_ref(sites)
        _require({k: sites[k] for k in ("id", "revision", "sha256")} == spec["crystal_structure_reference"],
                 "Projected site source disagrees with crystal reference")
        if precipitate is None:
            return dict(status="requires_confirmation", reason="Parent sites unavailable")
        if spec["source"]["origin"] == "experimental_reported":
            _require(precipitate["structure_type"] == "file_backed" and
                     precipitate["source"]["origin"] == "experimental_reported",
                     "Measured-site claims require an experimentally reported source structure")
        expected = sorted(s["atom_id"] for s in precipitate["atomic_sites"])
        _require(sites["site_ids"] == expected, "Projection IDs disagree with parent sites")
        return dict(status="pass", site_count=len(expected), scope="projection of the referenced parent cell")
    for r in (sites, lineages):
        _valid_ref(r)
    selection = spec["atom_selection"]
    provenance = selection["source"]
    _require(selection["envelope_association"] == "unverified" and
             provenance["origin"] in ("synthetic_fixture", "ideal_definition", "experimental_reported", "computed")
             and _text(provenance["locator"]) and _text(provenance["method"]), "A sourced domain selection is required")
    _require(sites["side"] in ("A", "B") and all(sites[k] == lineages[k] for k in ("id", "revision", "sha256", "side")),
             "Sites and lineage must identify the same candidate revision and side")
    if candidate is None or matrix is None or precipitate is None:
        return dict(status="requires_confirmation", reason="Atomistic candidate and both parent records required")
    _require(candidate["source"]["model_type"] != "synthetic" or
             (spec["source"]["origin"] in ("synthetic_fixture", "ideal_definition", "conceptual_design")
              and provenance["origin"] in ("synthetic_fixture", "ideal_definition")),
             "A synthetic candidate cannot establish a measured atomistic precipitate")
    _require(provenance["origin"] != "experimental_reported" and spec["source"]["origin"] != "experimental_reported",
             "An interface generator's constructed coordinates cannot be characterized as measured precipitate atoms")
    expected = _candidate_refs(candidate, sites["side"], precipitate, matrix, sites["site_ids"])
    _require((sites, lineages) == expected, "Site/lineage resource identity, selected IDs or digest disagrees")
    input_paths = None
    if source_paths is not None:
        labels = {sites["side"]: "precipitate", ("A" if sites["side"] == "B" else "B"): "matrix"}
        input_paths = {side: source_paths[label] for side, label in labels.items() if label in source_paths}
    qa = validate_interface_candidate(candidate, source_paths=input_paths)
    return dict(status=qa["status"], site_count=len(sites["site_ids"]),
                candidate_checks={k: v["status"] for k, v in qa["checks"].items()},
                scope="explicitly selected source coordinates; their association with a morphology is subject to review")


def validate_precipitate(spec, *, matrix=None, precipitate=None, candidate=None, resources=None, source_paths=None):
    """Independently recalculate QA. Optional resources resolve linked interface/mismatch descriptors by digest."""
    matrix, precipitate = _record(matrix), _record(precipitate)
    checks = {}
    def evaluate(key, action):
        try:
            checks[key] = action()
        except ERRORS as exc:
            checks[key] = dict(status="blocked", reason=str(exc))
    def linked():
        unavailable = []
        for key in ("interface_reference", "lattice_mismatch_reference"):
            ref = spec[key]
            if ref is None:
                continue
            _valid_ref(ref)
            if resources is None or ref["id"] not in resources:
                unavailable.append(key)
            else:
                resource = resources[ref["id"]]
                _require((resource["id"], resource["revision"], digest(resource["data"])) ==
                         (ref["id"], ref["revision"], ref["sha256"]), "Linked descriptor revision or digest changed")
        return dict(status="requires_confirmation" if unavailable else "pass", unresolved=unavailable)
    evaluate("identity_and_source", lambda: _identities(spec))
    evaluate("morphology", lambda: _shape(spec))
    evaluate("parent_structure", lambda: _parents(spec, matrix, precipitate, source_paths))
    evaluate("orientation_relationship", lambda: evaluate_orientation_relationship(
        spec["orientation_relationship"], matrix, precipitate, spec["orientation_matrix"]))
    evaluate("geometry_and_lineage", lambda: _geometry(spec, matrix, precipitate, candidate, source_paths))
    evaluate("linked_references", linked)
    if "qa" in spec:
        evaluate("archived_binding", lambda: dict(status="pass") if verify_precipitate_binding(spec) else {})
    return dict(status=max((item["status"] for item in checks.values()), key=SEVERITY.__getitem__),
                checks=checks, scientific_acceptance="pending")


def _binding(spec, report):
    return digest(dict(specification={k: v for k, v in spec.items() if k != "qa"},
                       report={k: v for k, v in report.items() if k != "record_binding_sha256"}))


def verify_precipitate_binding(spec):
    qa = spec["qa"]
    _require(qa["record_binding_sha256"] == _binding(spec, qa), "Precipitate specification or QA changed after binding")
    return True


def build_precipitate(*, precipitate_id, revision, phase_id, matrix, precipitate, morphology, dimensions, source,
                      shape_rotation=None, orientation_matrix=None, orientation_relationship=None, boundary=None,
                      geometry_mode="morphology_envelope", interface_reference=None, lattice_mismatch_reference=None,
                      candidate=None, candidate_side="B", site_ids=None, selection_source=None, resources=None,
                      source_paths=None):
    """Build a JSON record. Absent orientations stay unknown. Envelopes never generate crystal atoms."""
    matrix, precipitate = _record(matrix), _record(precipitate)
    lengths = _dimensions(morphology, dimensions)
    frame = rotation(IDENTITY if shape_rotation is None else shape_rotation)
    envelope = _boundary(morphology, lengths, source["locator"]) if boundary is None else deepcopy(boundary)
    params = dict(shape_rotation=frame, long_axis_matrix_cartesian=[row[0] for row in frame],
                  dimensions_angstrom=lengths, boundary=envelope)
    sites, lineages = None, None
    selection = None
    if (site_ids is not None or selection_source is not None) and geometry_mode != "atomistic":
        raise ValueError("An explicit candidate-site selection is only valid in atomistic mode")
    if geometry_mode == "structure_projection":
        _require(precipitate is not None, "Projection requires a referenced structure")
        sites = dict(_ref(precipitate), site_ids=sorted(s["atom_id"] for s in precipitate["atomic_sites"]))
    if geometry_mode == "atomistic":
        _require(candidate is not None, "Atomistic geometry requires sourced coordinates and lineage")
        _require(isinstance(selection_source, dict), "Atomistic domain membership needs explicit selection provenance")
        selection = dict(source=selection_source, envelope_association="unverified")
        sites, lineages = _candidate_refs(candidate, candidate_side, precipitate, matrix, site_ids)
    spec = deepcopy(dict(contract_version="1.0", precipitate_id=precipitate_id, precipitate_revision=revision,
                revision=revision, phase_id=phase_id, crystal_id=precipitate["crystal_id"] if precipitate else None,
                crystal_revision=precipitate["revision"] if precipitate else None,
                matrix_crystal_id=matrix["crystal_id"] if matrix else None, matrix_revision=matrix["revision"] if matrix else None,
                structure_type=precipitate["structure_type"] if precipitate else "conceptual",
                crystal_structure_reference=_ref(precipitate), matrix_crystal_reference=_ref(matrix), morphology=morphology,
                morphology_parameters=params, dimensions=dimensions, orientation_matrix=orientation_matrix,
                orientation_relationship=orientation_relationship, interface_reference=interface_reference,
                lattice_mismatch_reference=lattice_mismatch_reference, atomic_sites_reference=sites,
                atom_lineage_reference=lineages, atom_selection=selection, source=source,
                evidence_status=EVIDENCE[source["origin"]], geometry_mode=geometry_mode))
    report = validate_precipitate(spec, matrix=matrix, precipitate=precipitate, candidate=candidate, resources=resources,
                                  source_paths=source_paths)
    if report["status"] == "blocked":
        raise ValueError({k: v for k, v in report["checks"].items() if v["status"] == "blocked"})
    report["record_binding_sha256"] = _binding(spec, report)
    spec["qa"] = report
    return spec
