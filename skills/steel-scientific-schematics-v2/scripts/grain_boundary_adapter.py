"""Bind actual M3.3.1 bicrystals to the M3.3.3 grain boundary contract."""
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path

from grain_boundary_model import CONVENTION, SIDES, build_grain_boundary
from interface_adapter import digest, generate_grain_boundary_candidate, read_parent
from crystal_structure import validate_structure


def spec_from_crystals(crystal_a, crystal_b, *, grain_boundary_id, interface_id, revision,
                       grain_a_orientation, grain_b_orientation, rotation_axis, misorientation_angle,
                       plane_a, plane_b, interface_normal, boundary_translation, boundary_type,
                       sigma_value, termination, locator, source_paths=None):
    """Construct a declared, ideal bicrystal geometry from two independent CrystalStructure records.

    Unit-cell sites establish parent geometries. No site is placed on either
    side of the proposed boundary. The declaration supplies both real-space
    placements, including an explicit b_minus_a_angstrom. Atomistic interface
    checks remain pending until an actual atomistic candidate is available.
    """
    parents = dict(A=validate_structure(crystal_a), B=validate_structure(crystal_b))
    spec = dict(contract_version="1.0", grain_boundary_id=grain_boundary_id, interface_id=interface_id,
                revision=revision, crystal_a_id=crystal_a["crystal_id"], crystal_a_revision=crystal_a["revision"],
                crystal_b_id=crystal_b["crystal_id"], crystal_b_revision=crystal_b["revision"],
                parent_crystals=deepcopy(parents),
                parent_lattice_vectors_angstrom={s:deepcopy(p["lattice_vectors"]) for s,p in parents.items()},
                coordinate_convention=deepcopy(CONVENTION),
                grain_a_orientation=deepcopy(grain_a_orientation), grain_b_orientation=deepcopy(grain_b_orientation),
                rotation_axis=deepcopy(rotation_axis),misorientation_angle=misorientation_angle,plane_a=list(plane_a),
                plane_b=list(plane_b),interface_normal=list(interface_normal),boundary_translation=deepcopy(boundary_translation),
                boundary_type=boundary_type,sigma_value=sigma_value,termination=deepcopy(termination),
                atom_lineage_reference=None,evidence_status="ideal_geometry",
                source=dict(kind="ideal_model",locator=locator,
                    parent_record_sha256={s:digest(p) for s,p in parents.items()},
                    scope="declared ideal bicrystal geometry; no assembled atoms"))
    spec["qa"] = build_grain_boundary(spec,source_paths=source_paths)
    return spec


def spec_from_candidate(candidate, *, boundary_type, grain_boundary_id=None, source_paths=None, characterization=None):
    """Retain the independent specification and the complete bound M3.3.1 candidate.

    An optional characterization descriptor has locator, sha256 and method.
    Supply its independently authored side-labelled record under
    source_paths['characterization'] for the file_supported path.
    """
    c = candidate
    p = c["source"]["parameters"]
    translation = {s:deepcopy(c["transformation_"+s.lower()]["translation_angstrom"]) for s in SIDES}
    shift = deepcopy(p["ab_shift"])
    net = c["structure"]["lattice_vectors"][:2]
    kind = "ideal_model" if characterization is None else "file_supported"
    source = dict(kind=kind,locator=c["candidate_id"],candidate_sha256=digest(c),
                  model_type=c["source"]["model_type"], versions=deepcopy(c["source"]["versions"]),
                  parent_file_evidence=deepcopy(c["source"]["inputs"]),
                  scope="unrelaxed generated candidate; geometric checks and scientific review separate")
    if characterization is not None:
        source.update({k:characterization[k] for k in ("method","locator","sha256")})
        source["characterization_scope"]="atomistic_correspondence"
    spec = dict(contract_version="1.0",grain_boundary_id=grain_boundary_id or c["interface_id"],interface_id=c["interface_id"],
                revision=c["interface_revision"],coordinate_convention=deepcopy(CONVENTION),
                parent_lattice_vectors_angstrom={},rotation_axis=dict(side="A",basis="direct_lattice",indices=deepcopy(p["axis"])),
                misorientation_angle=p["angle"],interface_normal=deepcopy(c["interface_normal"]),boundary_type=boundary_type,
                sigma_value=p["sigma"],termination=deepcopy(c["termination"]),source=source,
                evidence_status="ideal_geometry" if characterization is None else "file_supported",
                atom_lineage_reference=dict(candidate_id=c["candidate_id"],output_sha256=c["output_sha256"],
                                             atom_lineage_sha256=digest(c["atom_lineage"])),
                boundary_translation=dict(side_a_angstrom=translation["A"],side_b_angstrom=translation["B"],
                    b_minus_a_angstrom=[b-a for a,b in zip(translation["A"],translation["B"])],
                    added_shift_A_fractional_ab=shift,
                    added_shift_A_cartesian_angstrom=[sum(x*v[i] for x,v in zip(shift,net)) for i in range(3)]))
    for s in SIDES:
        suffix = s.lower()
        parent = c["crystal_"+suffix]
        spec.update({"crystal_"+suffix+"_id":parent["crystal_id"], "crystal_"+suffix+"_revision":parent["revision"],
                     "grain_"+suffix+"_orientation":deepcopy(c["orientation_"+suffix]),
                     "plane_"+suffix:deepcopy(c["interface_plane_"+suffix])})
        spec["parent_lattice_vectors_angstrom"][s] = deepcopy(parent["lattice_vectors"])
    spec["qa"] = build_grain_boundary(spec,c,source_paths=source_paths)
    return spec


