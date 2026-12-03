// Private JSON-stdio adapter. Only the named packages and operations can be selected.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const {createRequire} = require("node:module");
function locate(name) {
  const base = process.env.SFD_NODE_MODULES;
  if (base) return require(path.join(path.resolve(base), name));
  const fromNode = createRequire(path.join(path.dirname(process.execPath), "adapter.cjs"));
  try { return require(require.resolve(name)); }
  catch (error) {
    if (error.code !== "MODULE_NOT_FOUND") throw error;
    return fromNode(name);
  }
}
async function main(input) {
  if (input.backend === "graphviz-wasm" || input.action === "layout") {
    const viz = locate("@viz-js/viz");
    const engine = await viz.instance();
    const versions = {graphviz: viz.graphvizVersion, node: process.versions.node};
    if (input.action === "probe") return versions;
    return {versions, layout: engine.renderJSON(input.dot)};
  }
  const sharp = locate("sharp");
  if (!sharp.versions.rsvg || !sharp.format.svg?.input?.buffer) throw Error("sharp has no SVG buffer decoder");
  const versions = {sharp: sharp.versions.sharp, librsvg: sharp.versions.rsvg,
                    libvips: sharp.versions.vips, node: process.versions.node};
  if (input.action === "probe") return versions;
  if (input.action === "png") {
    const pngs = [];
    for (const svg of input.svgs) {
      const data = await sharp(Buffer.from(svg), {density: 72}).png().toBuffer();
      pngs.push(data.toString("base64"));
    }
    return {versions, pngs};
  }
  if (input.action === "compare") {
    const results = [];
    for (const pair of input.pairs) {
      const decode = async str => sharp(Buffer.from(str, "base64"))
        .flatten({background:"#fff"}).toColourspace("srgb").removeAlpha().raw().toBuffer({resolveWithObject:true});
      let images = await Promise.all(pair.map(decode));
      if (images.length === 4) {
        const difference = (base, unclipped) => {
          if (base.data.length !== unclipped.data.length) throw Error("Clip size mismatch");
          const data = Buffer.from(base.data);
          for (let j=0; j<data.length; j++) data[j]=255-Math.abs(data[j]-unclipped.data[j]);
          return {info:base.info, data};
        };
        images = [difference(images[0],images[1]),difference(images[2],images[3])];
      }
      const [a,b] = images;
      if (a.info.width !== b.info.width || a.info.height !== b.info.height) throw Error("Size mismatch");
      results.push(compare(a.data, b.data, a.info.width, a.info.height));
    }
    return results;
  }
  throw Error("Unknown backend action");
}
function compare(a,b,w,h) {
  const boxes = [[w,h,-1,-1],[w,h,-1,-1]];
  let union = 0, intersection = 0, delta = 0;
  for (let i=0; i<w*h; i++) {
    const j=i*3, x=i%w, y=Math.floor(i/w);
    const ink = [a,b].map((p,k) => {
      if (Math.min(p[j],p[j+1],p[j+2]) >= 240) return false;
      const v=boxes[k];
      v[0]=Math.min(v[0],x); v[1]=Math.min(v[1],y);
      v[2]=Math.max(v[2],x); v[3]=Math.max(v[3],y);
      return true;
    });
    if (ink[0] || ink[1]) {
      union++;
      for (let c=0;c<3;c++) delta+=Math.abs(a[j+c]-b[j+c]);
    }
    if (ink[0] && ink[1]) intersection++;
  }
  return {boxes_px:boxes.map(b=>b[2]<0?null:b), ink_pixels:union,
          iou:union?intersection/union:null, ink_mae:union?delta/(765*union):null};
}
main(JSON.parse(fs.readFileSync(0,"utf8"))).then(result=>process.stdout.write(JSON.stringify(result)))
  .catch(err=>{process.stderr.write(String(err));process.exitCode=1;});
