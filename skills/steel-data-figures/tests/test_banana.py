import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np

spec=importlib.util.spec_from_file_location('banana',Path(__file__).resolve().parents[1]/'scripts/banana.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def data():
    return {'synthetic_only':True,'records':[{'id':'s1','label':'synthetic point','UTS_MPa':1000,
            'stress_definition':'engineering_UTS','elongation_percent':30,'elongation_definition':'A',
            'gauge_length_mm':25,'gauge_source':'synthetic chosen L0','source':'analytic input',
            'source_anchor':'point 1','value_origin':'synthetic','conditions':'synthetic condition'}]}


class BananaTests(unittest.TestCase):
    def test_pse_analytic(self):
        r,g,l=m.prepare(data());self.assertEqual(r[0]['PSE_GPa_percent'],30)

    def test_contour_analytic(self):
        np.testing.assert_allclose(m.contour_y([500,1000,1500],30),[60,30,20])

    def test_definitions_separate(self):
        c=data();r=copy.deepcopy(c['records'][0]);r.update(id='s2',elongation_definition='Agt');c['records'].append(r)
        self.assertEqual(len(m.prepare(c)[1]),2)

    def test_gauges_separate(self):
        c=data();r=copy.deepcopy(c['records'][0]);r.update(id='s2',gauge_length_mm=50);c['records'].append(r)
        self.assertEqual(len(m.prepare(c)[1]),2)

    def test_unknown_gauges_isolated(self):
        c=data();c['records'][0]['gauge_length_mm']=None
        r=copy.deepcopy(c['records'][0]);r['id']='s2';c['records'].append(r)
        self.assertEqual(len(m.prepare(c)[1]),2)

    def test_same_defined_panel(self):
        c=data();r=copy.deepcopy(c['records'][0]);r['id']='s2';c['records'].append(r)
        self.assertEqual(len(m.prepare(c)[1]),1)

    def test_operational_is_review(self):
        c=data();c['records'][0]['elongation_definition']='operational_pre_drop_extensometer'
        self.assertIn('operational_extension_not_A_or_At',m.prepare(c)[0][0]['issues'])

    def test_unknown_definition_rejected(self):
        c=data();c['records'][0]['elongation_definition']='elongation'
        with self.assertRaises(ValueError):m.prepare(c)

    def test_true_stress_rejected(self):
        c=data();c['records'][0]['stress_definition']='true_peak'
        with self.assertRaises(ValueError):m.prepare(c)

    def test_negative_elongation(self):
        c=data();c['records'][0]['elongation_percent']=-1
        with self.assertRaises(ValueError):m.prepare(c)

    def test_nan_uts(self):
        c=data();c['records'][0]['UTS_MPa']=float('nan')
        with self.assertRaises(ValueError):m.prepare(c)

    def test_zero_uts(self):
        c=data();c['records'][0]['UTS_MPa']=0
        with self.assertRaises(ValueError):m.prepare(c)

    def test_duplicate_ids(self):
        c=data();c['records'].append(copy.deepcopy(c['records'][0]))
        with self.assertRaises(ValueError):m.prepare(c)

    def test_empty_records(self):
        with self.assertRaises(ValueError):m.prepare({})

    def test_missing_provenance(self):
        c=data();c['records'][0].pop('source_anchor')
        with self.assertRaises(ValueError):m.prepare(c)

    def test_synthetic_flag_required(self):
        c=data();c['synthetic_only']=False
        with self.assertRaises(ValueError):m.prepare(c)

    def test_synthetic_flag_not_string(self):
        c=data();c['synthetic_only']='true'
        with self.assertRaises(ValueError):m.prepare(c)

    def test_singleton_sd_rejected(self):
        c=data();c['records'][0]['UTS_error']={'value':10,'kind':'SD','n':1,'source':'test'}
        with self.assertRaises(ValueError):m.prepare(c)

    def test_measurement_error_allowed(self):
        c=data();c['records'][0]['UTS_error']={'value':10,'kind':'measurement_standard_uncertainty','source':'given calibration'}
        self.assertEqual(m.prepare(c)[0][0]['UTS_error']['value'],10)

    def test_negative_error_rejected(self):
        c=data();c['records'][0]['UTS_error']={'value':-1,'kind':'SD','n':3,'source':'test'}
        with self.assertRaises(ValueError):m.prepare(c)

    def test_ci_method_required(self):
        c=data();c['records'][0]['UTS_error']={'value':10,'kind':'CI95_halfwidth','n':3,'source':'test'}
        with self.assertRaises(ValueError):m.prepare(c)

    def test_contour_zero_rejected(self):
        with self.assertRaises(ValueError):m.contour_y([0,1000],30)

    def test_metrics_adapter_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'metrics.json'
            p.write_text(json.dumps({'observed_UTS_MPa':1062,'elongation_for_comparison':{
                'definition':'engineering_extensometer_strain_at_last_record_before_terminal_force_drop','value_percent':34.15}}))
            c={'id':'a','metrics_path':str(p),'gauge_length_mm':25,'gauge_source':'supplied gauge','conditions':'given'}
            r=m.tensile_record(c,Path(temp))
            self.assertEqual(r['UTS_MPa'],1062);self.assertEqual(r['elongation_percent'],34.15)
            self.assertEqual(r['source_sha256'],m.sha(p));self.assertNotEqual(r['elongation_definition'],'A')

    def test_render_artifacts_and_no_envelope(self):
        with tempfile.TemporaryDirectory() as temp:
            r=m.render(data(),Path(temp),Path(temp))
            self.assertFalse(r['envelope_generated'])
            for name in ['banana.png','banana.svg','banana.pdf','caption.md']:
                self.assertGreater((Path(temp)/name).stat().st_size,100)


if __name__=='__main__':unittest.main()
