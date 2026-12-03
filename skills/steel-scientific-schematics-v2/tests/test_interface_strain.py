"""Analytic controls for registered 2D nets, frame conventions and strain policies."""
import json
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy":
        raise
    np = None

if np is not None:
    from interface_strain import (allocate_strain, calculate_applied_strain,
                                  calculate_natural_mismatch, calculate_residual_mismatch,
                                  project_interface_net)


def rotation(angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s], [s, c]])


def elastic_control():
    return {
        "A": {"biaxial_modulus_GPa": 100., "modulus_source": "synthetic modulus A",
              "thickness_angstrom": 2., "thickness_source": "synthetic thickness A"},
        "B": {"biaxial_modulus_GPa": 300., "modulus_source": "synthetic modulus B",
              "thickness_angstrom": 4., "thickness_source": "synthetic thickness B"},
        "max_abs_engineering_strain": .03}


@unittest.skipIf(np is None, "requires scientific NumPy environment")
class TensorControls(unittest.TestCase):
    def test_identical_and_square_dilation(self):
        a = np.eye(2) * 4
        for scale in (1., 1.02):
            rec = calculate_natural_mismatch(a, scale * a)
            self.assertEqual(rec["mapping_direction"], "A_to_B")
            np.testing.assert_allclose(rec["deformation_gradient_F0"], np.eye(2) * scale)
            np.testing.assert_allclose(rec["right_Cauchy_Green_tensor"], np.eye(2) * scale**2)
            np.testing.assert_allclose(rec["Green_Lagrange_strain"], np.eye(2) * (scale**2 - 1)/2)
            np.testing.assert_allclose(rec["principal_strains"], [(scale**2 - 1)/2]*2)
            np.testing.assert_allclose(rec["principal_stretches"], [scale]*2)
            self.assertAlmostEqual(rec["area_ratio"], scale**2)
            self.assertAlmostEqual(rec["area_mismatch"], scale**2 - 1)
            self.assertAlmostEqual(rec["angle_change"], 0)
            self.assertAlmostEqual(rec["reference_area_angstrom2"], 16)
            self.assertAlmostEqual(rec["target_area_angstrom2"], 16 * scale**2)
            json.dumps(rec, allow_nan=False)

    def test_anisotropic_stretch_on_oblique_net_keeps_columns_and_signs(self):
        a = np.array([[3., 1.], [.25, 2.]])
        q = rotation(.26)
        f = rotation(.41) @ q @ np.diag([.95, 1.08]) @ q.T
        b = f @ a
        rec = calculate_natural_mismatch(a, b)
        np.testing.assert_allclose(rec["deformation_gradient_F0"], f, atol=1e-14)
        np.testing.assert_allclose(rec["Green_Lagrange_strain"], (f.T @ f - np.eye(2))/2, atol=1e-14)
        np.testing.assert_allclose(rec["principal_stretches"], [.95, 1.08])
        np.testing.assert_allclose(rec["principal_strains"], (np.array([.95, 1.08])**2 - 1)/2)
        cauchy_green = np.asarray(rec["right_Cauchy_Green_tensor"])
        strain = np.asarray(rec["Green_Lagrange_strain"])
        np.testing.assert_allclose(cauchy_green, cauchy_green.T, atol=1e-14)
        np.testing.assert_allclose(strain, strain.T, atol=1e-14)
        np.testing.assert_allclose(np.linalg.eigvalsh(cauchy_green), np.square(rec["principal_stretches"]))
        np.testing.assert_allclose(np.linalg.eigvalsh(strain), rec["principal_strains"], atol=1e-14)
        self.assertAlmostEqual(np.linalg.det(cauchy_green), rec["area_ratio"]**2)
        self.assertAlmostEqual(np.trace(cauchy_green), sum(np.square(rec["principal_stretches"])))
        self.assertAlmostEqual(rec["area_mismatch"], .95 * 1.08 - 1)
        self.assertAlmostEqual(rec["scalar_summary"]["max_abs_principal_strain"], (1.08**2 - 1)/2)
        self.assertAlmostEqual(rec["angle_shear_summary"]["green_lagrange_E_xy"], (f.T @ f)[0, 1]/2)

    def test_area_preserving_shears_have_nonzero_strain(self):
        g = .4
        f = np.array([[1., g], [0., 1.]])
        rec = calculate_natural_mismatch(np.eye(2), f)
        np.testing.assert_allclose(rec["Green_Lagrange_strain"], [[0, g/2], [g/2, g*g/2]], atol=1e-14)
        self.assertAlmostEqual(rec["area_ratio"], 1)
        self.assertAlmostEqual(rec["angle_change"], -np.degrees(np.arctan(g)))
        self.assertAlmostEqual(rec["angle_shear_summary"]["twice_green_lagrange_E_xy"], g)
        symmetric = rotation(np.pi/4) @ np.diag([1.25, .8]) @ rotation(-np.pi/4)
        pure = calculate_natural_mismatch(np.eye(2), symmetric)
        self.assertAlmostEqual(pure["area_ratio"], 1)
        np.testing.assert_allclose(pure["principal_strains"], (np.array([.8, 1.25])**2 - 1)/2)
        self.assertGreater(abs(pure["angle_change"]), 1.)

    def test_rotation_only_and_common_in_plane_rotation(self):
        a = np.array([[3., 1.], [.25, 2.]])
        q = rotation(.79)
        pure = calculate_natural_mismatch(a, q @ a)
        np.testing.assert_allclose(pure["Green_Lagrange_strain"], 0, atol=1e-14)
        np.testing.assert_allclose(pure["principal_stretches"], 1, atol=1e-14)
        f = np.array([[1., .17], [.2, 1.09]])
        rec = calculate_natural_mismatch(a, f @ a)
        turned = calculate_natural_mismatch(q @ a, q @ f @ a)
        np.testing.assert_allclose(turned["deformation_gradient_F0"], q @ f @ q.T)
        np.testing.assert_allclose(turned["Green_Lagrange_strain"], q @ rec["Green_Lagrange_strain"] @ q.T)
        np.testing.assert_allclose(turned["principal_strains"], rec["principal_strains"])
        self.assertAlmostEqual(turned["angle_change"], rec["angle_change"])
        self.assertAlmostEqual(turned["area_ratio"], rec["area_ratio"])

    def test_rigid_cartesian_3d_frame_and_origin(self):
        a_rows = np.array([[3., .1, 0.], [.7, 2., 0.]])
        b_rows = np.array([[3.1, .2, 0.], [.8, 1.9, 0.]])
        qz = np.eye(3)
        qz[:2, :2] = rotation(.4)
        qx = np.eye(3)
        qx[1:, 1:] = rotation(-1.01)
        q = qx @ qz
        frame = dict(origin=[17, -5, 2.], ex=q[:, 0], ey=q[:, 1], normal=q[:, 2])
        ar = project_interface_net(a_rows @ q.T, frame=frame)
        br = project_interface_net(b_rows @ q.T, frame=frame)
        np.testing.assert_allclose(ar, a_rows[:, :2].T, atol=1e-14)
        base = calculate_natural_mismatch(project_interface_net(a_rows), project_interface_net(b_rows))
        turned = calculate_natural_mismatch(ar, br, frame=frame)
        np.testing.assert_allclose(turned["Green_Lagrange_strain"], base["Green_Lagrange_strain"])
        np.testing.assert_allclose(turned["deformation_gradient_F0"], base["deformation_gradient_F0"])
        self.assertEqual(turned["reference_frame"]["origin_angstrom"], [17, -5, 2.])
        json.dumps(turned, allow_nan=False)

    def test_basis_direction_frame_and_projection_guards(self):
        a = np.eye(2)
        invalid = ([[1, 0], [0, -1]], [[1, 2], [2, 4]], [[1, 0], [0, 1e-12]],
                   [[np.inf, 0], [0, 1]], [[np.nan, 0], [0, 1]], [[True, 0], [0, 1]],
                   [[1+2j, 0], [0, 1]], [[1, 0, 0], [0, 1, 0]], a * 1e200, a * 1e-200)
        for bad in invalid:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                calculate_natural_mismatch(a, bad)
        with self.assertRaisesRegex(ValueError, "mapping_direction"):
            calculate_natural_mismatch(a, a, mapping_direction="B_to_A")
        with self.assertRaisesRegex(ValueError, "deformation gradient"):
            calculate_natural_mismatch(np.diag([1e-5, 1]), np.diag([1, 1e-5]))
        right = dict(origin=[0, 0, 0], ex=[1, 0, 0], ey=[0, 1, 0], normal=[0, 0, 1])
        for wrong in (dict(normal=[0, 0, -1]), dict(ex=[2, 0, 0]), dict(ey=[1, 0, 0]),
                      dict(origin=[np.nan, 0, 0]), dict(origin_angstrom=[1, 0, 0])):
            with self.subTest(frame=wrong), self.assertRaises(ValueError):
                calculate_natural_mismatch(a, a, frame=dict(right, **wrong))
        with self.assertRaises(ValueError):
            project_interface_net([[1, 0, .1], [0, 1, 0]])
        with self.assertRaises(ValueError):
            project_interface_net([[0, 0, 0], [0, 1, 0]])
        with self.assertRaises(ValueError):
            calculate_applied_strain(a, a, a, a, frame={"ex": [1, 0, 0]})

    def test_extreme_finite_inputs_return_strict_json_or_value_error(self):
        a = np.eye(2)
        shape = np.array([[1.0, .55], [.4, .9]])
        with np.errstate(all="raise"):
            for scale in (1e154, 1e-154):
                with self.subTest(scale=scale):
                    rec = calculate_natural_mismatch(a, scale * shape)
                    json.dumps(rec, allow_nan=False)
                    shear = rec["angle_shear_summary"]["twice_green_lagrange_E_xy"]
                    # Arrange the division to avoid overflowing/underflowing scale**2.
                    self.assertAlmostEqual(shear / scale / scale, (shape.T @ shape)[0, 1])
                    self.assertAlmostEqual(rec["area_ratio"] / scale / scale, np.linalg.det(shape))
            # Both bases and their areas fit in float64 but the first diagonal of F.T @ F exceeds it.
            with self.assertRaises(ValueError):
                calculate_natural_mismatch(a, 1e154 * np.diag([1.5, .6]))

    def test_applied_and_residual_use_independently_supplied_post_nets(self):
        a, b = np.eye(2), np.diag([1.1, .95])
        a1, b1 = np.array([[1., .06], [0., 1.02]]), np.diag([1.08, .96])
        applied = calculate_applied_strain(a, b, a1, b1)
        residual = calculate_residual_mismatch(a1, b1)
        for side, old, new in (("A", a, a1), ("B", b, b1)):
            np.testing.assert_allclose(applied[side]["deformation_gradient_F"] @ old, new)
        np.testing.assert_allclose(residual["deformation_gradient_F_res"] @ a1, b1, atol=1e-14)
        self.assertGreater(residual["scalar_summary"]["max_abs_principal_strain"], .01)
        self.assertEqual(applied["status"], "calculated_from_supplied_bases")
        json.dumps([applied, residual], allow_nan=False)