def spec_from_characterization(path, crystal_a, crystal_b, *, source_paths=None):
    """Read a normalized indexed-boundary observation from actual supplied bytes.

    The JSON records its independent method, origin and locator, parent IDs and
    revisions, Cartesian convention, orientations, signed Miller planes, normal
    and axis/angle. It can explicitly leave translation, termination, or Sigma
    unknown. Omitted atomic observations never induce a synthetic site model.
    """
    path = Path(path)
    data = path.read_bytes()
    value = json.loads(data)
    if value["coordinate_convention"] != CONVENTION:
        raise ValueError("Characterized geometry must use the declared common Cartesian convention")
    keys = ("grain_boundary_id","interface_id","revision","grain_a_orientation","grain_b_orientation",
            "rotation_axis","misorientation_angle","plane_a","plane_b","interface_normal","boundary_translation",
            "boundary_type","sigma_value","termination")
    spec = spec_from_crystals(crystal_a,crystal_b,**{k:value[k] for k in keys},locator=value["locator"],
                              source_paths=source_paths)
    spec["source"].update(kind="file_supported", method=value["method"], sha256=sha256(data).hexdigest(),
                          characterization_scope="indexed_geometry", origin=value["origin"],
                          scope="indexed geometry in supplied characterization record; atomistic structure absent")
    spec["evidence_status"]="file_supported"
    spec["qa"]=build_grain_boundary(spec,source_paths={**(source_paths or {}),"characterization":path})
    return spec


def schematic_spec(*, grain_boundary_id, interface_id, revision, crystal_a_id, crystal_a_revision,
                   crystal_b_id, crystal_b_revision, locator):
    """Define two named regions for a schematic; no site, CSL or atom identity is invented."""
    spec = dict(contract_version="1.0", grain_boundary_id=grain_boundary_id, interface_id=interface_id,
                revision=revision, crystal_a_id=crystal_a_id, crystal_a_revision=crystal_a_revision,
                crystal_b_id=crystal_b_id, crystal_b_revision=crystal_b_revision,
                coordinate_convention=deepcopy(CONVENTION), parent_lattice_vectors_angstrom=None,
                grain_a_orientation=None,grain_b_orientation=None,rotation_axis=None,misorientation_angle=None,
                plane_a=None,plane_b=None,interface_normal=None,boundary_translation=None,
                boundary_type="unspecified",sigma_value=None,termination=None,atom_lineage_reference=None,
                source=dict(kind="schematic",locator=locator),evidence_status="conceptual")
    spec["qa"] = build_grain_boundary(spec)
    return spec


def generate_controls(inputs_directory):
    """Run the existing actual pymatgen provider, preserving every output site and QA status.

    inputs_directory contains the immutable synthetic-substrate.vasp used by
    M3.3.1. Reusing the historical IDs and settings replays its selected structures.
    """
    from interface_match_provider import INPUT_HASHES
    path = Path(inputs_directory)/"synthetic-substrate.vasp"
    if sha256(path.read_bytes()).hexdigest() != INPUT_HASHES["substrate"]:
        raise ValueError("Control source differs from immutable M3.3.1 synthetic substrate")
    parent = read_parent(path,"substrate","fixture-1",origin="synthetic_fixture")
    controls = {}
    angle5 = math.degrees(2*math.atan(1/3))
    definitions = [
        ("sigma3","fcc_sigma3_twin",[1,1,1],60.,[1,1,1],2),
        ("sigma5","symmetric_tilt",[0,0,1],angle5,[3,1,0],2),
        ("extra-tilt","symmetric_tilt",[0,0,1],math.degrees(2*math.atan(1/5)),[5,1,0],1),
        ("twist","twist",[0,0,1],angle5,[0,0,1],2),
    ]
    for case,kind,axis,angle,plane,expansion in definitions:
        c = generate_grain_boundary_candidate(parent,interface_id=case,interface_revision="1",
            axis=axis,angle=angle,plane=plane,expand_times=expansion,max_search=20)
        spec=spec_from_candidate(c,boundary_type=kind,source_paths={"A":path,"B":path})
        controls[case]=(spec,c)
    return controls
