"""An ideal M3.2 screw annotation on the synthetic FCC (111) twin boundary."""
from crystal_structure import dot, fractional
from dislocation_model import sub


def twin_screw_definition(candidate, point, *, side="A"):
    """Place the ideal core in its *parent* coordinates at the supplied interface point."""
    key = side.lower()
    host = candidate["crystal_" + key]
    transform = candidate["transformation_" + key]
    relative = sub(point, transform["translation_angstrom"])
    # Inverse rotation of the column-vector parent→candidate map.
    local = [dot(column, relative) for column in zip(*transform["matrix"], strict=True)]
    core = fractional(local, host["lattice_vectors"])
    hkl = [1, 1, 1]
    model = dict(dislocation_id="ideal-fcc-interface-screw", revision="1",
                 crystal_id=host["crystal_id"], crystal_revision=host["revision"],
                 dislocation_type="screw", model_type="ideal", evidence_status="defined_model",
                 coordinate_system="m31_direct_fractional_cartesian_angstrom",
                 burgers_vector=dict(coefficients=[0.5, -0.5, 0.0], basis="a_b_c", unit="fractional_translation"),
                 line_direction=[1, -1, 0], slip_direction=[1, -1, 0],
                 slip_plane=dict(indices=hkl, offset=dot(hkl, core)), core_position=core,
                 angular_tolerance_deg=0.01, length_tolerance_angstrom=1e-6,
                 displacement_field=dict(model="isotropic_volterra", boundary="open_window", core_cutoff_angstrom=0.06,
                     assumptions="Ideal straight screw in an infinite isotropic medium; field not applied to the parent."),
                 source=dict(locator="examples/grain-boundaries/controls.py / twin_screw_definition",
                             characterization="definition"))
    return dict(host_side=side, prototype="fcc", model=model, line_length_angstrom=4.0,
                window=dict(center_fractional=core[:], half_lengths_angstrom=[4.0, 4.0, 4.0]))
