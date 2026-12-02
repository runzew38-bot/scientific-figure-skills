"""Synthetic regression of fonts, render diagnostics and non-destructive export."""
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
import warnings

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from PIL import Image

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / 'scripts'))
import style_presets
import figure_export
import render_qa


def load_shared():
    adapter_path = SKILL / 'scripts/font_support.py'
    spec = importlib.util.spec_from_file_location('test_steel_font_adapter', adapter_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.shared_font_module()


class FigureFoundationTests(unittest.TestCase):
    def tearDown(self):
        plt.close('all')

    def test_single_shared_implementation_is_recorded(self):
        with style_presets.style_context('steel') as report:
            probe = report['font_probe']
            self.assertEqual(probe['implementation']['version'], '0.1.0')
            self.assertEqual(Path(probe['implementation']['path']).name, 'font_support.py')
            self.assertEqual(probe['implementation']['sha256'], hashlib.sha256(Path(probe['implementation']['path']).read_bytes()).hexdigest())
            self.assertNotEqual(Path(probe['implementation']['path']), SKILL / 'scripts/font_support.py')

    def test_missing_font_is_not_certified(self):
        report = load_shared().probe_fonts('材料', candidates=['__certainly_no_such_font__'])
        self.assertEqual(report['status'], 'no_font_found')
        self.assertEqual(set(report['missing_characters']), set('材料'))
        self.assertIsNone(report['selected_path'])

    def test_empty_probe_and_invalid_font_input(self):
        self.assertEqual(load_shared().probe_fonts('A', candidates=[])['status'], 'no_font_found')
        with self.assertRaises((TypeError, ValueError)):
            load_shared().probe_fonts(['材料'])
        with self.assertRaises(ValueError):
            load_shared().probe_fonts('A', candidates=[''])

    def test_actual_mixed_language_rendering(self):
        text = '合成数据 应力 应变 κ γ σ − ± MPa'
        with style_presets.style_context('steel', font_text=text) as report:
            with warnings.catch_warnings(record=True) as records:
                warnings.simplefilter('always')
                fig, ax = plt.subplots()
                ax.plot([0, 1], [0, 1], label=text)
                ax.legend(); ax.set_xlabel('应变'); ax.set_ylabel('应力')
                fig.canvas.draw()
            glyphs = [str(w.message) for w in records if 'glyph' in str(w.message).casefold()]
            if report['font_probe']['status'] == 'ready':
                self.assertEqual(glyphs, [])
            else:
                self.assertTrue(report['font_probe']['missing_characters'])
                self.assertTrue(glyphs)

    def test_mathtext_and_greek_do_not_change_data(self):
        with style_presets.style_context('steel', font_text='κ γ σ − MPa'):
            fig, ax = plt.subplots()
            line, = ax.plot([0, 1, 2], [0, 10, 0])
            ax.set_xlabel(r'$\sigma_\gamma\;(\mathrm{MPa})$')
            report = render_qa.audit_rendered_figure(fig)
            self.assertTrue(report['coverage']['draw_succeeded'])
            self.assertFalse(report['scientific_certification'])
            self.assertEqual(list(line.get_ydata()), [0, 10, 0])

    def test_rc_context_restores_on_exception(self):
        before = dict(matplotlib.rcParams)
        with self.assertRaises(RuntimeError):
            with style_presets.style_context('steel'):
                raise RuntimeError('synthetic failure')
        self.assertEqual(dict(matplotlib.rcParams), before)

    def test_style_template_omits_private_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            p = style_presets.create_style_template(Path(temp) / 'style.mplstyle')
            parsed = matplotlib.rc_params_from_file(p, fail_on_error=True)
            self.assertNotIn('_font_probe', parsed)
            self.assertEqual(parsed['savefig.bbox'], None)

    def test_exact_canvas_and_separate_gray_preview(self):
        with tempfile.TemporaryDirectory() as temp:
            fig, ax = plt.subplots(figsize=(3.5, 2.5))
            line, = ax.plot([0, 1, 2], [0, 10, 0], color='red')
            before_rc = dict(matplotlib.rcParams)
            report = figure_export.export_figure(fig, Path(temp) / 'first', formats=['png', 'svg'], dpi=150, grayscale_preview=True, write_manifest=True)
            self.assertEqual(len(report['outputs']), 2)
            self.assertEqual(len(report['previews']), 1)
            with Image.open(Path(temp) / 'first.png') as primary:
                self.assertEqual(primary.size, (525, 375))
                self.assertEqual(primary.mode, 'RGBA')
            with Image.open(Path(temp) / 'first.gray.png') as gray:
                self.assertEqual(gray.size, (525, 375))
                self.assertIn(gray.mode, ['L', 'LA'])
            primary = Path(temp) / 'first.png'
            self.assertEqual(hashlib.sha256(primary.read_bytes()).hexdigest(), report['previews'][0]['source_sha256'])
            self.assertEqual(list(line.get_ydata()), [0, 10, 0])
            self.assertEqual(dict(matplotlib.rcParams), before_rc)

    def test_gray_does_not_change_primary_color_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            fig, ax = plt.subplots(figsize=(3, 2))
            ax.plot([0, 1], [0, 1], color='blue')
            a = figure_export.export_figure(fig, Path(temp) / 'plain', formats=['png'], dpi=100)
            b = figure_export.export_figure(fig, Path(temp) / 'withgray', formats=['png'], dpi=100, grayscale_preview=True)
            self.assertEqual(Path(a['outputs'][0]['path']).read_bytes(), Path(b['outputs'][0]['path']).read_bytes())

    def test_gray_preflight_prevents_partial_primary_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)
            (dest / 'existing.gray.png').write_bytes(b'sentinel')
            fig, ax = plt.subplots()
            ax.plot([0, 1])
            with self.assertRaises(Exception):
                figure_export.export_figure(fig, dest / 'existing', formats=['png', 'pdf'], grayscale_preview=True)
            self.assertFalse((dest / 'existing.png').exists())
            self.assertFalse((dest / 'existing.pdf').exists())
            self.assertEqual((dest / 'existing.gray.png').read_bytes(), b'sentinel')

    def test_gray_without_primary_png_and_transparency(self):
        with tempfile.TemporaryDirectory() as temp:
            fig, ax = plt.subplots(figsize=(2, 1.5))
            ax.plot([0, 1], [0, 1])
            report = figure_export.export_figure(fig, Path(temp) / 'vector', formats=['svg'], dpi=100, transparent=True, grayscale_preview=True)
            self.assertEqual(report['previews'][0]['source'], 'same_figure_render')
            self.assertFalse((Path(temp) / 'vector.png').exists())
            with Image.open(Path(temp) / 'vector.gray.png') as image:
                self.assertEqual(image.size, (200, 150))
                self.assertIn('A', image.getbands())

    def test_export_preserves_canvas_despite_global_tight(self):
        with tempfile.TemporaryDirectory() as temp:
            with matplotlib.rc_context({'savefig.bbox': 'tight'}):
                fig, ax = plt.subplots(figsize=(3, 2))
                ax.plot([0, 1])
                figure_export.export_figure(fig, Path(temp) / 'size', formats=['png'], dpi=100)
                with Image.open(Path(temp) / 'size.png') as image:
                    self.assertEqual(image.size, (300, 200))

    def test_explicit_tight_is_reported_not_claimed_exact(self):
        with tempfile.TemporaryDirectory() as temp:
            fig, ax = plt.subplots(figsize=(3, 2))
            ax.plot([0, 1])
            report = figure_export.export_figure(fig, Path(temp) / 'tight', formats=['png'], dpi=100, bbox_inches='tight')
            self.assertEqual(report['settings']['bbox_inches'], 'tight')

    def test_adjacent_ticks_and_bounds_are_observed(self):
        fig, ax = plt.subplots(figsize=(2, 1))
        ax.set_xticks([0, 0.1, 0.2], ['a very long tick', 'another very long tick', 'third very long tick'])
        fig.text(1.1, 0.5, 'outside')
        report = render_qa.audit_rendered_figure(fig)
        codes = {f['code'] for f in report['flags']}
        self.assertIn('ADJACENT_TICK_OVERLAP', codes)
        self.assertIn('TEXT_OUTSIDE_CANVAS', codes)
        self.assertFalse(report['scientific_certification'])

    def test_render_qa_reports_real_missing_glyph(self):
        with matplotlib.rc_context({'font.family': 'DejaVu Sans'}):
            fig, ax = plt.subplots()
            ax.set_xlabel('\U0010ffff')
            report = render_qa.audit_rendered_figure(fig)
        self.assertIn('MISSING_GLYPH', {f['code'] for f in report['flags']})

    def test_out_of_view_ticks_are_not_drawn_or_reported(self):
        fig, ax = plt.subplots(figsize=(4, 3))
        fig.subplots_adjust(left=.25, bottom=.25)
        ax.plot([0, 1], [0, 1])
        ax.set_xticks([0, .5, 1, 100], ['0', '.5', '1', 'OUTSIDE_NOT_DRAWN'])
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        result = render_qa.audit_rendered_figure(fig)
        self.assertNotIn('OUTSIDE_NOT_DRAWN', str(result['flags']))
        self.assertNotIn('ADJACENT_TICK_OVERLAP', {f['code'] for f in result['flags']})
        fig.text(1.1, .5, 'ACTUAL_OUTSIDE')
        result = render_qa.audit_rendered_figure(fig)
        self.assertIn('ACTUAL_OUTSIDE', str(result['flags']))

    def test_hidden_axes_ticks_are_not_drawn_or_reported(self):
        fig, ax = plt.subplots(figsize=(3, 2))
        ax.set_xticks([0, .1], ['HIDDEN_LONG_LABEL_1', 'HIDDEN_LONG_LABEL_2'])
        fig.canvas.draw()
        ax.axis('off')
        result = render_qa.audit_rendered_figure(fig)
        self.assertEqual(result['flags'], [])
        self.assertEqual(result['coverage']['adjacent_tick_pairs_checked'], 0)
        ax.text(.5, .5, 'visible annotation')
        result = render_qa.audit_rendered_figure(fig)
        self.assertGreater(result['coverage']['text_objects_checked'], 0)
        ax.set_visible(False)
        self.assertEqual(render_qa.audit_rendered_figure(fig)['status'], 'not_applicable')

    def test_render_qa_no_text_is_not_a_pass(self):
        fig = plt.figure()
        result = render_qa.audit_rendered_figure(fig)
        self.assertEqual(result['status'], 'not_applicable')
        self.assertFalse(result['scientific_certification'])

    def test_invalid_qa_settings_and_preview_type(self):
        fig = plt.figure()
        for v in (True, -1, math.nan):
            with self.subTest(value=v):
                with self.assertRaises(ValueError):
                    render_qa.audit_rendered_figure(fig, tolerance_px=v)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(Exception):
                figure_export.export_figure(fig, Path(temp) / 'bad', grayscale_preview='yes')


if __name__ == '__main__':
    unittest.main()
