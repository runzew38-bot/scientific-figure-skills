"""Numeric controls for the scene transform, named anchors and panel viewport map."""
import math
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from geometry_engine import (
    Affine, GeometryError, anchor_position, compose_transform, figure_to_panel,
    panel_to_figure, transform_anchor, transform_point,
)


def transform(**changes):
    return dict({"scale": [1, 1], "rotate_deg": 0, "pivot": [0, 0], "translate": [0, 0]}, **changes)


class GeometryTests(unittest.TestCase):
    def assertPointClose(self, actual, expected):
        for x, y in zip(actual, expected, strict=True):
            self.assertTrue(math.isclose(x, y, rel_tol=1e-10, abs_tol=1e-10), (actual, expected))

    def test_identity_translation_and_direction_of_positive_rotation(self):
        self.assertEqual(transform_point((3, -1), transform()), (3, -1))
        self.assertEqual(transform_point((3, -1), transform(translate=(2, 5))), (5, 4))
        for degrees, result in [(90, (0, 1)), (-90, (0, -1)), (180, (-1, 0)), (450, (0, 1))]:
            self.assertEqual(transform_point((1, 0), transform(rotate_deg=degrees)), result)

    def test_pivot_nonuniform_scale_rotate_then_translate(self):
        t = transform(pivot=(1, 2), scale=(2, 3), rotate_deg=90, translate=(10, -4))
        self.assertEqual(transform_point((1, 2), t), (11, -2))
        # Offset (2, 3) scales to (4, 9) then rotates to (-9, 4).
        self.assertEqual(transform_point((3, 5), t), (2, 2))
        self.assertEqual(compose_transform(t).inverse().apply((2, 2)), (3, 5))

    def test_composition_and_reverse_order_inverse(self):
        first = compose_transform(transform(scale=(2, 3), translate=(1, 2)))
        second = compose_transform(transform(rotate_deg=90, translate=(4, 0)))
        p = (3, -5)
        combined = first.then(second)
        self.assertEqual(combined.apply(p), second.apply(first.apply(p)))
        self.assertNotEqual(combined.apply(p), second.then(first).apply(p))
        self.assertPointClose(combined.inverse().apply(combined.apply(p)), p)

    def test_seeded_roundtrips_and_independent_formula(self):
        rng = random.Random(7020)
        for _ in range(80):
            p, pivot, shift = [tuple(rng.uniform(-50, 50) for _ in range(2)) for _ in range(3)]
            sx, sy = (rng.uniform(.2, 6) for _ in range(2))
            angle = rng.uniform(-700, 700)
            matrix = compose_transform(transform(pivot=pivot, scale=(sx, sy), rotate_deg=angle, translate=shift))
            local = complex((p[0] - pivot[0]) * sx, (p[1] - pivot[1]) * sy)
            theta = math.radians(angle)
            expected = complex(*pivot) + complex(*shift) + local * complex(math.cos(theta), math.sin(theta))
            self.assertPointClose(matrix.apply(p), (expected.real, expected.imag))
            self.assertPointClose(matrix.inverse().apply(matrix.apply(p)), p)

    def test_singular_axes_bad_points_and_nonfinite_values(self):
        for scale in [(0, 1), (1, -1), (float("nan"), 1), (1e-320, 1)]:
            with self.subTest(scale=scale), self.assertRaises(GeometryError):
                compose_transform(transform(scale=scale))
        with self.assertRaises(GeometryError):
            Affine(1, 2, 2, 4)
        for p in [(1,), (0, 0, 0), (True, 0), (10**400, 0), ("1", 2), (math.inf, 0), (1, math.nan)]:
            with self.subTest(p=p), self.assertRaises(GeometryError):
                transform_point(p, transform())
        for field, value in [("rotate_deg", math.inf), ("pivot", [0, math.nan]), ("translate", [math.inf, 0])]:
            with self.assertRaises(GeometryError):
                compose_transform(transform(**{field: value}))

    def test_rejects_intermediate_overflow(self):
        with self.assertRaises(GeometryError):
            Affine(a=1e308).apply((8, 5))
        with self.assertRaises(GeometryError):
            Affine(a=1e308).then(Affine(a=1e308))
        with self.assertRaises(GeometryError):
            compose_transform(transform(pivot=[1e308, 0], scale=[100, 1]))

    def test_inverse_of_extreme_but_representable_scales(self):
        for scale in (1e200, 1e-200):
            matrix = Affine(a=scale, d=scale)
            self.assertPointClose(matrix.inverse().apply(matrix.apply((1, -2))), (1, -2))

    def test_inverse_pair_at_binary64_boundary(self):
        matrix = Affine(a=sys.float_info.max)
        reverse = matrix.inverse()
        self.assertEqual(reverse.inverse(), matrix)
        self.assertPointClose(reverse.apply(matrix.apply((1, 0))), (1, 0))

    def test_default_instance_and_unregistered_component(self):
        t = transform(scale=[2, 3], translate=[1, 1])
        shape = {"id": "sample", "node_type": "component", "geometry": {"component": "x", "component_version": "2"},
                 "transform": t, "anchors": {"tip": [2, 2]}}
        defaults = {"origin": [0, 0], "tip": [9, 9]}
        registry = {("x", "2"): {"default_anchors": defaults}}
        self.assertEqual(anchor_position(shape, "tip", registry), (5, 7))
        self.assertEqual(anchor_position(shape, "origin", registry), (1, 1))
        self.assertEqual(transform_anchor(shape["anchors"], "tip", t, default_anchors=defaults), (5, 7))
        self.assertEqual(defaults["tip"], [9, 9])
        with self.assertRaisesRegex(GeometryError, "missing anchor"):
            anchor_position(shape, "unknown", registry)
        with self.assertRaisesRegex(GeometryError, "unregistered"):
            anchor_position(shape, "tip", {})

    def test_multiple_viewports_and_inverse(self):
        scene = {"panel_canvas": {"width_mm": 80, "height_mm": 40}}
        for x, y, s in [(4, 4, .5), (48, 28, .5), (1, 2, 2)]:
            vp = {"x_mm": x, "y_mm": y, "width_mm": 80 * s, "height_mm": 40 * s}
            self.assertEqual(panel_to_figure(scene, vp, [20, 30]), (x + 20 * s, y + 30 * s))
            self.assertEqual(figure_to_panel(scene, vp, (x + 20 * s, y + 30 * s)), (20, 30))

    def test_invalid_viewports_in_both_directions(self):
        scene = {"panel_canvas": {"width_mm": 80, "height_mm": 40}}
        vp = {"x_mm": 1, "y_mm": 2, "width_mm": 40, "height_mm": 20}
        for fn in (panel_to_figure, figure_to_panel):
            for field, value in [("height_mm", 21), ("width_mm", 0), ("x_mm", math.nan), ("height_mm", math.inf)]:
                with self.assertRaises(GeometryError):
                    fn(scene, dict(vp, **{field: value}), (0, 0))
            with self.assertRaises(GeometryError):
                fn({"panel_canvas": {"width_mm": 0, "height_mm": 1}}, vp, (1, 2))
