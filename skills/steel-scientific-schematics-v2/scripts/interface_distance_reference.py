"""Versioned, read-only cross-boundary distance screen for archived M3.3.1 candidates.

External references are optional. Each descriptor has path, sha256 (of those
exact JSON bytes), elements (two unlike symbols), candidate_id, output_sha256,
scope="isostructural_bulk_pair_screen", and applicability_reason. The pinned
JSON is a primary periodic-site record with version="periodic-pair-source/1",
source_locator, source_location, origin (computed, experimental_reported, or
synthetic_fixture), temperature_K, space_group_number, symmetry_basis, structural_conditions,
length_unit="angstrom",
lattice_vectors (rows, angstrom), pbc, and atomic_sites with atom_id, species
and fractional_coordinates. element_site_ids names the two source sites, in
descriptor element order. A reference is the actual endpoint-local distance to
the named partner; atomic radii and free-standing distance numbers are unused.
A reviewer supplies the scope and rationale. Matching metadata and byte digests
do not authenticate an origin or establish applicability to an actual material.
The supported external transfer requires matching space-group numbers, known
temperature, and the same periodic site motif about the proposed endpoints
in a common cell setting, up to uniform scale and translation.
"""
from collections import Counter
import hashlib
import itertools
import json
import math
from pathlib import Path

from crystal_structure import ELEMENTS, scalar, vector
import interface_candidate_qa as v1


VERSION = "cross-interface-distance-reference/1"
SCOPE = "isostructural_bulk_pair_screen"
REVIEW = "requires_confirmation"
ERRORS = v1.DATA_ERRORS + (OSError, UnicodeError)


def _worse(*statuses):
    return max(statuses, key=v1.SEVERITY.__getitem__)


def _digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _label(value):
    if not isinstance(value, str) or value.strip().lower() in ("", "unknown", "none"):
        raise ValueError("A specific provenance locator, condition or applicability explanation is required")
    return value


def _temperature(value):
    if value == "unknown":
        return value
    if scalar(value) < 0:
        raise ValueError("Temperature must be a nonnegative Kelvin value or unknown")
    return value


def _parent_info(parent):
    source = parent["source"]
    return dict(crystal_id=parent["crystal_id"], revision=parent["revision"],
                structure_type=parent["structure_type"], origin=source["origin"],
                source_locator=_label(source["locator"]), source_sha256=source["sha256"],
                normalized_record_sha256=_digest(parent),
                crystal_system=parent["crystal_system"], space_group=parent["space_group"],
                symmetry_candidate=source.get("interface_symmetry_candidate", "unknown"),
                temperature_K=_temperature(source.get("temperature_K", "unknown")),
                structural_conditions="unstrained periodic input coordinates; no thermal correction")


def _full_site(site, element):
    occupancy = v1._species(site["species"])
    return set(occupancy) == {element} and math.isclose(occupancy[element], 1, abs_tol=1e-9, rel_tol=0)


def _matching_sites(src, parent, external_id, element, policy):
    """Conservative transfer: same cell setting, normalized metric and site motif about this endpoint."""
    sites, other = src["atomic_sites"], parent["atomic_sites"]
    if len(sites) != len(other):
        return []
    cell = v1._Cell(parent, policy["max_image_shifts_per_pair"])
    src_cell = v1._Cell(src, policy["max_image_shifts_per_pair"])
    ratio = (cell.volume / src_cell.volume) ** (1 / 3)
    tol = policy["distance_tolerance_angstrom"]
    for i, j in itertools.combinations_with_replacement(range(3), 2):
        # Distances of lattice rows and their sums determine the entire metric.
        signs = (i,) if i == j else (i, j)
        f = [int(axis in signs) for axis in range(3)]
        if abs(ratio * math.hypot(*src_cell.cart(f)) - math.hypot(*cell.cart(f))) > tol:
            return []
    ref_f = next(site["fractional_coordinates"] for site in sites if site["atom_id"] == external_id)
    offsets = [v1._difference(site["fractional_coordinates"], ref_f) for site in sites]
    matched_sites = []
    for site in other:
        if not _full_site(site, element):
            continue
        positions = [v1._difference(s["fractional_coordinates"], site["fractional_coordinates"]) for s in other]
        indices = []
        for ref in offsets:
            matches = [i for i, target in enumerate(positions) if cell.nearest(v1._difference(target, ref))[0] <= tol]
            if len(matches) != 1:
                break
            indices.append(matches[0])
        if len(set(indices)) == len(sites):
            matched_sites.append(site["atom_id"])
    return matched_sites


