"""Meaningful synthetic input, data-preservation and export regressions."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import warnings
import xml.etree.ElementTree as ET
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from PIL import Image

PACKAGE=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('material_recipe_tested',PACKAGE/'scripts/material_recipes.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

def curve():
    return {'schema_version':1,'recipe':'curve-overlay','synthetic_only':True,'title':'Synthetic tensile curves',
            'x':{'label':'Strain','unit':'%','definition':'engineering strain percent'},
            'y':{'label':'Stress','unit':'MPa','definition':'engineering stress'},
            'series':[{'id':'S1','label':'Synthetic S1','sample_id':'S1','source':'analytic synthetic fixture','value_origin':'synthetic',
                       'x':[0,2,1,3,4],'y':[0,20,10,None,15]}]}

def group():
    d=curve();d.update(recipe='group-comparison',x_label='Condition')
    d.pop('series');d['groups']=[{'id':'g1','label':'g1','source':'supplied synthetic analysis','value_origin':'synthetic',
                               'observation_unit':'independent specimen','values':[10,12,14],'point_ids':['a','b','c'],
                               'summary':12,'error':{'value':2,'kind':'SD','n':3,'source':'supplied synthetic SD'}}]
    return d

def spectrum():
    d=curve();d.update(recipe='spectrum')
    d['spectrum']=d.pop('series')[0]
    d['spectrum'].update(x=[1,2,3],y=[4,None,8],model=[3,5,6],compute_residual=True,
                         components=[{'label':'Supplied component','values':[1,2,3]}])
    return d

def particles():
    return {'schema_version':1,'recipe':'particle-distribution','synthetic_only':True,'title':'Synthetic sizes',
            'x':{'label':'2-D diameter','unit':'μm','definition':'calibrated equivalent-circle diameter'},
            'size_definition':'2-D equivalent-circle diameter, not 3-D particle size','bins':[0,1,2,3],
            'particles':[{'id':'p'+str(i),'specimen_id':s,'view_id':v,'size':x,'source':'synthetic analytic measurement','value_origin':'synthetic'}
                         for i,(s,v,x) in enumerate([('s1','v1',.5),('s1','v2',1.5),('s2','v1',2.5)])]}

def images(path):
    return {'schema_version':1,'recipe':'micrograph-panels','synthetic_only':True,'title':'Synthetic image layout',
            'panels':[{'id':'im1','label':'Synthetic image','sample_id':'s1','view_id':'v1','image':str(path),
                       'source':'synthetic pixel fixture, not an experiment','value_origin':'synthetic',
                       'pixel_size_um':.2,'scale_bar_um':5,'calibration_source':'analytic fixture: isotropic 0.2 um/pixel'}]}

def style_kwargs():
    # The source/installed layout resolves shared fonts normally. A candidate
    # snapshot can explicitly use its sibling shared snapshot, never live source.
    for parent in PACKAGE.parents:
        sibling=parent/'hss-shared/candidate/font_support.py'
        if sibling.is_file():return {'shared_font_path':sibling}
    return {}

class MaterialRecipesTests(unittest.TestCase):
    def tearDown(self):plt.close('all')

    def test_curve_order_and_nan_gap_preserved(self):
        clean,_=m.prepare(curve(),'.');fig,rows=m.render(clean)
        np.testing.assert_allclose(fig.axes[0].lines[0].get_xdata(),[0,2,1,3,4])
        self.assertTrue(np.isnan(np.asarray(fig.axes[0].lines[0].get_ydata(),dtype=float)[3]))
        self.assertEqual([r['row'] for r in rows],list(range(5)))

    def test_gap_isolated_observations_are_actually_visible(self):
        d=curve();d['series'][0].update(x=[0,1,2],y=[2,None,4])
        clean,_=m.prepare(d,'.');fig,_=m.render(clean);ax=fig.axes[0];line=ax.lines[0]
        self.assertEqual(line.get_markevery(),[0,2])
        self.assertEqual(line.get_marker(),'o')
        self.assertTrue(np.isnan(np.asarray(line.get_ydata(),dtype=float)[1]))
        fig.canvas.draw();rgba=np.asarray(fig.canvas.buffer_rgba());height=rgba.shape[0]
        for point in [(0,2),(2,4)]:
            px,py=ax.transData.transform(point);px,py=round(px),height-round(py)
            area=rgba[py-4:py+5,px-4:px+5,:3].astype(int)
            self.assertTrue(np.any(area[:,:,2]>area[:,:,0]+20),'isolated observation must render colored pixels')

    def test_continuous_curve_does_not_add_markers(self):
        d=curve();d['series'][0].update(x=[0,1,2],y=[2,3,4])
        clean,_=m.prepare(d,'.');fig,_=m.render(clean)
        self.assertEqual(fig.axes[0].lines[0].get_marker(),'None')
        self.assertIsNone(fig.axes[0].lines[0].get_markevery())

    def test_spectrum_and_residual_mark_isolated_points_without_bridging(self):
        clean,_=m.prepare(spectrum(),'.');fig,_=m.render(clean)
        self.assertEqual(fig.axes[0].lines[0].get_markevery(),[0,2])
        self.assertEqual(fig.axes[1].lines[0].get_markevery(),[0,2])
        self.assertIsNone(fig.axes[0].lines[1].get_markevery())

    def test_fitted_spectrum_hierarchy_at_single_column_width(self):
        d = m.read_json(PACKAGE/'examples/material-recipes/tds-supplied-model.json')
        d.update(title='Thermal desorption', size_inches=[85/25.4, 76/25.4])
        clean, _ = m.prepare(d, '.')
        style = m._local('style_presets')
        with style.style_context(clean['style'], **style_kwargs()):
            fig, rows = m.render(clean)
            fig.canvas.draw()
        np.testing.assert_allclose(fig.get_size_inches(), d['size_inches'])
        ax, residual = fig.axes
        observed, model, *_ = ax.lines
        self.assertEqual(observed.get_marker(), 'o')
        self.assertEqual(observed.get_markerfacecolor(), 'none')
        self.assertEqual(observed.get_linestyle(), 'None')
        self.assertEqual(model.get_linestyle(), '-')
        self.assertGreater(model.get_linewidth(), residual.lines[0].get_linewidth())
        self.assertTrue(ax.get_shared_x_axes().joined(ax, residual))
        self.assertFalse(ax.get_xticklabels())
        self.assertEqual([item.get_text() for item in ax.texts], ['C1', 'C2'])
        renderer = fig.canvas.get_renderer()
        key = ax.get_legend().get_window_extent(renderer)
        self.assertGreaterEqual(key.y0, ax.bbox.y1)
        self.assertLessEqual(key.x1, fig.bbox.width)
        source = d['spectrum']
        np.testing.assert_array_equal(observed.get_xdata(), source['x'])
        np.testing.assert_array_equal(np.asarray(observed.get_ydata(), float), np.asarray(source['y'], float))
        np.testing.assert_array_equal(model.get_ydata(), source['model'])
        self.assertEqual([r['y'] for r in rows], source['y'])
        self.assertIn('C1 = Supplied component 1', m.caption(clean))

    def test_spectrum_signed_and_crowded_components_use_an_exterior_key(self):
        d = spectrum()
        d['size_inches'] = [85/25.4, 76/25.4]
        s = d['spectrum']
        s.update(x=[9, 8, None, 5, 6], y=[-34, -30, 3, 19, None], model=[-30, -31, 2, 17, 18])
        s['components'] = [
            {'label': f'Provided component with a long original identity {i}', 'values': [-33+i, -29, None, 15, 11]}
            for i in range(6)
        ]
        clean, _ = m.prepare(d, '.')
        fig, _ = m.render(clean)
        fig.canvas.draw()
        ax, residual = fig.axes
        source = clean['series'][0]
        self.assertFalse(ax.texts)
        key = ax.get_legend()
        self.assertTrue({f'C{i}' for i in range(1, 7)}.issubset(t.get_text() for t in key.get_texts()))
        self.assertGreaterEqual(key.get_window_extent(fig.canvas.get_renderer()).y0, ax.bbox.y1)
        for line, component in zip(ax.lines[2:], source['components']):
            np.testing.assert_array_equal(np.asarray(line.get_xdata(), float), np.asarray(source['x'], float))
            np.testing.assert_array_equal(np.asarray(line.get_ydata(), float), np.asarray(component['values'], float))
        self.assertGreater(ax.get_ylim()[1], 19)
        self.assertLess(ax.get_ylim()[0], -34)
        self.assertEqual(source['residual'], [-4, 1, 1, 2, None])
        self.assertTrue(np.isnan(residual.lines[0].get_xydata()[2, 0]))
        self.assertIn('C6 = Provided component with a long original identity 5', m.caption(clean))

    def test_spectrum_short_panels_wrap_long_y_labels_at_final_width(self):
        d = m.read_json(PACKAGE/'examples/material-recipes/tds-supplied-model.json')
        d.update(title='Thermal desorption', size_inches=[85/25.4, 76/25.4])
        unit = 'nmol H\u2082 g\u207b\u00b9 s\u207b\u00b9'
        d['y'].update(label='Hydrogen desorption rate', unit=unit)
        clean, _ = m.prepare(d, '.')
        style = m._local('style_presets')
        with style.style_context(clean['style'], font_text=json.dumps(d, ensure_ascii=False), **style_kwargs()):
            fig, _ = m.render(clean)
            fig.canvas.draw()
        np.testing.assert_allclose(fig.get_size_inches(), d['size_inches'])
        ax, residual = fig.axes
        self.assertEqual(ax.get_ylabel().split('\n')[0], 'Hydrogen desorption rate')
        self.assertIn(unit, ' '.join(ax.get_ylabel().split()))
        self.assertIn(unit, ' '.join(residual.get_ylabel().split()))
        renderer = fig.canvas.get_renderer()
        main_box = ax.yaxis.label.get_window_extent(renderer)
        residual_box = residual.yaxis.label.get_window_extent(renderer)
        separator = (ax.bbox.y0 + residual.bbox.y1) / 2
        self.assertGreaterEqual(main_box.y0, separator)
        self.assertLessEqual(residual_box.y1, separator)
        self.assertGreaterEqual(residual_box.y0, 0)

    def test_spectrum_narrow_residual_label_keeps_compound_unit_and_moves_five_row_key(self):
        d = spectrum()
        d.update(title='Mixture envelope', size_inches=[85/25.4, 83/25.4])
        d['x'].update(label='Scattering angle 2\u03b8', unit='\u00b0')
        d['y'].update(label='Background-corrected intensity', unit='counts per monitor')
        x = np.linspace(36, 92, 181)
        terms = [25 * np.exp(-((x - (40 + 4*i))/2)**2) for i in range(11)]
        model = np.sum(terms, axis=0)
        residual = np.cos(np.arange(len(x)) / 2)
        original = d['spectrum']
        original.pop('compute_residual')
        unit = 'monitor-normalized counts'
        original.update(label='Recorded signal', x=x.tolist(), y=(model + residual).tolist(), model=model.tolist(),
                        components=[{'label': f'Basis term {i+1:02d}', 'values': term.tolist()}
                                    for i, term in enumerate(terms)],
                        residual=residual.tolist(), residual_definition='Supplied diagnostic residual', residual_unit=unit)
        clean, _ = m.prepare(d, '.')
        style = m._local('style_presets')
        with style.style_context(clean['style'], font_text=json.dumps(d, ensure_ascii=False), **style_kwargs()):
            fig, _ = m.render(clean)
            fig.canvas.draw()
        ax, lower = fig.axes
        self.assertEqual(lower.get_ylabel(), '')
        self.assertEqual(lower.get_title(loc='left'), f'Residual ({unit})')
        label = next(text for text in lower.get_children()
                     if isinstance(text, matplotlib.text.Text) and text.get_text() == f'Residual ({unit})')
        bbox = label.get_window_extent(fig.canvas.get_renderer())
        self.assertGreaterEqual(bbox.y0, lower.bbox.y1)
        self.assertLessEqual(bbox.y1, ax.bbox.y0)
        key = ax.get_legend()
        self.assertIn('Components (see key)', [label.get_text() for label in key.get_texts()])
        self.assertLessEqual(key.get_window_extent(fig.canvas.get_renderer()).x1, fig.bbox.x1)
        np.testing.assert_allclose(fig.get_size_inches(), d['size_inches'])

    def test_spectrum_overloaded_keys_export_visual_lookup_and_report_reused_styles(self):
        with tempfile.TemporaryDirectory() as t:
            cases = [(28, False, []), (31, False, [['C1', 'C31']]), (7, True, [['C1', 'C7']])]
            for count, isolated, repeated in cases:
                with self.subTest(count=count, isolated=isolated):
                    d = spectrum()
                    d.update(size_inches=[85/25.4, 76/25.4])
                    d['spectrum'].update(x=[1, 2, 3, 4, 5], y=[4, 5, None, 8, 9], model=[3, 4, 5, 6, 7])
                    components = [
                        {'label': f'Supplied component {i+1} & original identity',
                         'values': [i, None if isolated else i+1, None, -i, None if isolated else 1-i]}
                        for i in range(count)
                    ]
                    d['spectrum']['components'] = components
                    p = Path(t)/f'{count}.json'
                    p.write_text(json.dumps(d), encoding='utf-8')
                    out = Path(t)/f'plot-{count}'
                    report = m.run(p, out, formats=['png'], dpi=100, **style_kwargs())
                    key = report['spectrum_layout']['component_key']
                    self.assertEqual(key['reused_encodings'], repeated)
                    self.assertIn(key['file'], (out/'caption.txt').read_text(encoding='utf-8'))
                    tree = ET.parse(out/key['file'])
                    groups = {node.get('id'): node for node in tree.iter() if node.get('id')}
                    for i, component in enumerate(components, 1):
                        group = groups[f'component-swatch-C{i}']
                        self.assertIn(component['label'], ''.join(group.itertext()))
                        trace = groups[f'component-trace-C{i}']
                        dash_styles = lambda node: [item.get('style') for item in node.iter() if 'stroke-dasharray' in item.get('style', '')]
                        self.assertEqual(dash_styles(group), dash_styles(trace))
                        self.assertEqual(bool(dash_styles(trace)), not isolated)
                    self.assertEqual(m.read_json(out/'reproduce.json')['spectrum']['components'], components)
                    with Image.open(out/'figure.png') as im:
                        self.assertEqual(im.size, tuple(int(dimension*100) for dimension in d['size_inches']))

    def test_spectrum_layout_options_preserve_classic_and_focus_on_existing_residual(self):
        d = spectrum()
        default, _ = m.prepare(d, '.')
        fitted, _ = m.render(default)
        fitted.canvas.draw()
        d['spectrum_layout'] = 'classic'
        classic, _ = m.prepare(d, '.')
        old_plot, _ = m.render(classic)
        ax, residual = old_plot.axes
        self.assertEqual(ax.lines[0].get_linestyle(), '-')
        self.assertEqual(ax.lines[1].get_label(), 'Supplied model')
        self.assertFalse(ax.get_shared_x_axes().joined(ax, residual))
        self.assertNotIn('C1 =', m.caption(classic))
        d['spectrum_layout'] = 'residual-focus'
        focus, _ = m.prepare(d, '.')
        focused, _ = m.render(focus)
        focused.canvas.draw()
        self.assertGreater(focused.axes[1].bbox.height, fitted.axes[1].bbox.height)
        np.testing.assert_array_equal(focused.axes[1].lines[0].get_xydata(), fitted.axes[1].lines[0].get_xydata())
        d['spectrum'].pop('compute_residual')
        with self.assertRaisesRegex(ValueError, 'residual-focus'):
            m.prepare(d, '.')
        d['spectrum_layout'] = 'other'
        with self.assertRaisesRegex(ValueError, 'spectrum_layout'):
            m.prepare(d, '.')

    def test_curve_mismatched_lengths_rejected(self):
        d=curve();d['series'][0]['x']=[1,2]
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_infinite_data_rejected(self):
        d=curve();d['series'][0]['y'][1]=float('inf')
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_boolean_numeric_rejected(self):
        d=curve();d['series'][0]['x'][1]=True
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_unknown_unit_rejected(self):
        d=curve();d['x']['unit']='NR'
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_duplicate_series_id_rejected(self):
        d=curve();d['series']*=2
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_blocked_requires_explicit_diagnostic(self):
        d=curve();d['series'][0].update(status='blocked',status_reason='synthetic invalid calibration')
        with self.assertRaises(ValueError):m.prepare(d,'.')
        d['diagnostic']=True;clean,_=m.prepare(d,'.');fig,_=m.render(clean)
        self.assertIn('DIAGNOSTIC',fig._suptitle.get_text())

    def test_review_keeps_its_scope_and_resolution(self):
        d=curve();d['series'][0].update(status='review',status_reason='technical warning',review_resolution={'basis':'manual source check'})
        clean,_=m.prepare(d,'.')
        self.assertEqual(clean['series'][0]['status'],'review')
        self.assertEqual(clean['series'][0]['review_resolution'],{'basis':'manual source check'})

    def test_csv_gap_and_filter_keep_input_rows(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'a.csv';p.write_text('sample,x,y\ns1,0,1\ns2,9,9\ns1,2,\ns1,1,3\n',encoding='utf-8')
            d=curve();r=d['series'][0];r.pop('x');r.pop('y');r.update(csv='a.csv',x_column='x',y_column='y',where={'sample':'s1'})
            c,load=m.prepare(d,t)
            self.assertEqual(c['series'][0]['x'],[0,2,1]);self.assertEqual(c['series'][0]['y'],[1,None,3])
            self.assertEqual(load.sources[str(p)]['sha256'],hashlib.sha256(p.read_bytes()).hexdigest())

    def test_duplicate_csv_headers_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'a.csv';p.write_text('x,x,y\n1,2,3\n2,3,4\n',encoding='utf-8')
            d=curve();r=d['series'][0];r.pop('x');r.pop('y');r.update(csv='a.csv',x_column='x',y_column='y')
            with self.assertRaises(ValueError):m.prepare(d,t)

    def test_raw_group_does_not_create_summary_or_error(self):
        d=group();d['groups'][0].pop('summary');d['groups'][0].pop('error')
        c,_=m.prepare(d,'.');fig,rows=m.render(c)
        self.assertIsNone(c['groups'][0]['summary']);self.assertIsNone(c['groups'][0]['error'])
        self.assertEqual(len(fig.axes[0].lines),0)
        self.assertEqual([r['value'] for r in rows],[10,12,14])

    def test_supplied_summary_and_error_unchanged(self):
        c,_=m.prepare(group(),'.');_,rows=m.render(c)
        self.assertEqual(rows[0]['summary'],12);self.assertEqual(rows[0]['error_value'],2)
        self.assertEqual(rows[0]['point_id'],'a')

    def test_singleton_sd_rejected(self):
        d=group();d['groups'][0]['error']['n']=1
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_error_n_must_match_points(self):
        d=group();d['groups'][0]['error']['n']=6
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_ci_requires_method(self):
        d=group();d['groups'][0]['error'].update(kind='CI',level=.95)
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_unknown_error_kind_rejected(self):
        d=group();d['groups'][0]['error']['kind']='nice-looking band'
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_duplicate_group_point_ids_rejected(self):
        d=group();d['groups'][0]['point_ids']=['a','a','b']
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_residual_is_same_grid_arithmetic_only(self):
        c,_=m.prepare(spectrum(),'.');r=c['series'][0]
        self.assertEqual(r['model'],[3,5,6]);self.assertEqual(r['residual'],[1,None,2])
        self.assertEqual(r['components'][0]['values'],[1,2,3])

    def test_model_grid_length_mismatch_rejected(self):
        d=spectrum();d['spectrum']['model']=[1,2]
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_supplied_residual_requires_definition(self):
        d=spectrum();d['spectrum'].pop('compute_residual');d['spectrum']['residual']=[1,None,2]
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_spectrum_without_model_supported(self):
        d=spectrum();r=d['spectrum'];r.pop('compute_residual');r.pop('model');r.pop('components')
        d['size_inches'] = [85/25.4, 76/25.4]
        c,_=m.prepare(d,'.');fig,_=m.render(c)
        self.assertEqual(len(fig.axes),1);self.assertIsNone(c['series'][0]['model'])
        np.testing.assert_allclose(fig.get_size_inches(), d['size_inches'])
        self.assertEqual(fig.axes[0].lines[0].get_linestyle(), '-')
        self.assertEqual(fig.axes[0].lines[0].get_markevery(), [0, 2])
        r['model'] = [None, None, None]
        c,_=m.prepare(d,'.');fig,_=m.render(c)
        self.assertEqual(len(fig.axes[0].lines), 1)

    def test_particle_views_not_pooled_into_specimen_replicates(self):
        c,_=m.prepare(particles(),'.');fig,rows=m.render(c)
        self.assertEqual(len(fig.axes),2);self.assertEqual(len(rows),3)
        self.assertIn('2 particles, 2 views',fig.axes[0].get_title())

    def test_histogram_cannot_silently_omit_particles(self):
        d=particles();d['bins']=[1,2,3]
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_nonpositive_calibrated_size_rejected(self):
        d=particles();d['particles'][0]['size']=0
        with self.assertRaises(ValueError):m.prepare(d,'.')

    def test_image_scale_bar_uses_declared_pixels(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'raw.png';Image.fromarray(np.zeros((80,100),dtype=np.uint8)).save(p)
            before=p.read_bytes();c,_=m.prepare(images(p),t);fig,_=m.render(c)
            line=fig.axes[0].lines[0]
            self.assertEqual(abs(line.get_xdata()[1]-line.get_xdata()[0]),25)
            self.assertEqual(p.read_bytes(),before)

    def test_missing_scale_calibration_rejected_only_when_bar_requested(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'raw.png';Image.new('RGB',(100,80)).save(p)
            d=images(p);d['panels'][0].pop('pixel_size_um')
            with self.assertRaises(ValueError):m.prepare(d,t)
            d['panels'][0].pop('scale_bar_um');c,_=m.prepare(d,t)
            self.assertNotIn('scale_bar_um',c['panels'][0])

    def test_anisotropic_scalar_calibration_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'raw.png';Image.new('L',(100,80)).save(p)
            d=images(p);d['panels'][0]['pixel_size_y_um']=.3
            with self.assertRaises(ValueError):m.prepare(d,t)

    def test_float_grayscale_needs_display_range(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'raw.tif';Image.fromarray(np.ones((80,100),dtype=np.float32)).save(p)
            c,_=m.prepare(images(p),t)
            with self.assertRaises(ValueError):m.render(c)

    def test_output_refuses_existing_directory(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'input.json';p.write_text(json.dumps(curve()),encoding='utf-8')
            with self.assertRaises(ValueError):m.run(p,Path(t))

    def test_spectrum_export_reproduction_and_sources(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'input.json';p.write_text(json.dumps(spectrum()),encoding='utf-8');before=p.read_bytes()
            out=Path(t)/'new'
            report=m.run(p,out,formats=['png'],dpi=80,**style_kwargs())
            self.assertEqual(p.read_bytes(),before)
            self.assertTrue((out/'figure.png').is_file());self.assertTrue((out/'caption.txt').is_file())
            reproduced=m.read_json(out/'reproduce.json');c,_=m.prepare(reproduced,out)
            self.assertEqual(c['series'][0]['residual'],[1,None,2])
            self.assertEqual(report['sources'][0]['sha256'],hashlib.sha256(before).hexdigest())
            self.assertEqual(reproduced['spectrum_layout_version'], 1)
            self.assertEqual(report['spectrum_layout']['effective'], 'fitted')
            self.assertEqual(report['spectrum_layout']['components'], [{'key': 'C1', 'label': 'Supplied component'}])
            self.assertNotIn('component_key', report['spectrum_layout'])

    def test_custom_canvas_survives_actual_materialized_export(self):
        with tempfile.TemporaryDirectory() as t:
            d=curve();d['size_inches']=[7.2,4.5]
            p=Path(t)/'input.json';p.write_text(json.dumps(d),encoding='utf-8')
            first=Path(t)/'first';second=Path(t)/'second'
            a=m.run(p,first,formats=['png'],dpi=100,**style_kwargs())
            b=m.run(first/'reproduce.json',second,formats=['png'],dpi=100,**style_kwargs())
            with Image.open(first/'figure.png') as im:original_size=im.size
            with Image.open(second/'figure.png') as im:reproduced_size=im.size
            self.assertEqual(original_size,(720,450))
            self.assertEqual(reproduced_size,original_size)
            self.assertEqual(a['export']['settings']['figure_size_inches'],b['export']['settings']['figure_size_inches'])

    def test_invalid_canvas_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory() as t:
            for size in ([7.2], [0,4.5], [True,4.5], [7.2,float('inf')]):
                d=curve();d['size_inches']=size
                with self.assertRaises(ValueError):m.prepare(d,t)

    def test_direct_csv_requires_explicit_config(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'a.csv';p.write_text('x,y\n0,1\n1,2\n',encoding='utf-8')
            with self.assertRaises(ValueError):m.run(p,Path(t)/'new')

    def test_nonfinite_json_token_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'a.json';p.write_text('{"x":NaN}',encoding='utf-8')
            with self.assertRaises(ValueError):m.read_json(p)

if __name__=='__main__':unittest.main()