@unittest.skipIf(np is None, "requires scientific NumPy environment")
class AllocationControls(unittest.TestCase):
    def test_fixed_sides_and_planning_status(self):
        a = np.array([[4., 1.], [0, 3.]])
        b = 1.02 * a
        for scheme, side, target in (("substrate_fixed", "A", a), ("film_fixed", "B", b)):
            result = allocate_strain(a, b, scheme)
            self.assertEqual(result["status"], "planned")
            self.assertEqual(result["reference_side"], side)
            self.assertEqual(result["applied_strain_references"], {"A": "A0", "B": "B0"})
            applied = result["planned_applied_strain"]
            np.testing.assert_allclose(applied[side]["Green_Lagrange_strain"], 0, atol=1e-14)
            np.testing.assert_allclose(result["target_basis_angstrom"], target)
            expected = (1/1.02**2 - 1)/2 if side == "A" else (1.02**2 - 1)/2
            other = "B" if side == "A" else "A"
            np.testing.assert_allclose(applied[other]["principal_strains"], expected)
            for item in (applied, result["planned_residual_mismatch"]):
                self.assertEqual(item["status"], "planned")
            json.dumps(result, allow_nan=False)

    def test_shared_midpoint_with_rotation_anisotropy_and_shear(self):
        a = np.array([[3., .4], [.2, 2.]])
        q = rotation(-.21)
        stretch = q @ np.diag([.96, 1.1]) @ q.T
        theta = 1.11
        b = rotation(theta) @ stretch @ a
        rec = allocate_strain(a, b, "geometric_shared")
        self.assertEqual(rec["reference_side"], "both")
        self.assertEqual(rec["applied_strain_references"], {"A": "A0", "B": "B0"})
        expected = rotation(theta/2) @ q @ np.diag(np.sqrt([.96, 1.1])) @ q.T @ a
        np.testing.assert_allclose(rec["target_basis_angstrom"], expected, atol=1e-14)
        other = allocate_strain(b, a, "geometric_shared")
        np.testing.assert_allclose(other["target_basis_angstrom"], expected, atol=1e-14)
        applied = rec["planned_applied_strain"]
        np.testing.assert_allclose(applied["A"]["principal_stretches"], np.sqrt([.96, 1.1]))
        np.testing.assert_allclose(applied["B"]["principal_stretches"], 1/np.sqrt([1.1, .96]))
        half_turn = allocate_strain(a, -a, "geometric_shared")
        np.testing.assert_allclose(half_turn["target_basis_angstrom"], rotation(np.pi/2) @ a, atol=1e-14)
        np.testing.assert_allclose(half_turn["planned_applied_strain"]["B"]["Green_Lagrange_strain"],
                                   0, atol=1e-14)

    def test_elastic_equibiaxial_energy_against_analytic_minimum_and_perturbations(self):
        a = np.array([[4., .7], [1., 2.]])
        s = 1.02
        data = elastic_control()
        result = allocate_strain(a, s*a, "elastic_weighted", elastic=data)
        self.assertEqual(result["reference_side"], "both")
        self.assertEqual(result["applied_strain_references"], {"A": "A0", "B": "B0"})
        model = result["elastic_model"]
        w_a, w_b = 200., 1200.
        x = (w_a + w_b*s)/(w_a + w_b)
        np.testing.assert_allclose(result["target_basis_angstrom"], x*a)
        self.assertAlmostEqual(model["engineering_strains"]["A"], x - 1)
        self.assertAlmostEqual(model["engineering_strains"]["B"], x/s - 1)
        self.assertAlmostEqual(model["energy_derivative_wrt_common_scale_GPa_angstrom3"], 0, places=9)
        def energy(scale):
            return np.linalg.det(a) * w_a * (scale-1)**2 + np.linalg.det(s*a) * w_b * (scale/s-1)**2
        self.assertAlmostEqual(model["energy_GPa_angstrom3"], energy(x))
        for dx in (-1e-4, 1e-4):
            self.assertLess(energy(x), energy(x + dx))
        self.assertEqual(model["inputs"]["A"]["modulus_source"], data["A"]["modulus_source"])
        json.dumps(result, allow_nan=False)

    def test_elastic_rejects_unsupported_loads_sources_and_invalid_regime(self):
        a = np.eye(2)
        for b in (np.diag([1.01, 1.03]), [[1, .01], [0, 1]], rotation(.02), -a):
            with self.subTest(b=b), self.assertRaisesRegex(ValueError, "aligned isotropic"):
                allocate_strain(a, b, "elastic_weighted", elastic=elastic_control())
        for key, val in (("modulus_source", " "), ("thickness_source", None), ("biaxial_modulus_GPa", -1),
                         ("biaxial_modulus_GPa", np.inf), ("thickness_angstrom", True)):
            data = elastic_control()
            data["B"][key] = val
            with self.subTest(key=key), self.assertRaises(ValueError):
                allocate_strain(a, 1.02*a, "elastic_weighted", elastic=data)
        with self.assertRaisesRegex(ValueError, "strain-validity"):
            allocate_strain(a, 1.2*a, "elastic_weighted", elastic=elastic_control())
        with self.assertRaises(ValueError):
            allocate_strain(a, a, "elastic_weighted")
        with self.assertRaises(ValueError):
            allocate_strain(a, a, "geometric_shared", elastic=elastic_control())
        with self.assertRaises(ValueError):
            allocate_strain(a, a, "unspecified")


