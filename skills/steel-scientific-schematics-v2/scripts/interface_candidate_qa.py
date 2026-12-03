"""Read-only structural checks for normalized interface and grain-boundary candidates.

Lattice vectors are *rows*. Affine matrices are active maps of Cartesian column
vectors. Distances and numerical residuals are in angstrom. No atom is repaired,
removed, wrapped in place, or assigned to a parent by this module.
"""
import hashlib
import itertools
import json
import math
from pathlib import Path
import re

from crystal_structure import ELEMENTS, cartesian, cross, dot, scalar, unit, validate_structure, vector


CHECK_NAMES = (
    "atom_ids", "periodic_images", "atom_sources", "species_occupancies",
    "deletions", "displacements", "orientations", "interface_normal",
    "coordinate_frames", "cross_interface_distances", "overlap", "cell_volume",
    "transformations", "sha256",
)
SEVERITY = {"pass": 0, "warning": 1, "requires_confirmation": 2, "blocked": 3}
SIDES = ("A", "B")
DATA_ERRORS = (KeyError, ValueError, TypeError, IndexError, OverflowError, AttributeError)
DEFAULT_IMAGE_BUDGET = 100000


class _ImageSearchLimit(RuntimeError):
    def __init__(self, trials, limit):
        self.evidence = dict(required_image_trials=trials, maximum_image_trials=limit)
        super().__init__("Exact image search exceeds the per-pair budget; distance not certified")