def _read_external(spec, candidate, parents, policy):
    path = Path(spec["path"])
    raw = path.read_bytes()
    checksum = hashlib.sha256(raw).hexdigest()
    if checksum != spec["sha256"]:
        raise ValueError("External primary JSON digest mismatch")
    src = json.loads(raw)
    elements = spec["elements"]
    if (src["version"] != "periodic-pair-source/1" or len(elements) != 2
            or len(set(elements)) != 2 or not set(elements) <= ELEMENTS):
        raise ValueError("Expected a versioned structural source for an explicit unlike pair")
    if (spec["candidate_id"] != candidate["candidate_id"] or spec["output_sha256"] != candidate["output_sha256"]
            or spec["scope"] != SCOPE):
        raise ValueError("External applicability scope or candidate identity does not match")
    rationale = _label(spec["applicability_reason"])
    locator, location = _label(src["source_locator"]), _label(src["source_location"])
    conditions = _label(src["structural_conditions"])
    origin = src["origin"]
    if origin not in ("experimental_reported", "computed", "synthetic_fixture"):
        raise ValueError("External structure lacks a supported provenance class")
    if origin == "synthetic_fixture" and candidate["source"]["model_type"] != "synthetic":
        raise ValueError("Synthetic source only supports a synthetic engineering screen")
    temperature = _temperature(src["temperature_K"])
    if temperature == "unknown" or any(p["temperature_K"] != temperature for p in parents.values()):
        raise ValueError("External and both target temperatures must be documented and match")
    symmetry_basis = _label(src["symmetry_basis"])
    if src["length_unit"] != "angstrom":
        raise ValueError("External structural source must explicitly use angstrom")
    group = src["space_group_number"]
    if (type(group) is not int or not 1 <= group <= 230 or any(
            not isinstance(p["symmetry_candidate"], dict) or
            p["symmetry_candidate"].get("number") != group for p in parents.values())):
        raise ValueError("Isostructural bulk screen requires matching documented space-group numbers")
    for metadata in parents.values():
        symmetry = metadata["symmetry_candidate"]
        _label(symmetry["version"])
        _label(symmetry["type_convention"])
        if (scalar(symmetry["symprec_angstrom"]) <= 0 or not 0 < scalar(symmetry["angle_tolerance_deg"]) <= 180
                or symmetry.get("applied_to_coordinates") is not False):
            raise ValueError("Target symmetry needs traceable positive tolerances on the unrefined parent coordinates")
    if src["pbc"] != [True, True, True]:
        raise ValueError("External bulk reference requires three-dimensional periodicity")
    sites = src["atomic_sites"]
    by_id = {s["atom_id"]: s for s in sites}
    if not sites or len(by_id) != len(sites):
        raise ValueError("Missing or duplicate external structure site IDs")
    for atom_id in by_id:
        _label(atom_id)
    ids = spec["element_site_ids"]
    if len(ids) != 2 or ids[0] == ids[1] or any(not _full_site(by_id[i], e) for i, e in zip(ids, elements)):
        raise ValueError("External endpoints must be distinct fully occupied sites of the stated elements")
    review = v1._Review()
    local = v1._reference_neighbors({"external": src}, policy["distance_tolerance_angstrom"], review,
                                    policy["max_image_shifts_per_pair"])
    if review.checks["overlap"]["status"] != "pass":
        raise ValueError("External reference structure contains overlapping sites")
    cell = v1._Cell(src, policy["max_image_shifts_per_pair"])
    dist, shift = cell.nearest(v1._difference(vector(by_id[ids[1]]["fractional_coordinates"]),
                                              vector(by_id[ids[0]]["fractional_coordinates"])))
    # A co-nearest neighbour can be a different named symmetry-equivalent site.
    if any(abs(local["external", i, e]["distance_angstrom"] - dist) > policy["distance_tolerance_angstrom"]
           for i, e in zip(ids, reversed(elements))):
        raise ValueError("Named unlike pair is not endpoint-local nearest in the supplied structure")
    targets = {side: {e: _matching_sites(src, candidate["crystal_" + side.lower()], i, e, policy)
                      for e, i in zip(elements, ids)} for side in v1.SIDES}
    if not any(targets["A"][a] and targets["B"][b] for a, b in itertools.permutations(elements)):
        raise ValueError("No target endpoint pair matches the periodic reference motif in a common cell setting")
    return dict(kind="external_observed_unlike_pair", elements=list(elements), target_parent_site_ids=targets,
                distance_angstrom=dist, atom_ids=list(ids), pair_pbc_shift=shift,
                endpoint_species=[by_id[i]["species"] for i in ids], space_group_number=group,
                source_locator=locator, source_location=location, record_sha256=checksum,
                origin=origin, temperature_K=temperature, structural_conditions=conditions, symmetry_basis=symmetry_basis,
                applicability_reason=rationale, applicability_scope=SCOPE)


