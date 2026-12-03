"""Construct versioned PhaseInterfaceSpec records from existing structural and tensor records."""
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path

from interface_adapter import digest
from phase_interface_model import (RESOURCE_KINDS, SIDES, TENSORS, assess_phase_interface,
                                   indexed_tensors)


def store_resource(resources, record_id, revision, kind, data):
    """One catalogue entry per ID; accidental replacement is an error."""
    entry = dict(id=record_id, revision=revision, kind=kind, data=deepcopy(data))
    if record_id in resources and resources[record_id] != entry:
        raise ValueError("Conflicting resource with same ID")
    resources[record_id] = entry
    return dict(id=record_id, revision=revision, sha256=digest(data))


def _base(interface_id,revision,matrix_phase,precipitate_phase,source,evidence_status):
    return dict(contract_version="1.0", interface_id=interface_id, revision=revision,
                matrix_phase=matrix_phase, precipitate_phase=precipitate_phase,
                matrix_orientation=None, precipitate_orientation=None, interface_normal=None,
                matrix_interface_plane=None, precipitate_interface_plane=None, termination=None,
                source=source, evidence_status=evidence_status, **dict.fromkeys(RESOURCE_KINDS))


def _put(spec, resources, field, data):
    if data is not None:
        spec[field] = store_resource(resources, spec["interface_id"]+"/"+field, spec["revision"],
                                     RESOURCE_KINDS[field],data)


def _parents(spec, resources, parents):
    for s,label in SIDES:
        p = parents[s]
        spec[label+"_crystal"] = store_resource(resources,p["crystal_id"],p["revision"],"CrystalStructure",p)


def seal(spec,resources,*,source_paths=None):
    spec["qa"] = assess_phase_interface(spec,resources,source_paths=source_paths)
    return dict(spec=spec, resources=resources, qa=spec["qa"])


def spec_from_atomic_candidate(candidate, measurement, *, matrix_phase, precipitate_phase, source_paths=None,
                               relationship=None, provider_run=None):
    """Bind a generated M3.3.1 candidate to its M3.3.2.1 observations. Source bytes are optional for archival review."""
    r = {}
    kind = candidate["source"]["model_type"]
    origin = "synthetic_fixture" if kind == "synthetic" else "defined_model"
    source = dict(kind="atomic_candidate", origin=origin, locator=candidate["candidate_id"],
                  versions=deepcopy(candidate["source"]["versions"]), model_type=kind,
                  scope="generated unrelaxed interface; observed by provider")
    if provider_run is not None:
        source["provider_run"] = deepcopy(provider_run)
    spec = _base(candidate["interface_id"],candidate["interface_revision"],matrix_phase,precipitate_phase,
                 source,"generated_candidate")
    parents = {side:candidate["crystal_"+side.lower()] for side,label in SIDES}
    _parents(spec,r,parents)
    for side,label in SIDES:
        spec[label+"_orientation"] = deepcopy(candidate["orientation_"+side.lower()])
        spec[label+"_interface_plane"] = deepcopy(candidate["interface_plane_"+side.lower()])
    spec["interface_normal"] = deepcopy(candidate["interface_normal"])
    spec["termination"] = deepcopy(candidate["termination"])
    spec["candidate_reference"] = store_resource(r,candidate["candidate_id"],candidate["interface_revision"],
                                                 "InterfaceCandidate",candidate)
    _put(spec,r,"ZSL_candidate",candidate["source"]["parameters"]["match"])
    _put(spec,r,"atom_lineage_reference",candidate["atom_lineage"])
    _put(spec,r,"provider_reference",measurement)
    _put(spec,r,"orientation_relationship",relationship)
    for key in TENSORS:
        _put(spec,r,key,measurement.get(key) if measurement else None)
    return seal(spec,r,source_paths=source_paths)