def _difference(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def _sum(a, b):
    return [x + y for x, y in zip(a, b, strict=True)]


def _det(rows):
    a, b, c = rows
    return dot(a, cross(b, c))


def _matrix(rows):
    if not isinstance(rows, (list, tuple)) or len(rows) != 3:
        raise ValueError("Expected three matrix rows")
    return [vector(row) for row in rows]


def _apply(matrix, point):
    return [dot(row, point) for row in matrix]


def _dual(rows):
    a, b, c = rows
    det = _det(rows)
    if det == 0 or not math.isfinite(det):
        raise ValueError("Non-invertible matrix")
    return [[x / det for x in v] for v in (cross(b, c), cross(c, a), cross(a, b))]


def _ints(v, size=3):
    return isinstance(v, (list, tuple)) and len(v) == size and all(type(x) is int for x in v)


class _Cell:
    def __init__(self, structure, max_image_shifts=DEFAULT_IMAGE_BUDGET):
        self.rows = _matrix(structure["lattice_vectors"])
        self.volume = _det(self.rows)
        if self.volume <= 0:
            raise ValueError("Cell must be right handed and have positive volume")
        self.dual = _dual(self.rows)
        self.recip_lengths = [math.hypot(*v) for v in self.dual]
        self.pbc = structure["pbc"]
        self.max_image_shifts = max_image_shifts
        if len(self.pbc) != 3 or any(type(p) is not bool for p in self.pbc):
            raise ValueError("Three explicit periodicity flags required")

    def cart(self, f):
        return [sum(x * row[k] for x, row in zip(f, self.rows, strict=True)) for k in range(3)]

    def nearest(self, delta, *, exclude_origin=False):
        """Shortest Cartesian length of (delta + shift) @ cell under the given PBC.

        Bounds come from |fractional_i| <= |cartesian| |dual_i|. Searching only
        the 27 images surrounding component-wise rounding fails in skew cells.
        """
        center = tuple(-round(x) if p else 0 for x, p in zip(delta, self.pbc, strict=True))
        if exclude_origin:
            initial = [tuple(int(i == j) for i in range(3)) for j, p in enumerate(self.pbc) if p]
            if not initial:
                return math.inf, None
        else:
            initial = [center]

        def length(shift):
            return math.hypot(*self.cart(_sum(delta, shift)))

        best, image = min((length(shift), shift) for shift in initial)
        ranges = []
        total = 1
        for x, dual_length, p in zip(delta, self.recip_lengths, self.pbc, strict=True):
            if not p:
                ranges.append((0,))
                continue
            radius = best * dual_length + 1e-12
            if not math.isfinite(radius):
                raise _ImageSearchLimit("unrepresentable bound", self.max_image_shifts)
            lower, upper = math.ceil(-x - radius), math.floor(-x + radius)
            total *= max(0, upper - lower + 1)
            ranges.append(range(lower, upper + 1))
        if total > self.max_image_shifts:
            raise _ImageSearchLimit(total, self.max_image_shifts)
        for shift in itertools.product(*ranges):
            if exclude_origin and shift == (0, 0, 0):
                continue
            value = length(shift)
            if (value, shift) < (best, image):
                best, image = value, shift
        return best, list(image)

    def separation(self, a, b):
        return self.nearest(_apply(self.dual, _difference(b, a)))[0]


class _Review:
    def __init__(self):
        self.checks = {name: {"status": "pass", "findings": []} for name in CHECK_NAMES}
        self.short_contacts = []

    def add(self, name, status, message, **evidence):
        check = self.checks[name]
        if SEVERITY[status] > SEVERITY[check["status"]]:
            check["status"] = status
        check["findings"].append(dict(status=status, message=message, **evidence))

    def result(self, policy):
        return dict(status=max((v["status"] for v in self.checks.values()), key=SEVERITY.get),
                    checks=self.checks, short_contacts=self.short_contacts, policy=policy)


def _species(entries):
    if not isinstance(entries, list) or not entries:
        raise ValueError("Missing site species")
    fractions = {}
    for species in entries:
        element = species["element"]
        occupancy = scalar(species["occupancy"])
        if element not in ELEMENTS or not 0 < occupancy <= 1:
            raise ValueError("Invalid element or site occupancy")
        fractions[element] = fractions.get(element, 0) + occupancy
    if sum(fractions.values()) > 1 + 1e-9:
        raise ValueError("Total occupancy exceeds one")
    return fractions


def _same_species(first, second):
    a, b = _species(first), _species(second)
    return a.keys() == b.keys() and all(abs(x - b[k]) <= 1e-9 for k, x in a.items())


def _check_hashes(candidate, parents, source_paths, review):
    source = candidate.get("source", {})
    results = review.checks["sha256"]["evidence"] = {}
    for side in SIDES:
        recorded = source.get("inputs", {}).get(side, {}).get("sha256")
        source_hash = parents.get(side, {}).get("source", {}).get("sha256")
        observed = None
        if source_paths is not None and side in source_paths:
            try:
                with Path(source_paths[side]).open("rb") as stream:
                    observed = hashlib.file_digest(stream, "sha256").hexdigest()
            except (OSError, TypeError, ValueError) as exc:
                review.add("sha256", "requires_confirmation", "Input file bytes unavailable", side=side, reason=str(exc))
        else:
            review.add("sha256", "requires_confirmation", "No local byte source supplied for this input", side=side)
        results[side] = dict(declared=recorded, parent_source=source_hash, independently_hashed_bytes=observed)
        if (not isinstance(recorded, str) or not re.fullmatch("[0-9a-f]{64}", recorded)
                or (source_hash is not None and source_hash != recorded)
                or (observed is not None and observed != recorded)):
            review.add("sha256", "blocked", "Missing or inconsistent input digest", side=side)
    data = json.dumps(candidate["structure"], sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")
    actual = hashlib.sha256(data).hexdigest()
    expected = candidate.get("output_sha256")
    results["output"] = dict(declared=expected, canonical_structure_digest=actual)
    if actual != expected:
        review.add("sha256", "blocked", "Output structure digest mismatch")


def _rotation(value, tolerance):
    rows = _matrix(value)
    if abs(_det(rows) - 1) > tolerance or any(
        abs(dot(a, b) - int(i == j)) > tolerance
        for i, a in enumerate(rows) for j, b in enumerate(rows)
    ):
        raise ValueError("Orientation must be a proper orthogonal rotation")
    return rows


def _normal_angle(first, second):
    return math.degrees(math.acos(min(1.0, abs(dot(unit(first), unit(second))))))


def _product(matrix, other):
    return [[dot(row, col) for col in zip(*other, strict=True)] for row in matrix]


def _check_polar_rotation(rotation, affine, reflection):
    """Verify R^T F H is symmetric positive definite, the right polar stretch."""
    identity = [[int(i == j) for j in range(3)] for i in range(3)]
    h = _matrix(reflection) if reflection is not None else identity
    if (any(abs(h[i][j] - h[j][i]) > 1e-7 for i in range(3) for j in range(i))
            or any(math.dist(a, b) > 1e-7 for a, b in zip(_product(h,h), identity))
            or (_det(affine) < 0) != (_det(h) < 0)):
        raise ValueError("Improper affine requires its explicit orthogonal reflection")
    stretch = _product(zip(*rotation, strict=True), _product(affine, h))
    if (any(abs(stretch[i][j] - stretch[j][i]) > 1e-6 for i in range(3) for j in range(i))
            or stretch[0][0] <= 0 or stretch[0][0]*stretch[1][1] - stretch[0][1]**2 <= 0
            or _det(stretch) <= 0):
        raise ValueError("Reported orientation is inconsistent with the proper polar rotation of its affine")


def _check_frames(candidate, parents, output_cell, tol, angle_tol, review):
    transforms = {}
    try:
        normal = vector(candidate["interface_normal"])
        if abs(math.hypot(*normal) - 1) > 1e-6:
            raise ValueError("Expected a unit Cartesian interface normal")
        error = _normal_angle(normal, cross(*output_cell.rows[:2]))
        review.checks["interface_normal"]["angle_to_output_ab_normal_deg"] = error
        if error > angle_tol:
            raise ValueError("Normal disagrees with output in-plane lattice vectors")
    except DATA_ERRORS as exc:
        normal = None
        review.add("interface_normal", "blocked", str(exc))
    for side, parent in parents.items():
        suffix = side.lower()
        transform = candidate.get("transformation_" + suffix, {})
        try:
            parent_cell = _Cell(parent)
            validate_structure(parent)
            if not all(parent_cell.pbc):
                raise ValueError("A bulk reference requires a three-dimensional periodic parent")
        except DATA_ERRORS as exc:
            review.add("coordinate_frames", "blocked", str(exc), side=side)
            continue
        r = None
        try:
            r = _rotation(candidate["orientation_" + suffix], 1e-6)
            rt = _rotation(transform["orientation"], 1e-6)
            if max(math.dist(row, other) for row, other in zip(r, rt, strict=True)) > 1e-6:
                raise ValueError("Top-level orientation disagrees with side transform")
        except DATA_ERRORS as exc:
            review.add("orientations", "blocked", str(exc), side=side)
        try:
            matrix = _matrix(transform["matrix"])
            inverse_transpose = _dual(matrix)
            if r is not None:
                try:
                    _check_polar_rotation(r, matrix, transform.get("reflection_before_proper_polar"))
                except DATA_ERRORS as exc:
                    review.add("orientations", "blocked", str(exc), side=side)
            translation = vector(transform["translation_angstrom"])
            transform_id = transform["transformation_id"]
            if not isinstance(transform_id, str) or not transform_id:
                raise ValueError("Missing side transformation ID")
            supercell = transform["supercell_matrix"]
            if supercell == "unknown" or supercell is None:
                review.add("transformations", "requires_confirmation", "Side supercell matrix unknown", side=side)
            elif (len(supercell) not in (2, 3) or any(not _ints(row, len(supercell)) for row in supercell)
                  or (len(supercell) == 3 and _det(supercell) == 0)
                  or (len(supercell) == 2 and supercell[0][0]*supercell[1][1] == supercell[0][1]*supercell[1][0])):
                raise ValueError("Invalid integer side supercell transformation")
            if "full_period_matrix" in transform:
                full = transform["full_period_matrix"]
                if (len(full) != 3 or any(not _ints(v) for v in full)
                        or full != [supercell[0], supercell[1], [2*x for x in supercell[2]]]):
                    raise ValueError("Full-period and two-grain supercell transformations disagree")
                predicted = [_apply(matrix, parent_cell.cart(v)) for v in full]
                if max(math.dist(x, y) for x, y in zip(predicted, output_cell.rows, strict=True)) > tol:
                    raise ValueError("Reconstructed full-period lattice disagrees with candidate cell")
                if not math.isclose(_det(predicted), output_cell.volume, rel_tol=1e-8, abs_tol=1e-8):
                    review.add("cell_volume", "blocked", "Reconstructed full-period volume disagrees", side=side)
            if "parent_to_expanded_slab_rows" in transform:
                coefficients = _matrix(transform["parent_to_expanded_slab_rows"])
                expanded = _matrix(transform["unstrained_expanded_slab_lattice_angstrom"])
                if max(math.dist(parent_cell.cart(v), x) for v, x in zip(coefficients, expanded)) > tol:
                    raise ValueError("Unstrained expanded slab cell disagrees with parent basis coefficients")
                if max(math.dist(_apply(matrix, v), x) for v, x in zip(expanded[:2], output_cell.rows[:2])) > tol:
                    raise ValueError("Deformed expanded slab rows disagree with candidate surface cell")
            transforms[side] = (matrix, translation, transform_id)
            plane = candidate.get("interface_plane_" + suffix)
            if plane is None or plane == "unknown":
                review.add("interface_normal", "requires_confirmation", "Parent Miller plane unknown", side=side)
            elif not _ints(plane) or not any(plane):
                review.add("interface_normal", "blocked", "Invalid parent Miller indices", side=side)
            elif normal is not None:
                parent_normal = cartesian(plane, parent_cell.dual)
                angle = _normal_angle(_apply(inverse_transpose, parent_normal), normal)
                review.checks["interface_normal"].setdefault("parent_plane_angles_deg", {})[side] = angle
                if angle > angle_tol:
                    review.add("interface_normal", "blocked", "Transformed Miller plane normal disagrees", side=side)
        except DATA_ERRORS as exc:
            review.add("transformations", "blocked", str(exc), side=side)
    return transforms


def _parent_atom(row):
    return row.get("parent_atom_id", row.get("original_atom_id"))


def _coords(block, cell, tol):
    f, c = vector(block["fractional"]), vector(block["cartesian"])
    if math.dist(cell.cart(f), c) > tol:
        raise ValueError("Fractional and Cartesian coordinate representations disagree")
    return f, c


def _check_sites(candidate, review, output_cell, tol):
    by_id = {}
    sites = candidate["structure"]["sites"]
    if not isinstance(sites, list) or not sites:
        raise ValueError("Expected a nonempty list of output sites")
    for site in sites:
        atom = site.get("derived_atom_id")
        if not isinstance(atom, str) or not atom or atom in by_id:
            review.add("atom_ids", "blocked", "Missing or duplicate derived atom ID", atom=atom)
            continue
        by_id[atom] = site
        if site.get("side") not in SIDES:
            review.add("atom_sources", "blocked", "Invalid side label", atom=atom)
        try:
            f = vector(site["fractional_coordinates"])
            c = vector(site["cartesian_coordinates"])
            if math.dist(output_cell.cart(f), c) > tol:
                raise ValueError("Output site's fractional and Cartesian coordinates disagree")
        except DATA_ERRORS as exc:
            review.add("coordinate_frames", "blocked", str(exc), atom=atom)
        try:
            _species(site["species"])
        except DATA_ERRORS as exc:
            review.add("species_occupancies", "blocked", str(exc), atom=atom)
    if {s.get("side") for s in by_id.values()} != set(SIDES):
        review.add("atom_sources", "blocked", "The two interface sides must both contain output sites")
    return by_id


def _check_lineage(candidate, parents, by_id, output_cell, transforms, tol, review):
    row_by_id, references, seen_images = {}, {}, set()
    lineage_ids, witness_claims = set(), {}
    parent_sites = {side: {s["atom_id"]: s for s in parent["atomic_sites"]} for side, parent in parents.items()}
    labels = []
    for row in candidate["atom_lineage"]:
        atom, side = row.get("derived_atom_id"), row.get("side")
        if atom not in by_id or atom in row_by_id:
            review.add("atom_sources", "blocked", "Duplicate lineage row or unknown output ID", atom=atom)
            continue
        row_by_id[atom] = row
        site = by_id[atom]
        state = row.get("mapping_status")
        labels.append(state)
        if side not in parents or side != site.get("side"):
            review.add("atom_sources", "blocked", "Inconsistent side in lineage", atom=atom)
            continue
        parent = parents[side]
        try:
            lineage_id = row.get("atom_lineage_id")
            if state == "resolved":
                if not isinstance(lineage_id, str) or not lineage_id or lineage_id in lineage_ids:
                    raise ValueError("Resolved lineage lacks a unique stable lineage ID")
                lineage_ids.add(lineage_id)
            elif lineage_id is not None or _parent_atom(row) is not None or row.get("image_shift") is not None:
                raise ValueError("Uncertain lineage also claims a resolved ID or parent image")
            if (row.get("crystal_id", row.get("parent_crystal_id")) != parent["crystal_id"]
                    or row.get("crystal_revision", row.get("parent_revision")) != parent["revision"]):
                raise ValueError("Parent crystal identity or revision missing or inconsistent")
            candidates = row["candidates"]
            if (not isinstance(candidates, list) or (state == "resolved" and len(candidates) != 1)
                    or (state == "unresolved" and candidates) or (state == "ambiguous" and not candidates)):
                raise ValueError("Witness set is inconsistent with declared mapping state")
            distinct = set()
            for witness in candidates:
                pid, shift = witness["parent_atom_id"], witness["image_shift"]
                if pid not in parent_sites[side] or not _ints(shift):
                    raise ValueError("Mapping witness has unknown parent ID or invalid image shift")
                if state == "resolved" and (pid != _parent_atom(row) or shift != row["image_shift"]):
                    raise ValueError("Resolved mapping contradicts its retained witness")
                key = (side, pid, tuple(shift))
                if key in distinct:
                    raise ValueError("Duplicate candidate witness in one mapping")
                distinct.add(key)
                witness_claims.setdefault(key, []).append((atom, state))
        except DATA_ERRORS as exc:
            review.add("atom_sources", "blocked", str(exc), atom=atom)
        if state not in ("resolved", "ambiguous", "unresolved"):
            review.add("atom_sources", "blocked", "Invalid mapping status", atom=atom)
            continue
        if state != "resolved":
            review.add("atom_sources", "requires_confirmation", "Parent identity requires review", atom=atom,
                       mapping_status=state, candidates=row.get("candidates"))
            for check in ("periodic_images", "species_occupancies", "displacements", "transformations"):
                review.add(check, "requires_confirmation", "Parent image or operation cannot be fully checked", atom=atom)
            continue
        try:
            origin = _parent_atom(row)
            source = parent_sites[side][origin]
            shift = row["image_shift"]
            if not _ints(shift) or any(v and not p for v, p in zip(shift, parent["pbc"], strict=True)):
                raise ValueError("Invalid parent image shift")
            key = (side, origin, tuple(shift))
            if key in seen_images:
                review.add("periodic_images", "blocked", "Repeated parent site and image on the same side",
                           side=side, parent_atom_id=origin, image_shift=shift)
            seen_images.add(key)
            references[atom] = key
        except DATA_ERRORS as exc:
            review.add("atom_sources", "blocked", str(exc), atom=atom)
            continue
        try:
            if not (_same_species(row["original_species"], source["species"])
                    and _same_species(row["final_species"], site["species"])
                    and _same_species(source["species"], site["species"])):
                raise ValueError("Elements or site occupancies disagree with the mapped parent")
            for prefix in ("original", "final"):
                amounts = [entry["occupancy"] for entry in row[prefix + "_species"]]
                explicit = row[prefix + "_occupancy"]
                if len(explicit) != len(amounts) or any(abs(scalar(x)-y) > 1e-9 for x, y in zip(explicit, amounts)):
                    raise ValueError("Occupancy list contradicts species occupancies")
        except DATA_ERRORS as exc:
            review.add("species_occupancies", "blocked", str(exc), atom=atom)
        try:
            cell = _Cell(parent)
            _, original = _coords(row["original_coordinates"], cell, tol)
            _, final = _coords(row["final_coordinates"], output_cell, tol)
            imaged = cell.cart(_sum(source["fractional_coordinates"], shift))
            if math.dist(original, imaged) > tol or output_cell.separation(final, site["cartesian_coordinates"]) > tol:
                raise ValueError("Lineage coordinate inconsistent with source image or output")
            matrix, t, tid = transforms[side]
            if (row.get("transformation_id") != tid
                    or output_cell.separation(_sum(_apply(matrix, imaged), t), final) > tol):
                raise ValueError("Side affine map does not reproduce the derived atom")
        except _ImageSearchLimit as exc:
            review.add("transformations", "requires_confirmation", str(exc), atom=atom, **exc.evidence)
        except DATA_ERRORS as exc:
            review.add("transformations", "blocked", str(exc), atom=atom)
    for atom in sorted(by_id.keys() - row_by_id.keys()):
        review.add("atom_sources", "blocked", "Output atom lacks a lineage record", atom=atom)
    for (side, pid, shift), owners in witness_claims.items():
        if len(owners) > 1 and any(state == "resolved" for _, state in owners):
            review.add("periodic_images", "blocked", "Conflicting claims to a resolved parent image",
                       side=side, parent_atom_id=pid, image_shift=list(shift), claimants=[a for a, _ in owners])
    expected = ("ambiguous" if "ambiguous" in labels else "unresolved"
                if "unresolved" in labels or len(row_by_id) != len(by_id) else "resolved")
    if candidate.get("mapping_status") != expected:
        review.add("atom_sources", "blocked", "Aggregate mapping status inconsistent with lineage", expected=expected)
    return row_by_id, references, parent_sites


def _check_logs(candidate, parents, parent_sites, by_id, rows, references, cell, tol, review):
    deleted, existing = set(), set(references.values())
    deletions = candidate.get("deletion_log")
    if not isinstance(deletions, list):
        review.add("deletions", "blocked", "Deletion log is missing or malformed")
    else:
        for entry in deletions:
            try:
                side, origin, shift = entry["side"], _parent_atom(entry), entry["image_shift"]
                if (origin not in parent_sites[side] or not _ints(shift)
                        or any(x and not p for x, p in zip(shift, parents[side]["pbc"], strict=True))
                        or not str(entry.get("reason") or "").strip()):
                    raise ValueError("Deletion lacks an identifiable original site, image or reason")
                key = (side, origin, tuple(shift))
                if key in deleted or key in existing:
                    raise ValueError("Deleted parent image duplicated or still present in output")
                deleted.add(key)
            except DATA_ERRORS as exc:
                review.add("deletions", "blocked", str(exc), entry=entry)
        inventory = candidate.get("pre_deletion_inventory")
        if inventory is not None:
            try:
                keys = set()
                for entry in inventory:
                    side, origin, shift = entry["side"], _parent_atom(entry), entry["image_shift"]
                    if origin not in parent_sites[side] or not _ints(shift):
                        raise ValueError("Invalid pre-deletion inventory item")
                    keys.add((side, origin, tuple(shift)))
                if (len(keys) != len(inventory) or not (existing | deleted) <= keys
                        or len(inventory) != len(by_id) + len(deleted)):
                    raise ValueError("Recorded deletions and surviving images do not reconcile to original inventory")
                if len(existing) != len(by_id):
                    review.add("deletions", "requires_confirmation", "Unresolved parent images prevent full reconciliation")
            except DATA_ERRORS as exc:
                review.add("deletions", "blocked", str(exc))
        count_evidence = {}
        params = candidate.get("source", {}).get("parameters", {})
        match_counts = params.get("match", {}).get("atom_counts", {})
        for side, provider_side in (("A", "substrate"), ("B", "film")):
            transform = candidate.get("transformation_" + side.lower(), {})
            expected = None
            if "full_period_matrix" in transform:
                expected = abs(_det(_matrix(transform["supercell_matrix"]))) * len(parent_sites[side])
            elif type(match_counts.get(provider_side)) is int:
                expected = match_counts[provider_side]
            if expected is not None:
                measured = sum(site.get("side") == side for site in by_id.values())
                removed = sum(key[0] == side for key in deleted)
                count_evidence[side] = dict(expected_before_deletions=expected, observed=measured, removed=removed)
                if expected != measured + removed:
                    review.add("deletions", "blocked", "Output site count and removals disagree with side inventory",
                               side=side, **count_evidence[side])
        if inventory is None and (deletions or len(count_evidence) != 2):
            review.add("deletions", "requires_confirmation", "Deletion completeness lacks a sufficient baseline")
        review.checks["deletions"].update(
            logged=len(deletions), inventory_reconciled=inventory is not None and review.checks["deletions"]["status"] == "pass",
            side_counts=count_evidence,
            scope=("pre-deletion inventory" if inventory is not None else "reported removals and surviving mapped images"),
        )
    log = candidate.get("displacement_log")
    if not isinstance(log, list):
        review.add("displacements", "blocked", "Displacement log is missing or malformed")
        return
    moved = set()
    for entry in log:
        atom = entry.get("derived_atom_id")
        try:
            if atom in moved or atom not in rows:
                raise ValueError("Duplicate displacement record or unknown derived atom")
            moved.add(atom)
            row = rows[atom]
            if row.get("mapping_status") != "resolved":
                review.add("displacements", "requires_confirmation", "Displacement has unresolved source", atom=atom)
                continue
            parent_cell = _Cell(parents[row["side"]])
            _, start = _coords(entry["from_coordinates"], parent_cell, tol)
            _, end = _coords(entry["to_coordinates"], cell, tol)
            delta = vector(entry["delta_cartesian_angstrom"])
            if (entry.get("transformation_id") != row.get("transformation_id")
                    or math.dist(start, vector(row["original_coordinates"]["cartesian"])) > tol
                    or cell.separation(end, by_id[atom]["cartesian_coordinates"]) > tol
                    or math.dist(_difference(end, start), delta) > tol):
                raise ValueError("Displacement operation disagrees with its coordinates or affine transform ID")
        except _ImageSearchLimit as exc:
            review.add("displacements", "requires_confirmation", str(exc), atom=atom, **exc.evidence)
        except DATA_ERRORS as exc:
            review.add("displacements", "blocked", str(exc), atom=atom)
    for atom, row in rows.items():
        if atom in moved or row.get("mapping_status") != "resolved":
            continue
        try:
            start = vector(row["original_coordinates"]["cartesian"])
            end = vector(row["final_coordinates"]["cartesian"])
            if math.dist(start, end) > tol:
                raise ValueError("Moved atom lacks a displacement record")
        except DATA_ERRORS as exc:
            review.add("displacements", "blocked", str(exc), atom=atom)
    review.checks["displacements"]["logged"] = len(log)


def _reference_neighbors(parents, tol, review, max_image_shifts):
    """Local minimum per (parent, site, occupied element in neighbouring site)."""
    local = {}
    for side, parent in parents.items():
        cell = _Cell(parent, max_image_shifts)
        sites = parent["atomic_sites"]
        for i, site in enumerate(sites):
            pos = vector(site["fractional_coordinates"])
            for j in range(i, len(sites)):
                other = sites[j]
                try:
                    dist, image = cell.nearest(_difference(vector(other["fractional_coordinates"]), pos),
                                               exclude_origin=i == j)
                except _ImageSearchLimit as exc:
                    exc.evidence.update(cell="parent", side=side, parent_atom_ids=[site["atom_id"], other["atom_id"]])
                    raise
                if not math.isfinite(dist):
                    continue
                if dist <= tol:
                    review.add("overlap", "blocked", "Overlapping parent reference sites", side=side,
                               parent_atom_ids=[site["atom_id"], other["atom_id"]], pair_pbc_shift=image)
                    continue
                orientations = [(site, other, image)]
                if i != j:
                    orientations.append((other, site, [-x for x in image]))
                for central, neighbor, shift in orientations:
                    for element in _species(neighbor["species"]):
                        key = (side, central["atom_id"], element)
                        if key not in local or dist < local[key]["distance_angstrom"]:
                            local[key] = dict(side=side, parent_atom_id=central["atom_id"],
                                              neighbor_atom_id=neighbor["atom_id"], neighbor_element=element,
                                              pair_pbc_shift=shift, distance_angstrom=dist)
    return local


def _site_ref(site, row):
    return dict(derived_atom_id=site["derived_atom_id"], side=site.get("side"),
                parent_atom_id=_parent_atom(row), parent_image_shift=row.get("image_shift"))


def _check_distances(parents, by_id, rows, references, cell, tol, ratio, advisory, review):
    local = _reference_neighbors(parents, tol, review, cell.max_image_shifts)
    sites = list(by_id.values())
    shortest, nearest_cross = None, None
    unknown = {}
    cross_count = 0
    for i, site in enumerate(sites):
        atom = site["derived_atom_id"]
        for j in range(i, len(sites)):
            other = sites[j]
            mate = other["derived_atom_id"]
            try:
                dist, shift = cell.nearest(_difference(vector(other["fractional_coordinates"]),
                                                       vector(site["fractional_coordinates"])), exclude_origin=i == j)
            except _ImageSearchLimit as exc:
                exc.evidence.update(cell="candidate", derived_atom_ids=[atom,mate])
                raise
            if not math.isfinite(dist):
                continue
            pair = dict(first=_site_ref(site, rows.get(atom, {})), second=_site_ref(other, rows.get(mate, {})),
                        distance_angstrom=dist, pair_pbc_shift=shift)
            if shortest is None or dist < shortest["distance_angstrom"]:
                shortest = pair
            cross_side = site.get("side") != other.get("side")
            if cross_side:
                cross_count += 1
                if nearest_cross is None or dist < nearest_cross["distance_angstrom"]:
                    nearest_cross = pair
            if dist <= tol:
                review.add("overlap", "blocked", "Coincident sites or periodic images within coordinate tolerance",
                           **pair)
            for first, second in itertools.product(_species(site["species"]), _species(other["species"])):
                samples = []
                for key, neighbor in ((references.get(atom), second), (references.get(mate), first)):
                    if key:
                        ref = local.get((key[0], key[1], neighbor))
                        if ref is not None and ref not in samples:
                            samples.append(ref)
                pair_type = tuple(sorted((first, second)))
                if not samples:
                    entry = unknown.setdefault(pair_type, dict(elements=list(pair_type), status="unknown", count=0,
                                                               closest_pair=pair))
                    entry["count"] += 1
                    if dist < entry["closest_pair"]["distance_angstrom"]:
                        entry["closest_pair"] = pair
                    if dist <= tol:
                        review.short_contacts.append(dict(**pair, elements=[first, second], reference_status="unknown",
                                                          reason="overlap"))
                    continue
                baseline = min(s["distance_angstrom"] for s in samples)
                if dist <= tol or dist < ratio * baseline:
                    contact = dict(**pair, elements=[first, second], reference_status="observed_parent_pair",
                                   reference_distance_angstrom=baseline, reference_neighbors=samples,
                                   distance_ratio=dist / baseline, threshold_angstrom=ratio * baseline,
                                   reason="overlap" if dist <= tol else "short_relative_to_parent")
                    review.short_contacts.append(contact)
                    review.add("overlap", "blocked", "Interatomic distance below the documented bulk-relative bound",
                               **contact)
                    if cross_side:
                        review.add("cross_interface_distances", "blocked", "Short cross-interface contact", **contact)
                elif dist < advisory * baseline:
                    review.add("cross_interface_distances" if cross_side else "overlap", "warning",
                               "Contact in the advisory bulk-relative band", **pair, elements=[first,second],
                               reference_distance_angstrom=baseline, reference_neighbors=samples,
                               threshold_angstrom=advisory * baseline, distance_ratio=dist / baseline)
    review.checks["overlap"]["minimum_pair"] = shortest
    check = review.checks["cross_interface_distances"]
    check.update(minimum_pair=nearest_cross, cross_pairs_evaluated=cross_count,
                 unknown_species_pairs=list(unknown.values()))
    if not cross_count:
        review.add("cross_interface_distances", "blocked", "No cross-interface pair could be evaluated")
    if unknown:
        review.add("cross_interface_distances", "requires_confirmation",
                   "One or more element pairs lack a verified local bulk reference; see unknown_species_pairs")


def validate_interface_candidate(candidate, *, source_paths=None, distance_tolerance=1e-5,
                                 normal_tolerance_deg=0.1, short_contact_ratio=0.75, advisory_contact_ratio=0.90,
                                 max_image_shifts_per_pair=DEFAULT_IMAGE_BUDGET):
    """Evaluate a candidate; optional side-keyed paths authorize local byte digest checks.

    Unknown or ambiguous evidence and failed prerequisites never yield a pass. Pass
    concerns the recorded structural checks; scientific review remains independent.
    """
    tol = scalar(distance_tolerance)
    angle_tol = scalar(normal_tolerance_deg)
    ratio = scalar(short_contact_ratio)
    advisory = scalar(advisory_contact_ratio)
    if not (tol > 0 and 0 < angle_tol < 90 and 0 < ratio <= advisory <= 1):
        raise ValueError("Expected positive tolerances and 0 < short_contact_ratio <= advisory_contact_ratio <= 1")
    if type(max_image_shifts_per_pair) is not int or max_image_shifts_per_pair < 1:
        raise ValueError("max_image_shifts_per_pair must be a positive integer")
    review = _Review()
    policy = dict(distance_tolerance_angstrom=tol, normal_tolerance_deg=angle_tol,
                  short_contact_ratio=ratio, advisory_contact_ratio=advisory,
                  reference_aggregation="minimum of available endpoint-local parent "
                  "nearest occupied neighbors of the partner element; includes periodic self images",
                  missing_pair_reference="unknown; requires_confirmation; no unlike-pair interpolation",
                  pair_shift_convention="add the reported integer shift to the SECOND site in fractional coordinates",
                  max_image_shifts_per_pair=max_image_shifts_per_pair,
                  image_budget_exceeded="stop exact enumeration; distance unknown; requires_confirmation",
                  reference_distance_basis="unstrained input parent lattices in angstrom",
                  scope="structural consistency of the recorded candidate; scientific acceptance is separate")
    try:
        parents = {side: candidate["crystal_" + side.lower()] for side in SIDES}
        source_type = candidate["source"].get("model_type")
        if source_type not in ("synthetic", "ideal_interface_candidate"):
            review.add("atom_sources", "blocked", "Missing or unsupported candidate model type", model_type=source_type)
        if (any(parent.get("source", {}).get("origin") == "synthetic_fixture" for parent in parents.values())
                and source_type != "synthetic"):
            review.add("atom_sources", "blocked", "Synthetic parent is not identified in the output model type")
        if candidate.get("generation_status") != "generated":
            review.add("atom_sources", "blocked", "Input does not report a generated candidate")
        if candidate.get("scientific_review") != "pending":
            review.add("atom_sources", "blocked", "Candidate lacks an explicit pending scientific review")
        _check_hashes(candidate, parents, source_paths, review)
        cell = _Cell(candidate["structure"], max_image_shifts_per_pair)
        review.checks["cell_volume"]["computed_angstrom3"] = cell.volume
        claimed = candidate["structure"].get("volume_angstrom3")
        if claimed is not None and not math.isclose(scalar(claimed), cell.volume, rel_tol=1e-8, abs_tol=1e-8):
            review.add("cell_volume", "blocked", "Declared cell volume disagrees with determinant", declared=claimed)
        transforms = _check_frames(candidate, parents, cell, tol, angle_tol, review)
        sites = _check_sites(candidate, review, cell, tol)
        rows, refs, source_sites = _check_lineage(candidate, parents, sites, cell, transforms, tol, review)
        _check_logs(candidate, parents, source_sites, sites, rows, refs, cell, tol, review)
        try:
            _check_distances(parents, sites, rows, refs, cell, tol, ratio, advisory, review)
        except _ImageSearchLimit as exc:
            for check in ("overlap", "cross_interface_distances"):
                review.add(check, "requires_confirmation", str(exc), coverage="incomplete", **exc.evidence)
    except DATA_ERRORS as exc:
        for name, check in review.checks.items():
            if check["status"] == "pass":
                review.add(name, "blocked", "Full check could not complete due to malformed or missing input",
                           reason=str(exc))
    return review.result(policy)