def _local_reference(sample, central_element, parent_sites):
    side, origin, neighbor = sample["side"], sample["parent_atom_id"], sample["neighbor_atom_id"]
    first, second = parent_sites[side][origin], parent_sites[side][neighbor]
    partner = sample["neighbor_element"]
    return dict(**sample, kind="endpoint_local_parent_pair", elements=[central_element, partner],
                parent_condition_key=side, endpoint_species=[first["species"], second["species"]],
                applicability_scope="geometry of the recorded unstrained parent endpoints",
                fully_occupied_pair=_full_site(first, central_element) and _full_site(second, partner))


def _parent_inventory(local, sites):
    """Compact same-/unlike-species context; never substitute a unary distance for a missing unlike pair."""
    groups = {}
    for (side, central, partner), witness in local.items():
        for element in v1._species(sites[side][central]["species"]):
            pair = tuple(sorted((element, partner)))
            group = groups.setdefault((side, pair), dict(parent_condition_key=side, elements=list(pair),
                                      endpoint_local_samples=0, minimum=None, maximum_distance_angstrom=0))
            group["endpoint_local_samples"] += 1
            dist = witness["distance_angstrom"]
            group["maximum_distance_angstrom"] = max(dist, group["maximum_distance_angstrom"])
            if group["minimum"] is None or dist < group["minimum"]["distance_angstrom"]:
                group["minimum"] = _local_reference(witness, element, sites)
    return [groups[key] for key in sorted(groups)]


def _assessment(values, tol, needs_review):
    if not values:
        return "missing"
    if max(values) - min(values) > tol:
        return "conflicting"
    if needs_review:
        return "conditional"
    return "available"