def spec_from_indexed_nets(*, interface_id, revision, matrix_phase, precipitate_phase, parents, orientations,
                           planes, normal, registry, origin, locator, source_paths=None, relationship=None,
                           misfit_definition=None):
    """Construct an explicitly ideal indexed surface model. The registry describes surface translations, not atoms."""
    import numpy as np
    r = {}
    spec = _base(interface_id,revision,matrix_phase,precipitate_phase,
                 dict(kind="ideal_indexed",origin=origin,locator=locator),"ideal_geometry")
    _parents(spec,r,parents)
    for side,label in SIDES:
        spec[label+"_orientation"] = np.asarray(orientations[side]).tolist()
        spec[label+"_interface_plane"] = list(planes[side])
    spec["interface_normal"] = list(normal)
    _put(spec,r,"registry_reference",registry)
    _put(spec,r,"orientation_relationship",relationship)
    if registry is not None:
        ts = indexed_tensors(registry,parents,{s:np.asarray(v) for s,v in orientations.items()},normal)
        for key in TENSORS:
            _put(spec,r,key,ts[key])
    if misfit_definition is not None:
        from phase_misfit import bind_interface_misfit
        overlay = bind_interface_misfit(parents["A"],misfit_definition,interface_id=interface_id,
            interface_revision=revision,normal_lab=normal,plane_point_angstrom=registry["plane_point_lab_angstrom"],
            parent_to_lab=spec["matrix_orientation"],translation_angstrom=registry["origin_matrix_lab_angstrom"])
        _put(spec,r,"misfit_definition_reference",misfit_definition)
        _put(spec,r,"misfit_dislocation_reference",overlay)
    return seal(spec,r,source_paths=source_paths)


def spec_from_indexed_characterization(path, *, parents, source_paths=None):
    """Bind independently supplied indexed observation bytes (planes/orientations only)."""
    r = {}
    raw = Path(path).read_bytes()
    obs = json.loads(raw)
    spec = _base(obs["interface_id"],obs["revision"],obs["matrix_phase"],obs["precipitate_phase"],
                 dict(kind="file_indexed",origin=obs["origin"],locator=obs["locator"],
                      method=obs["method"],sha256=sha256(raw).hexdigest()),"file_supported")
    _parents(spec,r,parents)
    for key in ("matrix_orientation","precipitate_orientation","matrix_interface_plane","precipitate_interface_plane",
                "interface_normal","termination"):
        spec[key] = deepcopy(obs[key])
    return seal(spec,r,source_paths={**(source_paths or {}),"characterization":path})


def schematic_spec(*, interface_id, revision, matrix_phase, precipitate_phase, locator):
    spec = _base(interface_id,revision,matrix_phase,precipitate_phase,
                 dict(kind="schematic",origin="unverified",locator=locator),"conceptual")
    return seal(spec,{})


def _control_relation(matrix_direction):
    return dict(name="custom",variant_id="fixture-(001)-"+str(matrix_direction),
        source="Declared signed parent indices of synthetic Cu/Ni geometry",
        matrix=dict(plane=[0,0,1],direction=matrix_direction,role="matrix"),
        precipitate=dict(plane=[0,0,1],direction=[1,0,0],role="precipitate"))


