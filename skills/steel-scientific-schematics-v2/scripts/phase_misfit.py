"""Project a sourced M3.2 line family onto an explicitly registered phase interface."""
from copy import deepcopy
import math

from crystal_structure import cartesian, cross, dot, fractional, scalar, unit, vector
from dislocation_model import add, mul, sub
from grain_boundary_overlay import resolve_planar_defect


def bind_interface_misfit(host, definition, *, interface_id, interface_revision, normal_lab,
                          plane_point_angstrom, parent_to_lab, translation_angstrom):
    """Resolve listed core positions. Spacing is screened perpendicular to the lines in the interface.

    Positive spacing direction = unit(t × n), where t is the directed dislocation
    line and n is the supplied oriented interface normal. A screw-only component
    has no length-relief projection in this direction.
    """
    if not all(isinstance(v, str) and v.strip() for v in (interface_id, interface_revision)):
        raise ValueError("Misfit overlay requires an interface ID and revision")
    record = resolve_planar_defect(host, definition, normal_lab=normal_lab,
        plane_point_angstrom=plane_point_angstrom, parent_to_lab=parent_to_lab,
        translation_angstrom=translation_angstrom,
        binding=dict(interface_id=interface_id, interface_revision=interface_revision))
    if record["model_type"] not in ("ideal", "structure_backed"):
        raise ValueError("A misfit array needs an explicit ideal definition or supported characterization")
    array = definition["array_geometry"]
    source = array["source"]
    if not (isinstance(source, dict) and source.get("locator") and
            source.get("evidence_status") == record["evidence_status"]):
        raise ValueError("Supply separate, consistent evidence for the array placement")
    normal = unit(normal_lab)
    start, end = record["line_endpoints_cartesian_angstrom"]
    line = unit(sub(end, start))
    along = unit(cross(line, normal))
    burgers = record["burgers_cartesian_angstrom"]
    signed_relief = dot(burgers, along)
    tol = definition["model"]["length_tolerance_angstrom"]
    if abs(signed_relief) <= tol:
        raise ValueError("Given Burgers vector has no in-plane mismatch relief across this line")
    mode = array["mode"]
    spacing = array["spacing_angstrom"]
    listed = array["occurrences"]
    if mode not in ("periodic", "quasiperiodic", "isolated") or not listed:
        raise ValueError("Supply an identified array geometry with explicit core occurrences")
    if mode == "periodic":
        if scalar(spacing) <= tol or len(listed) < 2:
            raise ValueError("A periodic array needs explicit cores and positive spacing")
    elif spacing is not None or (mode == "isolated") != (len(listed) == 1):
        raise ValueError("Only a periodic array has one declared constant spacing")
    core = record["core_cartesian_angstrom"]
    seen = set()
    occurrences = []
    coordinates = []
    previous = None
    for entry in listed:
        ident = entry["occurrence_id"]
        if not isinstance(ident, str) or not ident.strip() or ident in seen:
            raise ValueError("Each explicitly supplied occurrence needs a unique ID")
        seen.add(ident)
        local = cartesian(vector(entry["core_parent_fractional"]), host["lattice_vectors"])
        world = add(tuple(dot(row, local) for row in parent_to_lab), translation_angstrom)
        delta = sub(world, core)
        if abs(dot(delta, normal)) > tol or (previous is None and math.hypot(*delta) > tol):
            raise ValueError("Listed cores must start at the original core and stay in its interface plane")
        coordinate = dot(delta, along)
        if previous is not None:
            gap = coordinate - previous
            if gap <= tol or (mode == "periodic" and abs(gap-spacing) > tol):
                raise ValueError("Explicit line separation disagrees with declared array spacing or orientation")
        coordinates.append(coordinate)
        occurrences.append(dict(occurrence_id=ident, dislocation_id=record["dislocation_id"],
            core_parent_fractional=list(entry["core_parent_fractional"]), core_cartesian_angstrom=list(world),
            line_endpoints_cartesian_angstrom=[list(add(p, delta)) for p in (start, end)]))
        previous = coordinate
    record.update(occurrences=occurrences, array_mode=mode, spacing_angstrom=spacing,
        measured_spacings_angstrom=[b-a for a,b in zip(coordinates, coordinates[1:])],
        spacing_direction_lab=list(along), line_direction_lab=list(line), interface_normal_lab=list(normal),
        signed_relief_component_angstrom=signed_relief, array_source=deepcopy(source),
        coordinate_convention="Cartesian angstrom; signed transverse direction t cross n")
    return record


def ideal_fcc_misfit_definition(host, *, spacing_angstrom):
    """Named synthetic Cu (001) / Ni (001) one-family control. No atomistic defect core is asserted."""
    spacing = scalar(spacing_angstrom)
    if spacing <= 0:
        raise ValueError("Supply a positive design period")
    rows = host["lattice_vectors"]
    direction = unit(cartesian([1, -1, 0], rows))
    b = [0.5, -0.5, 0.0]
    core = [0.0] * 3
    locator = "phase_misfit.ideal_fcc_misfit_definition / synthetic single-family (001) construction"
    model = dict(dislocation_id="misfit-cu-edge-01", revision="1", crystal_id=host["crystal_id"],
        crystal_revision=host["revision"], dislocation_type="edge", model_type="ideal",
        evidence_status="defined_model", coordinate_system="m31_direct_fractional_cartesian_angstrom",
        burgers_vector=dict(coefficients=b, basis="a_b_c", unit="fractional_translation"),
        line_direction=[1,1,0], slip_direction=[1,-1,0], half_plane_indices=[2,-2,0],
        slip_plane=dict(indices=[0,0,1], offset=0.0), core_position=core,
        angular_tolerance_deg=0.01, length_tolerance_angstrom=1e-6,
        displacement_field=dict(model="isotropic_volterra", boundary="open_window", core_cutoff_angstrom=.15,
            poisson_ratio=.30, log_reference_angstrom=math.hypot(*cartesian(b, rows)),
            assumptions="Analytical fixture. No elastic field is applied to either phase and no core atoms are resolved."),
        source=dict(locator=locator, characterization="definition"))
    return dict(host_side="A", prototype="fcc", model=model, line_length_angstrom=12.0,
        window=dict(center_fractional=core[:], half_lengths_angstrom=[8.,8.,8.]),
        array_geometry=dict(mode="periodic", spacing_angstrom=spacing,
            source=dict(locator=locator, evidence_status="defined_model"),
            occurrences=[dict(occurrence_id="core-" + str(i), core_parent_fractional=fractional(
                mul(i*spacing, direction), rows)) for i in (0,1,2)]))
