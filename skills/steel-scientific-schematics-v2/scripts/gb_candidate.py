"""Generate unrelaxed CSL bicrystal candidates from an ordered conventional cubic cell.

Side A is the pymatgen top grain and side B is the bottom grain. Lattice vectors
are rows; a reported affine matrix acts on a Cartesian column vector.
"""
import math
from collections import Counter
from importlib.metadata import version
from numbers import Integral, Real


def _indices(values, name):
    values = tuple(values)
    if len(values) != 3 or not all(isinstance(v, Integral) and not isinstance(v, bool) for v in values):
        raise ValueError(f"{name} must have three integer indices")
    divisor = math.gcd(*values)
    if not divisor:
        raise ValueError(f"{name} must be nonzero")
    return tuple(int(v // divisor) for v in values)


def _finite(value, name):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def _parent_basis(parent):
    """Bind input site properties to the authoritative M3.1 coordinates by ID."""
    import numpy as np

    source, record = parent["structure"], parent["record"]
    lattice = source.lattice.matrix
    if not all(record["pbc"]) or not source.is_ordered:
        raise ValueError("CSL generator requires a fully periodic, ordered parent")
    gram = lattice @ lattice.T
    if np.linalg.det(lattice) <= 0 or not np.allclose(gram, np.eye(3) * gram[0, 0], atol=1e-8, rtol=1e-8):
        raise ValueError("CSL generator requires a right-handed conventional cubic cell")
    if not np.allclose(record["lattice_vectors"], lattice, atol=1e-8, rtol=0):
        raise ValueError("Parent basis differs between the M3.1 record and the pymatgen structure")
    records = {entry["atom_id"]: entry for entry in record["atomic_sites"]}
    basis = {}
    for site in source:
        atom_id = site.properties.get("parent_atom")
        if not isinstance(atom_id, str) or atom_id not in records or atom_id in basis:
            raise ValueError("Missing, repeated or unregistered stable parent atom ID")
        entry = records[atom_id]
        frac = np.asarray(entry["fractional_coordinates"], dtype=float)
        difference = site.frac_coords - frac
        if np.linalg.norm((difference - np.rint(difference)) @ lattice) > 1e-7:
            raise ValueError(f"Parent coordinates disagree for {atom_id}")
        species = entry["species"]
        if (len(species) != 1 or species[0]["occupancy"] != 1 or
                species[0]["element"] != site.specie.symbol):
            raise ValueError(f"Parent element/occupancy disagrees for {atom_id}")
        basis[atom_id] = (site.specie, frac)
    if len(records) != len(record["atomic_sites"]) or set(records) != set(basis):
        raise ValueError("M3.1 and pymatgen parent identities disagree")
    return lattice, basis


def _candidates(source_fractional, species, basis, source_lattice, tolerance):
    """Enumerate every same-species parent at an integer lattice translation."""
    import numpy as np

    matches = []
    for atom_id, (parent_species, origin) in basis.items():
        if parent_species != species:
            continue
        delta = source_fractional - origin
        # The accepted tolerance is < half the minimum singular value of L.
        # Therefore each possible integral solution is unique for this parent ID.
        image = np.rint(delta).astype(int)
        residual = float(np.linalg.norm((delta - image) @ source_lattice))
        if residual <= tolerance:
            matches.append(dict(parent_atom_id=atom_id, image_shift=image.tolist(), residual_angstrom=residual))
    return matches


def _side_transforms(generator, structure, bicrystal, settings, shift):
    """Replay upstream lattice/translation operations without pairing its site arrays."""
    import numpy as np
    from pymatgen.core.interface import fix_pbc

    t1, t2 = generator.get_trans_mat(
        r_axis=settings["axis_reduced"], angle=settings["angle"], normal=False, trans_cry=np.eye(3),
        lat_type="c", ratio=None, surface=settings["plane_reduced"], max_search=settings["max_search"],
        quick_gen=False,
    )
    a_unit = fix_pbc(structure * t1)
    b_unit = fix_pbc(structure * t2, a_unit.lattice.matrix)
    expansion = np.diag([1, 1, settings["expand_times"]])
    top = fix_pbc(a_unit * expansion)
    bottom = fix_pbc(b_unit * expansion)
    half = top.lattice.matrix
    whole = bicrystal.lattice.matrix
    if not np.allclose(whole, np.diag([1, 1, 2]) @ half, atol=1e-8, rtol=0):
        raise ValueError("Output cell disagrees with the two expanded no-vacuum grains")
    # gb_from_parameters aligns the exposed layer edges before applying ab_shift.
    c_adjust = float((bottom.frac_coords[:, 2].max() - top.frac_coords[:, 2].max()) / 2)
    translation_a = half[2] * (1 + c_adjust) + np.asarray(shift) @ whole[:2]
    transforms = {}
    for side, integer_matrix, translation in (("A", t1, translation_a), ("B", t2, np.zeros(3))):
        unit_matrix = np.asarray(integer_matrix, dtype=int)
        if not np.array_equal(unit_matrix, integer_matrix):
            raise ValueError("Nonintegral CSL transform")
        supercell = expansion @ unit_matrix
        rotation = np.linalg.solve(supercell @ structure.lattice.matrix, half).T
        if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-8, rtol=0) or np.linalg.det(rotation) <= 0:
            raise ValueError("CSL transform is not a proper rigid orientation")
        transforms[side] = dict(
            matrix=rotation.tolist(), orientation=rotation.tolist(), translation_angstrom=translation.tolist(),
            supercell_matrix=supercell.tolist(), unit_supercell_matrix=unit_matrix.tolist(),
            full_period_matrix=(np.diag([1, 1, 2]) @ supercell).tolist(),
        )
    return transforms, c_adjust


def _oriented_plane(hkl, rotation, lattice, normal):
    """Choose the sign of an unoriented Miller plane to match the output normal."""
    import numpy as np

    cart = np.asarray(rotation) @ np.linalg.solve(lattice, hkl)
    alignment = np.dot(cart, normal) / np.linalg.norm(cart)
    if abs(abs(alignment) - 1.0) > 1e-8:
        raise ValueError("Reported parent Miller plane disagrees with the actual bicrystal plane")
    return [int(index if alignment > 0 else -index) for index in hkl]


def generate_grain_boundary_candidate(
    parent, *, interface_id, interface_revision, axis, angle, plane, expand_times=2, max_search=20,
    ab_shift=(0.0, 0.0), rm_ratio=0.0, vacuum_thickness=0.0, normal=False, quick_gen=False, ratio=None,
    symprec=1e-5, angle_tolerance=0.01, tol_coi=1e-8, lineage_tolerance_angstrom=2e-5,
):
    """Run pymatgen and recover source identities for the actual wrapped output.

    This adapter supports conventional cubic, fully periodic, ordered cells and
    the minimal CSL construction. Nonzero merge thresholds and vacuum have no
    implemented deletion/image accounting here and are rejected before generation.
    Candidate residuals allow for pymatgen.fix_pbc's fractional rounding.
    """
    if _finite(rm_ratio, "rm_ratio") != 0:
        raise ValueError("Only rm_ratio=0 supports validated deletion accounting")
    if _finite(vacuum_thickness, "vacuum_thickness") != 0:
        raise ValueError("This periodic CSL provider requires vacuum_thickness=0")
    if normal is not False or quick_gen is not False or ratio is not None:
        raise ValueError("This conventional cubic CSL provider supports normal=False, quick_gen=False, ratio=None")
    for name, value in (("expand_times", expand_times), ("max_search", max_search)):
        if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    if not all(isinstance(v, str) and v.strip() for v in (interface_id, interface_revision)):
        raise ValueError("Interface ID and revision must be non-empty strings")
    axis, plane = tuple(axis), tuple(plane)
    reduced_axis, reduced_plane = _indices(axis, "axis"), _indices(plane, "plane")
    angle = _finite(angle, "angle")
    shift = tuple(_finite(v, "ab_shift") for v in ab_shift)
    if len(shift) != 2:
        raise ValueError("ab_shift must contain two in-plane fractional components")
    for name, value in (("symprec", symprec), ("angle_tolerance", angle_tolerance),
                        ("tol_coi", tol_coi), ("lineage_tolerance_angstrom", lineage_tolerance_angstrom)):
        if _finite(value, name) <= 0:
            raise ValueError(f"{name} must be positive")

    import numpy as np
    from pymatgen.core.interface import GrainBoundaryGenerator
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    from scipy.spatial.transform import Rotation

    lattice, basis = _parent_basis(parent)
    if lineage_tolerance_angstrom >= np.linalg.svd(lattice, compute_uv=False).min() / 2:
        raise ValueError("Lineage tolerance permits multiple lattice images per source site")
    source = parent["structure"]
    generator = GrainBoundaryGenerator(source.copy(), symprec=symprec, angle_tolerance=angle_tolerance)
    # pymatgen uses its default analyzer (not its constructor tolerances) when
    # choosing the conventional-to-primitive cubic matrix inside gb_from_parameters.
    conventional = SpacegroupAnalyzer(source).get_conventional_standard_structure()
    if generator.lat_type != "c" or not math.isclose(source.volume / conventional.volume, 1.0, abs_tol=1e-6):
        raise ValueError("Only an ordered conventional cubic parent with matching conventional volume is supported")
    settings = dict(
        axis=list(map(int, axis)), angle=angle, plane=list(map(int, plane)), angle_unit="degree",
        axis_reduced=list(reduced_axis), plane_reduced=list(reduced_plane), expand_times=int(expand_times),
        max_search=int(max_search), ab_shift=list(shift), rm_ratio=0.0, vacuum_thickness=0.0, normal=False,
        quick_gen=False, ratio=None, symprec=float(symprec), angle_tolerance=float(angle_tolerance),
        tol_coi=float(tol_coi), lineage_tolerance_angstrom=float(lineage_tolerance_angstrom),
        pymatgen_version=version("pymatgen"), pymatgen_core_version=version("pymatgen-core"),
        spglib_version=version("spglib"), source_sha256=parent["sha256"],
    )
    result = generator.gb_from_parameters(
        reduced_axis, angle, plane=reduced_plane, expand_times=int(expand_times), max_search=int(max_search),
        ab_shift=shift, rm_ratio=0.0, vacuum_thickness=0.0, normal=False, quick_gen=False,
        ratio=None, tol_coi=tol_coi,
    )
    transforms, c_adjust = _side_transforms(generator, source, result, settings, shift)
    normal_cart = np.cross(*result.lattice.matrix[:2])
    normal_cart /= np.linalg.norm(normal_cart)
    axis_cart = reduced_axis @ lattice
    axis_cart /= np.linalg.norm(axis_cart)
    requested_rotation = Rotation.from_rotvec(axis_cart * math.radians(angle)).as_matrix()
    if not np.allclose(transforms["B"]["orientation"], requested_rotation, rtol=0, atol=1e-7):
        raise ValueError("Realized grain rotation differs from the requested axis and angle")
    plane_a = _oriented_plane(result.gb_plane, transforms["A"]["orientation"], lattice, normal_cart)
    plane_b = _oriented_plane(result.join_plane, transforms["B"]["orientation"], lattice, normal_cart)
    labels = {"top": "A", "top_incident": "A", "bottom": "B", "bottom_incident": "B"}
    sites = []
    inverse_bases = {
        side: np.linalg.inv(lattice @ np.asarray(transform["matrix"]).T) for side, transform in transforms.items()
    }
    for site in result:
        label = site.properties.get("grain_label")
        if label not in labels:
            raise ValueError(f"Missing or unknown grain label {label!r}; a merged site cannot be traced")
        side = labels[label]
        source_frac = (site.coords - transforms[side]["translation_angstrom"]) @ inverse_bases[side]
        candidates = _candidates(source_frac, site.specie, basis, lattice, lineage_tolerance_angstrom)
        sites.append(dict(side=side, candidates=candidates, source_label=label,
                          operation="integer parent image followed by rigid side transform"))
    counts = Counter(entry["side"] for entry in sites)
    for side, transform in transforms.items():
        expected = len(source) * abs(round(np.linalg.det(transform["supercell_matrix"])))
        if counts[side] != expected:
            raise ValueError(f"Unexpected {side} site count after upstream merge step: {counts[side]} vs {expected}")

    settings.update(
        pymatgen_gb_plane=list(map(int, result.gb_plane)), pymatgen_join_plane=list(map(int, result.join_plane)),
        axis_cartesian_unit=axis_cart.tolist(), pymatgen_c_adjust_fraction_of_half_c=c_adjust,
        sigma=int(result.sigma), sigma_from_site_prop=int(result.sigma_from_site_prop),
        deletion_policy="pymatgen merge_sites(mode=delete, tol=0); verified both generated side counts",
        plane_convention="Both returned parent Miller planes point toward the shared Cartesian normal.",
        periodic_boundaries_per_cell=2, parent_lattice_vectors_angstrom=lattice.tolist(),
        output_lattice_vectors_angstrom=result.lattice.matrix.tolist(),
        supercell_convention="Per side, supercell_matrix gives the expanded half cell in integer parent rows; "
                            "full_period_matrix gives the full output cell in that rotated parent basis.",
    )
    return dict(structure=result, sites=sites, transforms=transforms, normal=normal_cart.tolist(),
                interface_id=interface_id, interface_revision=interface_revision, plane_a=plane_a, plane_b=plane_b,
                translation=transforms["A"]["translation_angstrom"],
                termination={"selection": "pymatgen wrapped oriented-cell cut and edge alignment",
                             "chemical_termination": "unknown"},
                parameters=settings, sigma=settings["sigma"], deletion_log=[])
