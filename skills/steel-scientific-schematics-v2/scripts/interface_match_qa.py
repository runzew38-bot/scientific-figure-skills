"""Compose a versioned match preflight from identified structures and numerical receipts.

This module consumes one live provider comparison and its separately archived
InterfaceCandidate. Numerical evidence stays alongside the QA in the report.
No edit is applied to the input candidate, its thresholds, or its review.
"""
import math

from interface_adapter import digest
from interface_candidate_qa import SEVERITY, validate_interface_candidate
from interface_distance_reference import audit_distance_references


POLICY = "interface-match-qa/1"
NUMERICAL_CHECKS = (
    "natural_mismatch", "applied_strain", "residual_mismatch",
    "supercell", "independent_recalculation",
)


def _worst(statuses):
    return max(statuses, key=SEVERITY.__getitem__)


def _matrix2(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("Expected a 2 by 2 matrix")
    for row in value:
        if not isinstance(row, (list, tuple)) or len(row) != 2 or any(
            type(x) not in (float, int) or not math.isfinite(x) for x in row
        ):
            raise ValueError("Matrix entries must be finite real numbers")
    return value


def _product(left, right):
    return [[sum(left[i][k] * right[k][j] for k in range(2))
             for j in range(2)] for i in range(2)]


def _check_tensor_chain(result):
    """Compare the two physical routes from A0 to B1 without taking an inverse."""
    tol = 1e-9
    closure = {"identity": "Fres @ FA = FB @ F0", "atol": tol, "rtol": tol}
    try:
        natural, applied, residual = (result[key] for key in (
            "natural_mismatch", "applied_strain", "residual_mismatch"))
        if not all(isinstance(r, dict) for r in (natural, applied, residual)):
            raise KeyError("incomplete receipt")
        directions = (natural["mapping_direction"], applied["A"]["mapping_direction"],
                      applied["B"]["mapping_direction"], residual["mapping_direction"])
        if directions != ("A_to_B", "A0_to_A1", "B0_to_B1", "A1_to_B1"):
            raise ValueError("Inconsistent map direction")
        if not natural["reference_frame"] == applied["reference_frame"] == residual["reference_frame"]:
            raise ValueError("Tensors use different frames")
        for key in ("A0", "B0", "A1", "B1"):
            other = natural if key.endswith("0") else residual
            if _matrix2(other[key]) != _matrix2(applied[key]):
                raise ValueError(f"Inconsistent lattice {key} between receipts")
        left = _product(_matrix2(residual["deformation_gradient_F_res"]),
                        _matrix2(applied["A"]["deformation_gradient_F"]))
        right = _product(_matrix2(applied["B"]["deformation_gradient_F"]),
                         _matrix2(natural["deformation_gradient_F0"]))
        _matrix2(left)
        _matrix2(right)
        passed = all(math.isclose(x, y, rel_tol=tol, abs_tol=tol)
                     for p, q in zip(left, right) for x, y in zip(p, q))
        return dict(closure, status="pass" if passed else "blocked",
                    via_A1=left, via_B0=right,
                    max_abs_difference=max(abs(x-y) for p,q in zip(left,right) for x,y in zip(p,q)))
    except KeyError as exc:
        return dict(closure, status="requires_confirmation", reason=str(exc))
    except (ValueError, TypeError, OverflowError) as exc:
        return dict(closure, status="blocked", reason=str(exc))


def assess_interface_match(measurements, candidate, *, source_paths=None, external_references=()):
    """Validate identity links and aggregate measured evidence; return a fresh QA.

    Each numerical receipt needs both a status and supporting measurements or an
    explanation. Missing evidence prevents a pass. A contradicted identity blocks
    use of the entire match even when the scalar or tensor values look plausible.
    """
    baseline = validate_interface_candidate(candidate, source_paths=source_paths)
    distance = audit_distance_references(candidate, external_references=external_references)
    inputs = candidate["source"]["inputs"]
    expected = {
        "candidate_id": candidate["candidate_id"],
        "output_sha256": digest(candidate["structure"]),
        "atom_lineage_sha256": digest(candidate["atom_lineage"]),
        "parent_sha256": {side: inputs[side]["sha256"] for side in ("A", "B")},
    }
    bindings = {}
    for key, required in expected.items():
        observed = measurements.get(key)
        state = "requires_confirmation" if observed is None else (
            "pass" if observed == required else "blocked")
        bindings[key] = {"archived": required, "fresh": observed, "status": state}

    source_status = _worst([baseline["checks"]["sha256"]["status"],
                            *(entry["status"] for entry in bindings.values())])
    status_fields = {}
    reasons = {}
    for name in NUMERICAL_CHECKS:
        receipt = measurements.get(name)
        if not isinstance(receipt, dict) or not receipt.keys() - {"status"}:
            state = "requires_confirmation"
            reasons[name] = "Missing numerical evidence"
        else:
            state = receipt.get("status", "requires_confirmation")
            if not isinstance(state, str) or state not in SEVERITY:
                state = "blocked"
                reasons[name] = "Unrecognized check status"
        status_fields[name + "_status"] = state
    closure = _check_tensor_chain(measurements)
    status_fields["independent_recalculation_status"] = _worst(
        [status_fields["independent_recalculation_status"], closure["status"]])
    status_fields.update(source_status=source_status,
                         cross_interface_geometry_status=distance["cross_interface_geometry_status"],
                         reference_distance_status=distance["reference_distance_status"])
    # Distance policy v2 can evaluate a previously missing pair reference. Every
    # hard geometric finding and every other M3.3.1 structural check still gates.
    carried = {name: check["status"] for name, check in baseline["checks"].items()
               if name != "cross_interface_distances" or check["status"] == "blocked"}
    status = _worst([*status_fields.values(), *carried.values(), distance["status"]])
    return dict(policy_version=POLICY, match_status=status, **status_fields,
                scientific_review="pending", evidence={
                    "bindings": bindings, "mapping_closure": closure,
                    "source_hashes": baseline["checks"]["sha256"],
                    "structural_checks": {k: v["status"] for k, v in baseline["checks"].items()},
                    "structural_findings": {k: v["findings"] for k, v in baseline["checks"].items()
                                            if v.get("findings") and k != "cross_interface_distances"},
                    "original_candidate_status": candidate.get("qa_status"),
                    "recomputed_candidate_status": baseline["status"],
                    "numeric_receipts": {n: n for n in NUMERICAL_CHECKS},
                    "missing_or_invalid_receipts": reasons,
                    "distance_reference": distance,
                })


def assess_net_match(*, source, natural, supercell, recalculation):
    """Preflight a surface-net match which did not construct either slab.

    This has no atom-side evidence. No zero is substituted for unmeasured
    applied strain, residual, or interfacial distances.
    """
    evidence = dict(source=source, natural_mismatch=natural, supercell=supercell,
                    independent_recalculation=recalculation)
    fields = {}
    for key, receipt in evidence.items():
        state = receipt.get("status") if isinstance(receipt, dict) else None
        if state is None or len(receipt) < 2:
            state = "requires_confirmation"
        elif not isinstance(state, str) or state not in SEVERITY:
            state = "blocked"
        fields[key + "_status"] = state
    for key in ("applied_strain", "residual_mismatch", "cross_interface_geometry", "reference_distance"):
        fields[key + "_status"] = "requires_confirmation"
        evidence[key] = {"reason": "surface-net search only; no constructed structure"}
    return dict(policy_version=POLICY, match_status=_worst(fields.values()), **fields,
                scientific_review="pending", evidence=evidence)
