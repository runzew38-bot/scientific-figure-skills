"""Reproduce the M3.3.2 diagnostic from its original M3.3.1 inputs in the materials Python."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
V2 = HERE.parents[1]
ARCHIVE = V2 / "examples/interface-adapter"
sys.path.insert(0, str(V2 / "scripts"))


def tensor_controls():
    from interface_strain import allocate_strain, calculate_natural_mismatch

    a = [[4., 0.], [0., 4.]]
    b = [[4.08, 0.], [0., 4.08]]
    cases = {"square": b, "identical": a, "anisotropic": [[4.08, 0.], [0., 3.96]],
             "isochoric_simple_shear": [[4., 1.], [0., 4.]]}
    fixtures = {name: calculate_natural_mismatch(a, net) for name, net in cases.items()}
    schemes = {name: allocate_strain(a, b, name)
               for name in ("substrate_fixed", "film_fixed", "geometric_shared")}
    # Deliberately anonymous membranes. These are fixtures for the quadratic
    # model, not a claim about elastic properties of the Cu and Ni controls.
    elastic = {"max_abs_engineering_strain": 0.03}
    for side, modulus, thickness in (("A", 200., 20.), ("B", 100., 10.)):
        elastic[side] = dict(biaxial_modulus_GPa=modulus, thickness_angstrom=thickness,
                             modulus_source="synthetic membrane test definition",
                             thickness_source="synthetic membrane test definition")
    elastic_case = allocate_strain(a, b, "elastic_weighted", elastic=elastic)
    return dict(synthetic_tensor_controls=fixtures, square_net_plans=schemes,
                separate_synthetic_elastic_control=elastic_case)


def load_control(records, filename, catalog):
    data = (records / filename).read_bytes()
    observed = sha256(data).hexdigest()
    if observed != catalog["record_sha256"][filename]:
        raise ValueError(f"Archived record digest mismatch for {filename}")
    return json.loads(data), observed


def build_report():
    from interface_candidate_qa import validate_interface_candidate
    from interface_distance_reference import audit_distance_references
    from interface_match_provider import build_provider_report
    from interface_match_qa import assess_interface_match, assess_net_match

    records = ARCHIVE / "records"
    inputs = ARCHIVE / "inputs"
    catalog = json.loads((records / "index.json").read_bytes())
    provider = build_provider_report(inputs)
    # Only CoherentInterfaceBuilder generated atomistic candidates. A bare
    # SubstrateMatch or ZSL net has no measurements of post-build geometry.
    cohorts = [(cohort, "synthetic POSCAR square nets")
               for cohort in provider["square_searches"].values()]
    cohorts.append((provider["substrate_analyzer"], "SubstrateAnalyzer on the two input structures"))
    for cohort, origin in cohorts:
        for net in cohort["matches"]:
            net["qa"] = assess_net_match(
                source={"status": "pass", "basis": origin, "input_sha256": catalog["input_sha256"]},
                natural=net.get("natural_mismatch"), supercell=net.get("supercell"),
                recalculation=net.get("independent_recalculation"))
    measured = provider["candidates"]
    archive_by_id = {entry["candidate_id"]: entry for entry in catalog["coherent_candidates"]}
    actual_ids = [entry["candidate_id"] for entry in measured]
    if len(set(actual_ids)) != len(actual_ids) or set(actual_ids) != set(archive_by_id):
        raise ValueError("Fresh candidates do not correspond one-to-one with the frozen control cohort")
    for result in measured:
        name = archive_by_id[result["candidate_id"]]["record"]
        candidate, archive_hash = load_control(records, name, catalog)
        paths = {s: inputs / item["locator"] for s, item in candidate["source"]["inputs"].items()}
        result["qa"] = assess_interface_match(result, candidate, source_paths=paths)
        result["archived_record"] = {"filename": name, "sha256": archive_hash}
    controls = {}
    for case in ("sigma3", "sigma5"):
        candidate, archive_hash = load_control(records, case + ".json", catalog)
        source_paths = {s: inputs / item["locator"] for s, item in candidate["source"]["inputs"].items()}
        old = validate_interface_candidate(candidate, source_paths=source_paths)
        controls[case] = {
            "archive_sha256": archive_hash, "candidate_id": candidate["candidate_id"],
            "legacy_qa_status": old["status"], "legacy_reproduced": old == candidate["qa"],
            "distance_verification": audit_distance_references(candidate),
            "scientific_review": candidate["scientific_review"]}
        if not controls[case]["legacy_reproduced"]:
            raise ValueError(f"Frozen {case} QA differs from the repeated baseline")
    return {"report_version": "interface-validation/1", "fixture_revision": "7fe3ca1e8c246786ac553aa86fd9a3a1b8884d95",
            "scientific_review": "pending", "units": {"length": "angstrom", "strain": "dimensionless"},
            "materials_versions": {n: version(n) for n in ("pymatgen", "pymatgen-core", "ase", "spglib", "numpy")},
            "controls": tensor_controls(), "provider": provider, "grain_boundary_controls": controls}


def write_new_report(destination):
    """Publish a completely serialized report under a new path, even on retry."""
    if destination.exists():
        raise FileExistsError(destination)
    report = build_report()
    with NamedTemporaryFile(dir=destination.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(report, stream, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)
            stream.write("\n")
        os.link(temporary, destination)
    finally:
        temporary.unlink()
    return len(report["provider"]["candidates"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New JSON file in an existing output directory")
    args = parser.parse_args()
    print(f"{write_new_report(args.output)} coherent candidates written to {args.output}")