@unittest.skipIf(np is None, "requires scientific NumPy environment")
class ColumnAngleControls(unittest.TestCase):
    @staticmethod
    def dot_angle(basis):
        """Independent scalar cosine formula. The lattice directions are columns."""
        (x1, x2), (y1, y2) = basis
        cosine = (x1 * x2 + y1 * y2) / (
            math.sqrt(x1 * x1 + y1 * y1) * math.sqrt(x2 * x2 + y2 * y2))
        return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))

    def check_angles(self, result, before, after):
        ref, target = self.dot_angle(before), self.dot_angle(after)
        angles = result["angle_shear_summary"]
        self.assertAlmostEqual(angles["reference_included_angle_deg"], ref, delta=1e-11)
        self.assertAlmostEqual(angles["target_included_angle_deg"], target, delta=1e-11)
        self.assertAlmostEqual(angles["angle_change_deg"], target - ref, delta=1e-11)
        self.assertAlmostEqual(result["angle_change"], target - ref, delta=1e-11)

    def test_orthogonal_columns_of_unequal_lengths(self):
        # Perpendicular directions in an oblique orientation relative to the axes.
        basis = [[2., -12.], [3., 8.]]
        self.assertAlmostEqual(self.dot_angle(basis), 90.)
        self.check_angles(calculate_natural_mismatch(basis, basis), basis, basis)

    def test_acute_and_obtuse_hexagonal_angles(self):
        for x, expected in ((1.5, 60.), (-1.5, 120.)):
            with self.subTest(degrees=expected):
                target = [[2., x], [0., 1.5 * math.sqrt(3.)]]
                self.assertAlmostEqual(self.dot_angle(target), expected)
                self.check_angles(calculate_natural_mismatch(np.eye(2), target), np.eye(2), target)

    def test_general_oblique_columns_under_independent_rescaling(self):
        basis = np.array([[3., -2.], [1., 4.]])
        target = basis @ np.diag([.125, 7.])
        self.assertAlmostEqual(self.dot_angle(basis), self.dot_angle(target))
        self.check_angles(calculate_natural_mismatch(basis, target), basis, target)

    def test_unequal_row_and_column_norms_expose_transposition(self):
        target = np.array([[40., 30.], [.25, 2.5]])
        self.assertGreater(abs(self.dot_angle(target) - self.dot_angle(target.T)), 30.)
        self.check_angles(calculate_natural_mismatch(np.eye(2), target), np.eye(2), target)

    def test_simple_shear_sign_and_angle(self):
        for shear in (-.25, .25):
            with self.subTest(shear=shear):
                target = [[1., shear], [0., 1.]]
                self.check_angles(calculate_natural_mismatch(np.eye(2), target), np.eye(2), target)
                self.assertAlmostEqual(self.dot_angle(target), 90. - math.degrees(math.atan(shear)))

    def test_anisotropic_stretch_changes_oblique_angle(self):
        basis = np.array([[3., -2.], [1., 4.]])
        target = np.diag([1.3, .6]) @ basis
        self.assertGreater(self.dot_angle(target) - self.dot_angle(basis), 30.)
        self.check_angles(calculate_natural_mismatch(basis, target), basis, target)

    def test_rigid_rotation_of_both_directions(self):
        basis = np.array([[3., -2.], [1., 4.]])
        rotated = rotation(.713) @ basis
        self.check_angles(calculate_natural_mismatch(basis, rotated), basis, rotated)
        self.assertAlmostEqual(self.dot_angle(rotated), self.dot_angle(basis))

    def test_pre_and_post_angles_in_applied_and_residual_reports(self):
        a0 = [[4., 1.], [0., 3.]]
        b0 = [[3., -1.], [1., 4.]]
        a1 = [[4., .5], [0., 3.]]
        b1 = [[3.8, .25], [.1, 2.9]]
        applied = calculate_applied_strain(a0, b0, a1, b1)
        self.check_angles(applied["A"], a0, a1)
        self.check_angles(applied["B"], b0, b1)
        self.check_angles(calculate_residual_mismatch(a1, b1), a1, b1)

    def test_coherent_candidate_reports_against_the_column_dot_oracle(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "interface-validation"
        candidates = json.loads((example / "diagnostic.json").read_bytes())["provider"]["candidates"]
        self.assertEqual(len(candidates), 14)
        for candidate in candidates:
            with self.subTest(candidate=candidate["candidate_id"]):
                natural = candidate["natural_mismatch"]
                self.check_angles(natural, natural["A0"], natural["B0"])
                applied = candidate["applied_strain"]
                for side in ("A", "B"):
                    self.check_angles(applied[side], applied[side + "0"], applied[side + "1"])
                residual = candidate["residual_mismatch"]
                self.check_angles(residual, residual["A1"], residual["B1"])

    def test_invalid_basis_is_rejected_before_reporting_angles(self):
        for bad in ([[0., 1.], [0., 2.]], [[1., 2.], [2., 4.]], [[1., 0.], [0., -1.]],
                    [[1., math.nan], [0., 1.]], [[1., 0.], [math.inf, 1.]], [[1.], [0.]]):
            with self.subTest(basis=bad), self.assertRaises(ValueError):
                calculate_natural_mismatch(np.eye(2), bad)


if __name__ == "__main__":
    unittest.main()
