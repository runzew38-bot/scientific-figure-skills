"""Small editable material schematics: stable IDs, explicit relations, SVG and provenance.

Only rect/ellipse/text and straight attached connectors are supported. No images,
external SVG, lattice simulation, measured microstructure or scientific inference.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,math,re,zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

ID=re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
STATES={'concept','observed','inferred','hypothesis'}
SIDES={'top','bottom','left','right'}
SVG='http://www.w3.org/2000/svg'
ET.register_namespace('',SVG)

def digest(data):return hashlib.sha256(data).hexdigest()
def encoded(obj):return (json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode('utf-8')
def number(value,positive=False):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or (positive and value<=0):raise ValueError('Geometry must be finite; sizes positive')
    return value
def color(value):
    if value!='none' and not (isinstance(value,str) and re.fullmatch(r'#[0-9A-Fa-f]{6}',value)):raise ValueError('Color must be #RRGGBB or none')
    return value
def validate(scene):
    if not isinstance(scene,dict) or scene.get('schema_version')!=1:raise ValueError('Expected scene schema_version 1')
    canvas=scene['canvas'];w=number(canvas['width_mm'],True);h=number(canvas['height_mm'],True)
    if w>1000 or h>1000:raise ValueError('Canvas exceeds supported 1000 mm')
    if scene.get('scale')!='schematic_not_to_scale':raise ValueError('This renderer requires explicit schematic_not_to_scale')
    if not isinstance(scene.get('font_family'),str) or not scene['font_family'].strip():raise ValueError('Declare an available font_family')
    groups=scene.get('groups',[])
    if not isinstance(groups,list) or any(not isinstance(g,str) or not ID.fullmatch(g) or g=='arrow_tip' for g in groups) or len(set(groups))!=len(groups):raise ValueError('Groups require unique safe IDs; arrow_tip is reserved')
    objects=scene.get('objects');links=scene.get('connectors',[])
    if not isinstance(objects,list) or not 0<len(objects)<=500 or not isinstance(links,list) or len(links)>500:raise ValueError('Scene needs 1..500 objects and <=500 connectors')
    ids=set(groups)|{'arrow_tip'};by_id={}
    for o in objects:
        ident=o.get('id')
        if not isinstance(ident,str) or not ID.fullmatch(ident) or ident in ids:raise ValueError('Object IDs must be unique and safe')
        ids.add(ident);by_id[ident]=o
        if o.get('kind') not in {'rect','ellipse','text'}:raise ValueError('Unsupported object kind')
        if o.get('group') is not None and o['group'] not in groups:raise ValueError('Unknown semantic group')
        for key in ('x','y','width','height'):number(o[key],key in {'width','height'})
        if o['x']<0 or o['y']<0 or o['x']+o['width']>w or o['y']+o['height']>h:raise ValueError('Object outside canvas')
        if not isinstance(o.get('role'),str) or not o['role'].strip():raise ValueError('Declare object role')
        if o.get('evidence') not in STATES:raise ValueError('Declare concept/observed/inferred/hypothesis')
        if o['evidence']!='concept' and not o.get('source'):raise ValueError('Nonconcept evidence needs a source locator')
        for k,default in [('fill','#FFFFFF'),('stroke','#333333')]:color(o.get(k,default))
        number(o.get('stroke_pt',0.7))
        if o.get('stroke_pt',0.7)<0:raise ValueError('Stroke cannot be negative')
        if 'label' in o and (not isinstance(o['label'],str) or len(o['label'])>1000):raise ValueError('Label must be short text')
        if o['kind']=='text':number(o.get('font_pt',10),True)
    for e in links:
        ident=e.get('id')
        if not isinstance(ident,str) or not ID.fullmatch(ident) or ident in ids:raise ValueError('Connector IDs must be unique and safe')
        ids.add(ident)
        if e.get('from') not in by_id or e.get('to') not in by_id or e['from']==e['to']:raise ValueError('Invalid connector targets')
        if e.get('from_side','right') not in SIDES or e.get('to_side','left') not in SIDES:raise ValueError('Invalid side anchor')
        if e.get('evidence') not in STATES:raise ValueError('Declare connector evidence')
        if e['evidence']!='concept' and not e.get('source'):raise ValueError('Connector evidence needs a locator')
        color(e.get('stroke','#333333'));number(e.get('stroke_pt',0.9),True)
        if e.get('style','solid') not in {'solid','dashed'}:raise ValueError('Unsupported connector style')
    return scene

def anchor(obj,side):
    x,y,w,h=(obj[k] for k in ('x','y','width','height'))
    return {'left':(x,y+h/2),'right':(x+w,y+h/2),'top':(x+w/2,y),'bottom':(x+w/2,y+h)}[side]

def topology(scene):
    return {'objects':[(o['id'],o['kind'],o['role'],o['evidence'],o.get('source'),o.get('group')) for o in scene['objects']],
            'connectors':[(e['id'],e['from'],e['to'],e['evidence'],e.get('source'),e.get('from_side','right'),e.get('to_side','left')) for e in scene.get('connectors',[])]}

def edit_scene(scene,edits):
    validate(scene);result=copy.deepcopy(scene);index={o['id']:o for o in result['objects']}
    if not isinstance(edits,list):raise ValueError('Edits must be a list')
    for change in edits:
        if not isinstance(change,dict) or set(change)-{'id','dx','dy','label','fill','stroke'}:raise ValueError('Only move/label/color edits are supported')
        if change.get('id') not in index:raise ValueError('Unknown edit object')
        obj=index[change['id']]
        for key,delta in [('x','dx'),('y','dy')]:obj[key]+=number(change.get(delta,0))
        for key in ('label','fill','stroke'):
            if key in change:obj[key]=change[key]
    validate(result)
    if topology(scene)!=topology(result):raise ValueError('Scientific topology changed')
    result['revision']={'parent_scene_sha256':digest(encoded(scene)),'edits':edits,'labels_need_semantic_review':any('label' in e for e in edits)}
    return result

def svg_bytes(scene):
    validate(scene);c=scene['canvas']
    root=ET.Element(f'{{{SVG}}}svg',{'width':f"{c['width_mm']}mm",'height':f"{c['height_mm']}mm",'viewBox':f"0 0 {c['width_mm']} {c['height_mm']}"})
    ET.SubElement(root,f'{{{SVG}}}title').text=scene.get('title','Material schematic')
    ET.SubElement(root,f'{{{SVG}}}desc').text='Concept schematic; not to scale. '+scene.get('notice','')
    defs=ET.SubElement(root,f'{{{SVG}}}defs')
    marker=ET.SubElement(defs,f'{{{SVG}}}marker',{'id':'arrow_tip','viewBox':'0 0 10 10','refX':'9','refY':'5','markerWidth':'3.5','markerHeight':'3.5','orient':'auto-start-reverse'})
    ET.SubElement(marker,f'{{{SVG}}}path',{'d':'M 0 0 L 10 5 L 0 10 z','fill':'context-stroke'})
    parents={g:ET.SubElement(root,f'{{{SVG}}}g',{'id':g}) for g in scene.get('groups',[])}
    for o in scene['objects']:
        parent=parents.get(o.get('group'),root)
        attrs={'id':o['id'],'data-role':o['role'],'data-evidence':o['evidence'],'fill':o.get('fill','#FFFFFF'),'stroke':o.get('stroke','#333333'),'stroke-width':str(o.get('stroke_pt',0.7)*25.4/72)}
        if o['kind']=='rect':attrs.update({k:str(v) for k,v in {'x':o['x'],'y':o['y'],'width':o['width'],'height':o['height']}.items()});tag='rect'
        elif o['kind']=='ellipse':attrs.update({k:str(v) for k,v in {'cx':o['x']+o['width']/2,'cy':o['y']+o['height']/2,'rx':o['width']/2,'ry':o['height']/2}.items()});tag='ellipse'
        else:
            tag='text';attrs.update({'x':str(o['x']+o['width']/2),'y':str(o['y']+o['height']/2),'font-family':scene['font_family'],'font-size':str(o.get('font_pt',10)*25.4/72),'text-anchor':'middle','dominant-baseline':'central','fill':o.get('fill','#222222'),'stroke':'none'})
        element=ET.SubElement(parent,f'{{{SVG}}}{tag}',attrs)
        if tag=='text':element.text=o.get('label','')
        elif o.get('label'):raise ValueError('Use separate stable text objects for labels')
    objects={o['id']:o for o in scene['objects']}
    for e in scene.get('connectors',[]):
        a=anchor(objects[e['from']],e.get('from_side','right'));b=anchor(objects[e['to']],e.get('to_side','left'))
        attrs={'id':e['id'],'x1':str(a[0]),'y1':str(a[1]),'x2':str(b[0]),'y2':str(b[1]),'stroke':e.get('stroke','#333333'),'stroke-width':str(e.get('stroke_pt',0.9)*25.4/72),'marker-end':'url(#arrow_tip)','data-from':e['from'],'data-to':e['to'],'data-evidence':e['evidence']}
        if e.get('style')=='dashed':attrs['stroke-dasharray']='2 1.5'
        ET.SubElement(root,f'{{{SVG}}}line',attrs)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)

def export_scene(scene,out):
    validate(scene);svg=svg_bytes(scene);data=encoded(scene)
    out=Path(out)
    if out.exists():raise FileExistsError('Use a new output directory')
    manifest={'schema_version':1,'scene_sha256':digest(data),'svg_sha256':digest(svg),'topology':topology(scene),'object_count':len(scene['objects']),'connector_count':len(scene.get('connectors',[])),'group_scope':'SVG native groups; PPTX semantic group names, not native group editing','scale':scene['scale'],'scientific_certification':False}
    out.mkdir(parents=True)
    (out/'scene.json').write_bytes(data);(out/'scene.svg').write_bytes(svg);(out/'scene-manifest.json').write_bytes(encoded(manifest))
    return manifest

def inspect_pptx(pptx,scene_dir):
    folder=Path(scene_dir);scene=json.loads((folder/'scene.json').read_text(encoding='utf-8'));validate(scene)
    manifest=json.loads((folder/'scene-manifest.json').read_text(encoding='utf-8'))
    if digest((folder/'scene.json').read_bytes())!=manifest['scene_sha256'] or digest((folder/'scene.svg').read_bytes())!=manifest['svg_sha256']:raise ValueError('Scene bundle changed')
    ns={'p':'http://schemas.openxmlformats.org/presentationml/2006/main','a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
    with zipfile.ZipFile(pptx) as z:
        slides=[x for x in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',x)]
        if len(slides)!=1:raise ValueError('Expected one schematic slide')
        xml=ET.fromstring(z.read(slides[0]));pres=ET.fromstring(z.read('ppt/presentation.xml'))
    size=pres.find('p:sldSz',ns);expected=(round(scene['canvas']['width_mm']*36000),round(scene['canvas']['height_mm']*36000))
    if abs(int(size.attrib['cx'])-expected[0])>2 or abs(int(size.attrib['cy'])-expected[1])>2:raise ValueError('PPTX canvas mismatch')
    shapes={};native_ids={};duplicate_native=False
    for sp in xml.findall('.//p:sp',ns):
        pr=sp.find('p:nvSpPr/p:cNvPr',ns)
        if pr is not None:
            if pr.get('name') in shapes or pr.get('id') in native_ids:duplicate_native=True
            shapes[pr.get('name')]=sp;native_ids[pr.get('id')]=pr.get('name')
    missing=[o['id'] for o in scene['objects'] if o['id'] not in shapes]
    extra=sorted(str(n) for n in set(shapes)-{o['id'] for o in scene['objects']})
    labels=[];geometry=[];kinds=[]
    for o in scene['objects']:
        if o['id'] not in shapes:continue
        sp=shapes[o['id']];text=''.join(x.text or '' for x in sp.findall('.//a:t',ns))
        if text!=o.get('label',''):labels.append(o['id'])
        preset=sp.find('p:spPr/a:prstGeom',ns)
        if preset is None or preset.get('prst')!=('rect' if o['kind']=='text' else o['kind']):kinds.append(o['id'])
        transform=sp.find('p:spPr/a:xfrm',ns)
        if transform is None:geometry.append(o['id']);continue
        off=transform.find('a:off',ns);ext=transform.find('a:ext',ns)
        actual=[int(off.get('x')),int(off.get('y')),int(ext.get('cx')),int(ext.get('cy'))]
        wanted=[round(o[k]*36000) for k in ('x','y','width','height')]
        if any(abs(a-b)>3 for a,b in zip(actual,wanted)):geometry.append(o['id'])
    connectors=xml.findall('.//p:cxnSp',ns)
    attached=sum(e.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn',ns) is not None and e.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn',ns) is not None for e in connectors)
    side_idx={'top':'0','left':'1','bottom':'2','right':'3'}
    expected_edges={e['id']:(e['from'],e['to'],side_idx[e.get('from_side','right')],side_idx[e.get('to_side','left')]) for e in scene.get('connectors',[])}
    actual_edges={};duplicate_edges=False
    for e in connectors:
        a=e.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn',ns);b=e.find('p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn',ns)
        pr=e.find('p:nvCxnSpPr/p:cNvPr',ns);name=pr.get('name') if pr is not None else None
        if name in actual_edges:duplicate_edges=True
        if a is not None and b is not None:actual_edges[name]=(native_ids.get(a.get('id')),native_ids.get(b.get('id')),a.get('idx'),b.get('idx'))
    edge_mismatch=actual_edges!=expected_edges or duplicate_edges
    pictures=len(xml.findall('.//p:pic',ns));graphic_frames=len(xml.findall('.//p:graphicFrame',ns))
    passed=not(missing or extra or duplicate_native or labels or geometry or kinds or pictures or graphic_frames or edge_mismatch) and len(connectors)==len(scene.get('connectors',[])) and attached==len(connectors)
    return {'passed':passed,'missing_objects':missing,'extra_objects':extra,'duplicate_native_identity':duplicate_native,'label_mismatch':labels,'geometry_mismatch':geometry,'shape_kind_mismatch':kinds,'edge_target_mismatch':edge_mismatch,'native_shapes':len(shapes),'native_connectors':len(connectors),'attached_connectors':attached,'raster_pictures':pictures,'unsupported_graphic_frames':graphic_frames,'scene_sha256':manifest['scene_sha256'],'pptx_sha256':digest(Path(pptx).read_bytes()),'scope':'OOXML identity/text/geometry/target-attachment check; render/visual review remains separate'}

def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='mode',required=True)
    p=sub.add_parser('build');p.add_argument('--input',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--edits',type=Path)
    p=sub.add_parser('inspect-pptx');p.add_argument('--pptx',type=Path,required=True);p.add_argument('--scene-dir',type=Path,required=True)
    args=parser.parse_args()
    try:
        if args.mode=='build':
            scene=json.loads(args.input.read_text(encoding='utf-8-sig'))
            if args.edits:scene=edit_scene(scene,json.loads(args.edits.read_text(encoding='utf-8-sig')))
            result=export_scene(scene,args.out)
        else:result=inspect_pptx(args.pptx,args.scene_dir)
        print(json.dumps(result,ensure_ascii=False));return int(result.get('passed') is False)
    except (ValueError,KeyError,TypeError,OSError,zipfile.BadZipFile) as exc:
        print(json.dumps({'status':'error','message':str(exc)},ensure_ascii=False));return 2
if __name__=='__main__':raise SystemExit(main())