def _indexed_controls(parents, paths):
    import numpy as np
    from phase_misfit import ideal_fcc_misfit_definition
    orientations = dict(A=np.eye(3),B=np.eye(3))
    coeffs = [[.5,-.5,0],[.5,.5,0]]
    a,b = [np.asarray(coeffs) @ parents[s]["lattice_vectors"] for s in ("A","B")]
    m,t = a/np.linalg.norm(a,axis=1)[:,None]
    pa = float(np.linalg.norm(a[0]))
    period = 51*pa
    axes = np.stack((m,t))
    zero = [0.,0.,0.]
    common = dict(matrix_rows_lab_angstrom=a.tolist(),matrix_translation_coefficients=coeffs,
                  precipitate_translation_coefficients=coeffs,axes_lab=axes.tolist(),plane_point_lab_angstrom=zero,
                  origin_matrix_lab_angstrom=zero,registry_tolerance_cycles=.08)
    args = dict(revision="1",matrix_phase="synthetic fcc Cu",precipitate_phase="synthetic fcc Ni",parents=parents,
                planes=dict(A=[0,0,1],B=[0,0,1]),normal=[0,0,1],origin="synthetic_fixture",source_paths=paths)
    stripe = dict(common,kind="periodic_disregistry_stripes",precipitate_rows_lab_angstrom=[b[0].tolist(),a[1].tolist()],
                  origin_precipitate_lab_angstrom=(.5*b[0]).tolist(), period_angstrom=period,
                  window_extent_angstrom=[2*period,8*pa],core_positions_angstrom=[0.,period,2*period],
                  patch_centers_angstrom=[.5*period,1.5*period],patch_half_width_angstrom=.08*period,
                  imposed_condition="B transverse pitch free; B repeat along line t fixed to A; B phase offset +1/2 transverse pitch",
                  source="Ideal projected FCC (001) row construction; no atomistic dislocations generated")
    semi = spec_from_indexed_nets(interface_id="ideal-semicoherent",orientations=orientations,registry=stripe,
        locator="phase_interface_adapter._indexed_controls / 51:50 ideal single-family stripes",
        misfit_definition=ideal_fcc_misfit_definition(parents["A"],spacing_angstrom=period),
        relationship=_control_relation([1,0,0]),**args)
    # The angle is exact by construction; do not infer an irrational rotation from a rounded measured angle.
    rotation = np.array([[2/math.sqrt(5),-1/math.sqrt(5),0],[1/math.sqrt(5),2/math.sqrt(5),0],[0,0,1]])
    rotated = b @ rotation.T
    size = [17,17]
    incoherent = dict(common,kind="rotated_unstrained_nets",precipitate_rows_lab_angstrom=rotated.tolist(),
               origin_precipitate_lab_angstrom=(.23*rotated[0]+.37*rotated[1]).tolist(),
               window_extent_angstrom=[(size[0]-1)*pa,(size[1]-1)*pa],sample_grid_shape=size,
               irrational_rotation_witness=dict(signed_integer_pair=[2,1],precipitate_over_matrix_pitch_ratio=[51,50]),
               source="Exact independent unstrained square-net construction and finite-window node registration")
    inc = spec_from_indexed_nets(interface_id="ideal-incoherent",orientations=dict(A=np.eye(3),B=rotation),
        registry=incoherent,locator="phase_interface_adapter._indexed_controls / independent rotated square nets",
        relationship=_control_relation([2,1,0]),**args)
    return {"semicoherent":semi,"incoherent":inc}


def build_phase_controls(inputs_directory):
    """Rerun M3.3.2.1 providers and compare the observation with an independently regenerated M3.3.1 candidate."""
    from interface_match_provider import build_provider_report
    directory = Path(inputs_directory)
    report = build_provider_report(directory)
    measurements = [r for r in report["candidates"] if r["match_index"] == 5 and r["termination_index"] == 0]
    if len(measurements) != 1:
        raise ValueError("The expected uniquely registered builder/analyzer comparison is unavailable")
    measurement, = measurements
    # Normalize a fresh candidate from these two exact files: using the controls does not require an adjacent cache.
    from coherent_candidate import generate_coherent_interface_candidates
    from interface_adapter import normalize_interface_output, read_parent
    paths = dict(A=directory/"synthetic-substrate.vasp", B=directory/"synthetic-film.vasp")
    wrappers = {s:read_parent(paths[s],name,"fixture-1",origin="synthetic_fixture")
                for s,name in (("A","substrate"),("B","film"))}
    candidates = generate_coherent_interface_candidates(wrappers["A"],wrappers["B"],interface_id="coherent",
                                                        interface_revision="1")
    raw, = [c for c in candidates if c["parameters"]["match"]["match_index"] == measurement["match_index"]
            and c["parameters"]["termination_index"] == measurement["termination_index"]]
    c = normalize_interface_output(raw,wrappers["A"],wrappers["B"])
    if (c["candidate_id"] != measurement["candidate_id"] or c["output_sha256"] != measurement["output_sha256"]
            or not measurement["independent_recalculation"]["analyzer_correspondences"]):
        raise ValueError("Replayed provider lacks registered builder/analyzer correspondence")
    suite = _indexed_controls({s:p["record"] for s,p in wrappers.items()},paths)
    suite["coherent"] = spec_from_atomic_candidate(c,measurement,matrix_phase="synthetic fcc Cu",
        precipitate_phase="synthetic fcc Ni",source_paths=paths,relationship=_control_relation([1,0,0]),
        provider_run=dict(versions=report["versions"],input_sha256=report["input_sha256"],
             emitted_candidates=len(report["candidates"]),substrate_analyzer_count=report["substrate_analyzer"]["match_count"],
             substrate_analyzer_search_bounds=report["substrate_analyzer"]["search_bounds"],
             selected_match_index=measurement["match_index"],search_bounds=report["coherent_search_bounds"]))
    return {k:suite[k] for k in ("coherent","semicoherent","incoherent")}
