"""Grammar, normalization and diagnostics against explicit SVG path-data examples."""
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from svg_path import PathDataError, parse_path, path_validator, validate_path


class SVGPathTests(unittest.TestCase):
    def test_all_commands_absolute_and_relative(self):
        absolute = ("M10 20 L12 23 H15 V25 C16 27 18 29 20 31 S24 33 26 35 "
                    "Q27 36 29 38 T32 40 A5 7 -45 0 1 37 46 Z")
        relative = ("m10 20 l2 3 h3 v2 c1 2 3 4 5 6 s4 2 6 4 "
                    "q1 1 3 3 t3 2 a5 7 -45 0 1 5 6 z")
        segments = parse_path(absolute)
        self.assertEqual(segments, parse_path(relative))
        self.assertEqual([s.command for s in segments], list("MLLLCCQQAZ"))
        self.assertEqual([s.end for s in segments], [
            (10, 20), (12, 23), (15, 23), (15, 25), (20, 31), (26, 35),
            (29, 38), (32, 40), (37, 46), (10, 20),
        ])
        self.assertEqual(segments[5].args, (22, 33, 24, 33, 26, 35))
        self.assertEqual(segments[7].args, (31, 40, 32, 40))
        self.assertEqual(segments[8].args, (5, 7, -45, 0, 1, 37, 46))
        for first, second in zip(segments, segments[1:]):
            self.assertEqual(first.end, second.start)

    def test_implicit_repetition_for_every_parameterized_command(self):
        groups = {"M": "1 2", "L": "1 2", "H": "3", "V": "4", "C": "1 2 3 4 5 6",
                  "S": "1 2 3 4", "Q": "1 2 3 4", "T": "1 2", "A": "1 2 45 1 0 3 4"}
        for cmd, group in groups.items():
            for letter in (cmd, cmd.lower()):
                repeat = {"M": "L", "m": "l"}.get(letter, letter)
                with self.subTest(cmd=letter):
                    first = f"M3 4{letter}{group}"
                    self.assertEqual(parse_path(f"{first}, {group}"), parse_path(f"{first}{repeat}{group}"))
        self.assertEqual(parse_path("m1 1 2 3 3 5")[-1].end, (6, 9))

    def test_subpaths_and_post_close_current_point(self):
        segments = parse_path("M2 3l5 7z l1 2 m3 4 l5 6 z z")
        self.assertEqual([s.end for s in segments], [
            (2, 3), (7, 10), (2, 3), (3, 5), (6, 9), (11, 15), (6, 9), (6, 9)])
        self.assertFalse(validate_path("M0 0 z 1 2"))

    def test_smooth_reflection_chains_and_resets(self):
        segments = parse_path("M1 1S2 2 3 3S5 5 6 6T7 7T8 8Z T2 2")
        self.assertEqual([s.args[:2] for s in segments[1:5]], [(1, 1), (4, 4), (6, 6), (8, 8)])
        self.assertEqual(segments[-1].args[:2], (1, 1))
        segments = parse_path("M0 0Q4 8 10 10S12 12 13 13")
        self.assertEqual(segments[-1].args[:2], (10, 10))

    def test_decimal_sign_exponent_and_wsp(self):
        segments = parse_path("\fM+.5-.25e1\tL1e+2-2E-2\r\nL0.6.5 \f")
        self.assertEqual([s.end for s in segments], [(.5, -2.5), (100, -.02), (.6, .5)])
        self.assertEqual(parse_path("M1e308 1e-308")[0].end, (1e308, 1e-308))

    def test_arc_compact_flags_and_zero_radii(self):
        for large in (0, 1):
            for sweep in (0, 1):
                data = f"M0 0a0,5,-30 {large}{sweep}.5-2"
                self.assertEqual(parse_path(data)[1].args, (0, 5, -30, large, sweep, .5, -2))
        self.assertEqual(parse_path("M0 0 A1 2 3 0110 20")[1].end, (10, 20))

    def test_arc_normalizes_each_radius_for_absolute_and_relative_commands(self):
        for command, end in (("A", (-3, -4)), ("a", (7, 16))):
            for rx, ry in ((-1, 2), (1, -2), (-1, -2)):
                with self.subTest(command=command, rx=rx, ry=ry):
                    segment = parse_path(f"M10 20{command}{rx} {ry} -30 01-3-4")[1]
                    self.assertEqual(segment.args, (1, 2, -30, 0, 1, *end))
                    self.assertEqual(segment.end, end)

    def test_arc_negative_zero_and_underflow_become_positive_zero(self):
        for literal in ("-0", "-0.0", "-1e-999"):
            with self.subTest(literal=literal):
                arc = parse_path(f"M0 0A{literal} {literal} 0 0 1 3 4")[1]
                for radius in arc.args[:2]:
                    self.assertEqual(radius, 0.0)
                    self.assertEqual(math.copysign(1.0, radius), 1.0)

    def test_arc_preserves_nonzero_subnormal_radius(self):
        arc = parse_path("M0 0a-5e-324 -5e-324 0 1 0 3 4")[1]
        self.assertEqual(arc.args[:2], (math.ulp(0.0), math.ulp(0.0)))

    def test_arc_negative_radii_do_not_relax_flag_grammar(self):
        for command in ("A", "a"):
            for flags in ("2 0", "0 2", "+1 0", "0 -1", "0.0 1"):
                with self.subTest(command=command, flags=flags):
                    with self.assertRaisesRegex(PathDataError, "expected arc flag 0 or 1"):
                        parse_path(f"M0 0{command}-1 -2 0 {flags} 3 4")

    def test_arc_rejects_bad_radii_flags_and_missing_fields(self):
        for arc in ("-1e999 2 0 0 1 3 4", "1 -1e999 0 0 1 3 4", "1 2 0 2 0 3 4",
                    "1 2 0 0 -1 3 4", "1 2 0 0.0 0 3 4", "1 2 0 +1 1 3 4",
                    "1 2 0 1 1 3", "1 2 0 11", "1 2 0 1,,1 3 4"):
            with self.subTest(arc=arc):
                self.assertFalse(validate_path("M0 0A" + arc))

    def test_rejects_incomplete_group_for_each_command(self):
        for cmd, arity in {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4,
                           "Q": 4, "T": 2, "A": 7}.items():
            for count in range(arity):
                with self.subTest(cmd=cmd, count=count):
                    data = "M1 1" + cmd + " ".join(["0"] * count)
                    self.assertFalse(validate_path(data))
                    with self.assertRaises(PathDataError):
                        parse_path(data)

    def test_rejects_lexical_errors_and_junk_after_valid_prefix(self):
        for data in ("Z", "l1 2", "M,1 2", "M1,,2", "M1 2,", "M1 2, L3 4",
                     "M1 2X3 4", "M1 2L3 4!", "M1 2/", "M١ 2", "M1\u00a02", "M1\v2",
                     "M. 2", "M1. 2", "M1.e2 0", "M1e 0", "M1e+ 2", "M--1 3",
                     "M1 2 z,", "none", "<path d='M1 2'/>", None, 42):
            with self.subTest(data=data):
                self.assertFalse(validate_path(data))
                self.assertFalse(path_validator(data))

    def test_non_finite_input_and_derived_control_points(self):
        for data in ("MNaN 0", "M0 Infinity", "M1e999 0", "M0 0 A1e999 1 0 1 1 2 3",
                     "M1e308 1 l1e308 0", "M0 0Q-1e308 0 1e308 0T0 0"):
            with self.subTest(data=data):
                self.assertFalse(validate_path(data))

    def test_offset_and_no_prefix_only_result(self):
        for data, offset in [("M0 0L1", 6), ("M0 0X", 4), ("M0 0A1 2 0 1 9 3 4", 13)]:
            with self.subTest(data=data), self.assertRaises(PathDataError) as caught:
                parse_path(data)
            self.assertEqual(caught.exception.offset, offset)

    def test_empty_data_and_nonempty_scene_contract(self):
        for data in ("", "\r\t\n\f "):
            self.assertEqual(parse_path(data), ())
            self.assertTrue(validate_path(data))
            self.assertFalse(path_validator(data))
        self.assertTrue(path_validator("M0 0"))
        self.assertTrue(path_validator("M1 2 z"))

    def test_long_repeated_path_consumes_last_group_and_trailing_character(self):
        data = "M1 2l" + "1-1 " * 2048
        segments = parse_path(data)
        self.assertEqual(len(segments), 2049)
        self.assertEqual(segments[-1].end, (2049, -2046))
        with self.assertRaises(PathDataError) as caught:
            parse_path(data + "?")
        self.assertEqual(caught.exception.offset, len(data))
