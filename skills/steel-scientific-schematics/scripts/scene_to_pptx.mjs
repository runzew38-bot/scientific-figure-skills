/** Narrow scene bridge, independently authored. Not an arbitrary SVG converter.
 * Pass runtime paths obtained from the current Presentations skill/dependency tool.
 */
import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const options={};
const raw=process.argv.slice(2);
const experimental=raw.includes('--experimental-runtime');
const argv=raw.filter(x=>x!=='--experimental-runtime');
if(!experimental)throw Error('Experimental bridge disabled: this Windows runtime exits with 0xC0000409 after export. Use existing presentation tools or explicitly opt into --experimental-runtime; verify artifacts separately.');
for(let i=0;i<argv.length;i+=2){
  if(!argv[i]?.startsWith('--')||!argv[i+1])throw Error('Expected --option value');
  options[argv[i].slice(2)]=path.resolve(argv[i+1]);
}
for(const k of ['scene-dir','out','runtime-modules','presentation-skill','python'])if(!options[k])throw Error('Missing --'+k);
const hash=b=>crypto.createHash('sha256').update(b).digest('hex');
const sceneBytes=await fs.readFile(path.join(options['scene-dir'],'scene.json'));
const svgBytes=await fs.readFile(path.join(options['scene-dir'],'scene.svg'));
const manifest=JSON.parse(await fs.readFile(path.join(options['scene-dir'],'scene-manifest.json'),'utf8'));
if(hash(sceneBytes)!==manifest.scene_sha256||hash(svgBytes)!==manifest.svg_sha256)throw Error('Scene bundle hash mismatch');
const scene=JSON.parse(sceneBytes);
if(scene.schema_version!==1||scene.scale!=='schematic_not_to_scale')throw Error('Use validated scene schema 1');
const out=options.out;
try{await fs.stat(out);throw Error('Use a new output directory');}catch(e){if(e.code!=='ENOENT')throw e;}
const require=createRequire(path.join(options['runtime-modules'],'__runtime__.cjs'));
const {Presentation,PresentationFile,FileBlob}=await import(pathToFileURL(require.resolve('@oai/artifact-tool')).href);
process.env.RUNTIME_NODE_MODULES=options['runtime-modules'];
const {finalizePresentation}=await import(pathToFileURL(path.join(options['presentation-skill'],'container_tools/artifact_tool_utils.mjs')).href);
const px=mm=>mm*96/25.4;
const p=Presentation.create({slideSize:{width:px(scene.canvas.width_mm),height:px(scene.canvas.height_mm)}});
const slide=p.slides.add();slide.background.fill='#FFFFFF';const shapes=new Map();
for(const o of scene.objects){
  const shape=slide.shapes.add({geometry:o.kind==='text'?'textbox':o.kind,name:o.id,
    position:{left:px(o.x),top:px(o.y),width:px(o.width),height:px(o.height)},
    fill:o.kind==='text'?'none':(o.fill??'#FFFFFF'),
    line:{style:'solid',fill:o.kind==='text'?'none':o.stroke??'#333333',width:(o.stroke_pt??0.7)*96/72}});
  if(o.kind==='text'){
    shape.text=o.label??'';
    shape.text.style={fontSize:(o.font_pt??10)*96/72,typeface:scene.font_family,color:o.fill??'#222222',alignment:'center',verticalAlignment:'middle'};
    shape.text.insets=0;
  }
  shapes.set(o.id,shape);
}
for(const e of scene.connectors??[]){
  const connector=slide.shapes.connect(shapes.get(e.from),shapes.get(e.to),{
    kind:'straight',fromSide:e.from_side??'right',toSide:e.to_side??'left',
    line:{style:e.style??'solid',fill:e.stroke??'#333333',width:(e.stroke_pt??0.9)*96/72},
    tail:{type:'triangle',width:'med',length:'med'}});
  connector.name=e.id;
}
await fs.mkdir(out,{recursive:false});
const staging=path.join(out,'.staging');await fs.mkdir(staging);
const png=await p.export({slide,format:'png',scale:2});
await fs.writeFile(path.join(out,'preview.png'),new Uint8Array(await png.arrayBuffer()));
const candidate=path.join(staging,'candidate.pptx');
const draft=await PresentationFile.exportPptx(p);await draft.save(candidate);
await fs.mkdir(path.join(out,'final'));
const finalPath=path.join(out,'final','scene.pptx');
const result=await finalizePresentation({workspaceDir:out,candidatePath:candidate,finalPath,
  pythonExecutable:options.python,
  integrityValidatorPath:path.join(options['presentation-skill'],'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath:path.join(options['presentation-skill'],'container_tools/inspect_presentation_layout_geometry.py'),
  layoutArgs:['--expected-slide-size-emu',`${Math.round(scene.canvas.width_mm*36000)},${Math.round(scene.canvas.height_mm*36000)}`,'--validate-bullet-geometry','--validate-heading-fit'],
  explicitTotalSlideCount:1,requiredNativeTableOwnerSlides:[],requiredNativeChartOwnerSlides:[],
  fontPolicy:{basis:'design',families:[scene.font_family]},verifyArtifactToolImport:true,
  receiptPath:path.join(staging,'finalization-receipt.json')});
const imported=await PresentationFile.importPptx(await FileBlob.load(finalPath));
const importedPng=await imported.export({slide:imported.slides.items[0],format:'png',scale:2});
await fs.writeFile(path.join(out,'final-render.png'),new Uint8Array(await importedPng.arrayBuffer()));
const record={scene_sha256:manifest.scene_sha256,svg_sha256:manifest.svg_sha256,
  pptx_sha256:hash(await fs.readFile(finalPath)),runtime:'@oai/artifact-tool',
  scope:'scene JSON to native PPTX; no PPTX-to-SVG or arbitrary SVG conversion',
  object_ids:scene.objects.map(o=>o.id),connector_ids:(scene.connectors??[]).map(e=>e.id),
  grouping:'SVG native groups; PPTX individual named objects',finalization:result};
await fs.writeFile(path.join(out,'pptx-provenance.json'),JSON.stringify(record,null,2)+'\n');
console.log(JSON.stringify({status:'artifacts_created_runtime_exit_unverified',finalPath,scene_sha256:manifest.scene_sha256}));
