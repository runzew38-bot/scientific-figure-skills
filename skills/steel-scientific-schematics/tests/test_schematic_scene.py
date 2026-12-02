import copy,importlib.util,json,tempfile,unittest,zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('schematic_scene',ROOT/'scripts/schematic_scene.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class SceneTests(unittest.TestCase):
    def setUp(self):self.scene=json.loads((ROOT/'examples/editable-scene.json').read_text(encoding='utf-8'))
    def test_move_reanchors_connector_and_preserves_roles(self):
        before=copy.deepcopy(self.scene);after=m.edit_scene(self.scene,[{'id':'measure','dy':4}])
        self.assertEqual(self.scene,before);self.assertEqual(m.topology(before),m.topology(after))
        a=ET.fromstring(m.svg_bytes(before));b=ET.fromstring(m.svg_bytes(after))
        def edge(tree):return tree.find(".//{*}line[@id='aging_to_measure']")
        self.assertEqual(float(edge(b).get('y2'))-float(edge(a).get('y2')),4)
    def test_label_edits_keep_provenance_and_require_semantic_review(self):
        s=m.edit_scene(self.scene,[{'id':'measure_label','label':'SSRT <check> κ'}])
        self.assertTrue(s['revision']['labels_need_semantic_review'])
        self.assertEqual(s['revision']['parent_scene_sha256'],m.digest(m.encoded(self.scene)))
        self.assertIn('SSRT &lt;check&gt;',m.svg_bytes(s).decode())
    def test_color_edit_does_not_mark_label_change(self):
        s=m.edit_scene(self.scene,[{'id':'aging','fill':'#EEEEEE'}])
        self.assertFalse(s['revision']['labels_need_semantic_review'])
    def test_evidence_cannot_be_upgraded_by_edit(self):
        with self.assertRaises(ValueError):m.edit_scene(self.scene,[{'id':'aging','evidence':'observed'}])
    def test_inference_needs_source(self):
        self.scene['connectors'][0]['evidence']='inferred'
        with self.assertRaises(ValueError):m.validate(self.scene)
    def test_observed_with_locator_allowed(self):
        self.scene['objects'][0].update(evidence='observed',source='synthetic-fixture:ROI1')
        self.assertIs(m.validate(self.scene),self.scene)
    def test_duplicate_and_dangling_ids(self):
        self.scene['connectors'][0]['to']='not_an_object'
        with self.assertRaises(ValueError):m.validate(self.scene)
    def test_internal_svg_id_is_reserved(self):
        self.scene['objects'][0]['id']='arrow_tip'
        with self.assertRaises(ValueError):m.validate(self.scene)
        self.setUp();self.scene['groups']=['arrow_tip']
        with self.assertRaises(ValueError):m.validate(self.scene)
        self.setUp();self.scene['objects'][1]['id']='aging'
        with self.assertRaises(ValueError):m.validate(self.scene)
    def test_outside_canvas_move_rejected(self):
        with self.assertRaises(ValueError):m.edit_scene(self.scene,[{'id':'aging','dx':-30}])
    def test_nan_geometry_rejected(self):
        self.scene['objects'][0]['x']=float('nan')
        with self.assertRaises(ValueError):m.validate(self.scene)
    def test_raster_and_unspecified_scale_rejected(self):
        self.scene['objects'][0]['kind']='image'
        with self.assertRaises(ValueError):m.validate(self.scene)
        self.setUp();self.scene.pop('scale')
        with self.assertRaises(ValueError):m.validate(self.scene)
    def test_export_hashes_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'new';manifest=m.export_scene(self.scene,out)
            self.assertEqual(m.digest((out/'scene.svg').read_bytes()),manifest['svg_sha256'])
            self.assertEqual(m.digest((out/'scene.json').read_bytes()),manifest['scene_sha256'])
            with self.assertRaises(FileExistsError):m.export_scene(self.scene,out)
    def test_native_svg_groups_and_editable_text(self):
        svg=ET.fromstring(m.svg_bytes(self.scene))
        self.assertEqual(len(svg.findall('.//{*}image')),0)
        self.assertEqual(len(svg.findall('.//{*}text')),4)
        self.assertIsNotNone(svg.find("{*}g[@id='workflow']"))

    def native_fixture(self,out,mutation=None):
        """Small synthetic native OOXML fixture; package/render QA is separate."""
        ns={'p':'http://schemas.openxmlformats.org/presentationml/2006/main','a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
        p=lambda tag:'{'+ns['p']+'}'+tag
        a=lambda tag:'{'+ns['a']+'}'+tag
        root=ET.Element(p('sld'));tree=ET.SubElement(ET.SubElement(root,p('cSld')),p('spTree'));ids={}
        for i,o in enumerate(self.scene['objects'],2):
            ids[o['id']]=str(i);sp=ET.SubElement(tree,p('sp'));nv=ET.SubElement(sp,p('nvSpPr'))
            ET.SubElement(nv,p('cNvPr'),id=str(i),name=o['id'])
            sppr=ET.SubElement(sp,p('spPr'));ET.SubElement(sppr,a('prstGeom'),prst='rect' if o['kind']=='text' else o['kind']);tr=ET.SubElement(sppr,a('xfrm'))
            ET.SubElement(tr,a('off'),x=str(round(o['x']*36000)),y=str(round(o['y']*36000)))
            ET.SubElement(tr,a('ext'),cx=str(round(o['width']*36000)),cy=str(round(o['height']*36000)))
            if o.get('label'):ET.SubElement(ET.SubElement(sp,p('txBody')),a('t')).text=o['label']
        side={'top':'0','left':'1','bottom':'2','right':'3'}
        for i,e in enumerate(self.scene['connectors'],20):
            cx=ET.SubElement(tree,p('cxnSp'));nv=ET.SubElement(cx,p('nvCxnSpPr'))
            ET.SubElement(nv,p('cNvPr'),id=str(i),name=e['id']);pr=ET.SubElement(nv,p('cNvCxnSpPr'))
            ET.SubElement(pr,a('stCxn'),id=ids[e['from']],idx=side[e.get('from_side','right')])
            ET.SubElement(pr,a('endCxn'),id=ids[e['to']],idx=side[e.get('to_side','left')])
        if mutation:mutation(root,ns)
        pres=ET.Element(p('presentation'));ET.SubElement(pres,p('sldSz'),cx='6480000',cy='2700000')
        with zipfile.ZipFile(out,'w') as z:z.writestr('ppt/slides/slide1.xml',ET.tostring(root));z.writestr('ppt/presentation.xml',ET.tostring(pres))
    def inspect_fixture(self,mutation=None):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);m.export_scene(self.scene,folder/'scene');self.native_fixture(folder/'test.pptx',mutation)
            return m.inspect_pptx(folder/'test.pptx',folder/'scene')
    def test_correct_native_names_and_attachments_pass(self):self.assertTrue(self.inspect_fixture()['passed'])
    def test_connector_name_swap_fails(self):
        def swap(r,ns):
            x=r.findall('.//p:cxnSp/p:nvCxnSpPr/p:cNvPr',ns);names=[v.get('name') for v in x]
            for elem,name in zip(x,reversed(names)):elem.set('name',name)
        self.assertFalse(self.inspect_fixture(swap)['passed'])
    def test_wrong_anchor_index_fails(self):
        def corrupt(r,ns):r.find('.//a:stCxn',ns).set('idx','99')
        self.assertFalse(self.inspect_fixture(corrupt)['passed'])
    def test_untracked_native_text_fails(self):
        def extra(r,ns):
            tree=r.find('.//p:spTree',ns);sp=copy.deepcopy(tree.find('p:sp',ns));pr=sp.find('p:nvSpPr/p:cNvPr',ns)
            pr.set('id','999');pr.set('name','untracked_claim');tree.append(sp)
        self.assertFalse(self.inspect_fixture(extra)['passed'])
    def test_changed_primitive_kind_fails(self):
        def change(r,ns):r.find('.//a:prstGeom',ns).set('prst','ellipse')
        self.assertFalse(self.inspect_fixture(change)['passed'])

if __name__=='__main__':unittest.main()