def _evaluate(candidate, references, result, policy, prerequisites, baseline_blocks):
    structure = candidate["structure"]
    cell = v1._Cell(structure, policy["max_image_shifts_per_pair"])
    parents = {s: candidate["crystal_" + s.lower()] for s in v1.SIDES}
    result["parent_conditions"] = conditions = {s: _parent_info(p) for s, p in parents.items()}
    parent_sites = {s: {site["atom_id"]: site for site in p["atomic_sites"]} for s, p in parents.items()}
    rows = {r["derived_atom_id"]: r for r in candidate["atom_lineage"]}
    tol = policy["distance_tolerance_angstrom"]
    review = v1._Review()
    local = v1._reference_neighbors(parents, tol, review, cell.max_image_shifts)
    result["parent_pair_inventory"] = _parent_inventory(local, parent_sites)
    if review.checks["overlap"]["status"] == "blocked":
        prerequisites["parent_overlap"] = "blocked"

    evidence = result["reference_evidence"]
    external = {}
    for index, spec in enumerate(references):
        try:
            item = _read_external(spec, candidate, conditions, policy)
            key = "external-" + _digest(item)[:24]
            evidence[key] = item
            external.setdefault(tuple(sorted(item["elements"])), set()).add(key)
        except ERRORS + (v1._ImageSearchLimit,) as exc:
            result["issues"].append(dict(status=REVIEW, external_reference_index=index, reason=str(exc)))
            result["reference_distance_status"] = REVIEW

    seen_local = {}
    contacts = result["contacts"]
    groups = {}
    sides = {s: [site for site in structure["sites"] if site["side"] == s] for s in v1.SIDES}
    result["expected_cross_pairs"] = len(sides["A"]) * len(sides["B"])
    if not result["expected_cross_pairs"]:
        raise ValueError("A cross-boundary assessment requires both A and B sites")
    for a, b in itertools.product(sides["A"], sides["B"]):
        aid, bid = a["derived_atom_id"], b["derived_atom_id"]
        ra, rb = rows[aid], rows[bid]
        try:
            dist, shift = cell.nearest(v1._difference(vector(b["fractional_coordinates"]),
                                                      vector(a["fractional_coordinates"])))
        except v1._ImageSearchLimit as exc:
            exc.evidence.update(derived_atom_ids=[aid, bid])
            raise
        result["cross_pairs_evaluated"] += 1
        contact_id = "contact-" + _digest([candidate["candidate_id"], aid, bid, shift])[:24]
        contact = dict(first=v1._site_ref(a, ra), second=v1._site_ref(b, rb),
                       pair_pbc_shift=shift, distance_angstrom=dist)
        for ea, eb in itertools.product(v1._species(a["species"]), v1._species(b["species"])):
            pair = tuple(sorted((ea, eb)))
            group = groups.setdefault(pair, dict(elements=list(pair), comparisons=0, decision_counts=Counter(),
                reference_states=Counter(), reference_ids=set(), closest_contact_id=None,
                closest_by_reference_state={}, flagged_contact_ids=set()))
            group["comparisons"] += 1
            closest = group["closest_contact_id"]
            if closest is None or dist < contacts[closest]["distance_angstrom"]:
                contacts[contact_id] = contact
                group["closest_contact_id"] = contact_id

            ids = {key for key in external.get(pair, ())
                   if all(v1._parent_atom(row) in evidence[key]["target_parent_site_ids"][row["side"]][elem]
                          for row, elem in ((ra, ea), (rb, eb)))}
            conditions_to_confirm = set()
            if any(metadata["origin"] == "unverified" for metadata in conditions.values()):
                conditions_to_confirm.add("unverified parent source")
            if not (_full_site(a, ea) and _full_site(b, eb)):
                conditions_to_confirm.add("fractional or mixed occupancy at a candidate endpoint")
            for row, elem, partner in ((ra, ea, eb), (rb, eb, ea)):
                if row["mapping_status"] != "resolved":
                    conditions_to_confirm.add("unresolved parent endpoint mapping")
                    continue
                lookup = (row["side"], v1._parent_atom(row), partner)
                sample = local.get(lookup)
                if sample is None:
                    continue
                cache_key = (*lookup, elem)
                if cache_key not in seen_local:
                    item = _local_reference(sample, elem, parent_sites)
                    key = "local-" + _digest(item)[:24]
                    seen_local[cache_key] = key
                    evidence[key] = item
                key = seen_local[cache_key]
                if not evidence[key]["fully_occupied_pair"]:
                    conditions_to_confirm.add("fractional or mixed occupancy in a local reference")
                ids.add(key)
            if (all(conditions[s]["temperature_K"] != "unknown" for s in v1.SIDES)
                    and conditions["A"]["temperature_K"] != conditions["B"]["temperature_K"]):
                conditions_to_confirm.add("different recorded parent temperatures")
            group["reference_ids"].update(ids)
            values = [evidence[key]["distance_angstrom"] for key in ids]
            state = _assessment(values, tol, conditions_to_confirm)
            decision = "pass"
            if state != "available":
                result["reference_distance_status"] = REVIEW
                decision = REVIEW
            elif dist < policy["short_contact_ratio"] * min(values):
                decision = "blocked"
            elif dist < policy["advisory_contact_ratio"] * min(values):
                decision = "warning"
            baseline_receipts = baseline_blocks.get((aid, bid, pair), [])
            if dist <= tol or baseline_receipts:
                decision = "blocked"
            result["cross_interface_geometry_status"] = _worse(result["cross_interface_geometry_status"], decision)
            group["reference_states"][state] += 1
            group["decision_counts"][decision] += 1
            detail = dict(elements=[ea, eb], reference_state=state, status=decision, reference_ids=sorted(ids))
            if baseline_receipts:
                detail["blocking_qa_receipts"] = baseline_receipts
            if conditions_to_confirm:
                detail["conditions_to_confirm"] = sorted(conditions_to_confirm)
            if values:
                baseline = min(values)
                detail.update(min_reference_angstrom=baseline, max_reference_angstrom=max(values),
                              distance_ratio_to_min=dist / baseline, short_threshold_angstrom=policy["short_contact_ratio"] * baseline,
                              advisory_threshold_angstrom=policy["advisory_contact_ratio"] * baseline)
            state_id = group["closest_by_reference_state"].get(state)
            if state_id is None or dist < contacts[state_id]["distance_angstrom"]:
                group["closest_by_reference_state"][state] = contact_id
            if decision in ("warning", "blocked"):
                group["flagged_contact_ids"].add(contact_id)
            if (contact_id == group["closest_by_reference_state"][state] or
                    contact_id == group["closest_contact_id"] or contact_id in group["flagged_contact_ids"]):
                contacts[contact_id] = contact
                contact.setdefault("comparisons", []).append(detail)
    retained = set()
    for group in groups.values():
        retained.add(group["closest_contact_id"])
        retained.update(group["closest_by_reference_state"].values())
        retained.update(group["flagged_contact_ids"])
        group["flagged_contact_ids"] = sorted(group["flagged_contact_ids"])
        group["reference_ids"] = sorted(group["reference_ids"])
    result["contacts"] = {k: contacts[k] for k in sorted(retained)}
    result["pair_statistics"] = [groups[key] for key in sorted(groups)]
    result["exact_cross_pairs_complete"] = True


def audit_distance_references(candidate, *, external_references=()):
    """Evaluate cross-boundary contacts and preserve both the archived and fresh V1 blocking evidence."""
    result = dict(version=VERSION, candidate_id=candidate.get("candidate_id"), output_sha256=candidate.get("output_sha256"),
                  reference_distance_status="pass", cross_interface_geometry_status="pass", issues=[],
                  expected_cross_pairs=None, cross_pairs_evaluated=0, exact_cross_pairs_complete=False,
                  parent_conditions={}, parent_pair_inventory=[], reference_evidence={}, pair_statistics=[], contacts={},
                  scientific_review="pending", scope="geometric screening of the recorded candidate")
    prerequisites = result["prerequisite_issues"] = {}
    try:
        archive = candidate["qa"]
        policy = archive["policy"]
        fresh = v1.validate_interface_candidate(candidate, distance_tolerance=policy["distance_tolerance_angstrom"],
                normal_tolerance_deg=policy["normal_tolerance_deg"], short_contact_ratio=policy["short_contact_ratio"],
                advisory_contact_ratio=policy["advisory_contact_ratio"], max_image_shifts_per_pair=policy["max_image_shifts_per_pair"])
        result["baseline"] = dict(archived_status=archive["status"], fresh_status_without_input_files=fresh["status"],
                archived_short_contact_count=len(archive["short_contacts"]), fresh_short_contact_count=len(fresh["short_contacts"]))
        result["policy"] = dict(distance_tolerance_angstrom=policy["distance_tolerance_angstrom"],
                short_contact_ratio=policy["short_contact_ratio"], advisory_contact_ratio=policy["advisory_contact_ratio"],
                max_image_shifts_per_pair=policy["max_image_shifts_per_pair"],
                threshold_source="immutable candidate.qa.policy (M3.3.1 screening ratios; geometry only)",
                reference_agreement="absolute spread <= archived coordinate tolerance; larger differences require review",
                pair_shift_convention="integer image shift added to the B endpoint",
                unknown_temperature="same-input geometry only; unavailable for external temperature transfer")
        baseline_blocks = {}
        for tag, qa in (("archived", archive), ("fresh", fresh)):
            for contact in qa["short_contacts"]:
                endpoints = {contact[k]["side"]: contact[k]["derived_atom_id"] for k in ("first", "second")}
                if set(endpoints) == set(v1.SIDES):
                    key = (endpoints["A"], endpoints["B"], tuple(sorted(contact["elements"])))
                    baseline_blocks.setdefault(key, []).append(tag)
            for name in ("overlap", "cross_interface_distances"):
                check = qa["checks"][name]
                if check["status"] == "blocked" or any(f.get("coverage") == "incomplete" for f in check["findings"]):
                    prerequisites[tag + "_" + name] = check["status"]
            if qa["short_contacts"]:
                prerequisites[tag + "_short_contacts"] = "blocked"
            for name in ("atom_ids", "periodic_images", "atom_sources", "species_occupancies", "coordinate_frames",
                         "transformations", "cell_volume", "sha256"):
                status = qa["checks"][name]["status"]
                # Fresh validation has no source paths; retain archived independent byte checks below.
                if status != "pass" and not (tag == "fresh" and name == "sha256" and status == REVIEW):
                    prerequisites[tag + "_" + name] = status
        archived_output = archive["checks"]["sha256"]["evidence"]["output"]
        if any(archived_output[k] != candidate["output_sha256"] for k in ("declared", "canonical_structure_digest")):
            prerequisites["archived_output_sha256"] = "blocked"
        for side in v1.SIDES:
            receipt = archive["checks"]["sha256"]["evidence"][side]
            digest = candidate["crystal_" + side.lower()]["source"]["sha256"]
            if any(receipt[k] is not None and receipt[k] != digest
                   for k in ("declared", "parent_source", "independently_hashed_bytes")):
                prerequisites["archived_input_bytes_" + side] = "blocked"
            elif receipt["independently_hashed_bytes"] is None:
                prerequisites["archived_input_bytes_" + side] = REVIEW
        _evaluate(candidate, external_references, result, policy, prerequisites, baseline_blocks)
    except v1._ImageSearchLimit as exc:
        result["issues"].append(dict(status=REVIEW, reason=str(exc), **exc.evidence))
        prerequisites["image_budget"] = REVIEW
    except ERRORS as exc:
        result["issues"].append(dict(status="blocked", reason=str(exc)))
        prerequisites["invalid_candidate_or_baseline"] = "blocked"
    if prerequisites:
        result["cross_interface_geometry_status"] = _worse(result["cross_interface_geometry_status"], *prerequisites.values())
    if not result["exact_cross_pairs_complete"] or any(k.endswith(("atom_sources", "species_occupancies", "sha256"))
                                                      or k.startswith("archived_input_bytes") for k in prerequisites):
        result["reference_distance_status"] = REVIEW
    result["status"] = _worse(result["reference_distance_status"], result["cross_interface_geometry_status"])
    return result
