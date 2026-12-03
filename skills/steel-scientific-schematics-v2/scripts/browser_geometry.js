// Browser measurements use figure millimetres, before panel clipping.
async () => {
  const root = document.documentElement, inv = root.getScreenCTM().inverse();
  return Promise.all(Array.from(root.querySelectorAll("[data-node]"), async el => {
    const m = inv.multiply(el.getScreenCTM());
    const point = (x,y) => {
      const p = new DOMPoint(x,y).matrixTransform(m);
      return [p.x,p.y];
    };
    const box = el.getBBox(), corners = [point(box.x,box.y),point(box.x+box.width,box.y),
      point(box.x,box.y+box.height),point(box.x+box.width,box.y+box.height)];
    const xs=corners.map(p=>p[0]), ys=corners.map(p=>p[1]);
    const style = getComputedStyle(el);
    // Singular values bound the physical width of a transformed stroke in all directions.
    const u=m.a*m.a+m.b*m.b, v=m.c*m.c+m.d*m.d, t=m.a*m.c+m.b*m.d;
    const disc=Math.hypot(u-v,2*t);
    const widths=[-disc,disc].map(k=>parseFloat(style.strokeWidth)*Math.sqrt(Math.max(0,(u+v+k)/2)));
    const r={id:el.id, panel:el.closest("[data-panel]").dataset.panel, node:el.dataset.node,
      kind:el.dataset.kind, bounds_mm:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)],
      stroke_mm:style.stroke==="none"?null:widths};
    if (r.stroke_mm) {
      // Conservative envelope for stroke joins and this renderer's 6 x 6 stroke-unit marker.
      // Browser geometry boxes omit paint. Only flag proximity; an ink test must decide clipping.
      const marker = el.hasAttribute("marker-start") || el.hasAttribute("marker-end")
        || el.nextElementSibling?.getAttribute("data-arrow-for") === el.id;
      const extent = widths[1]*Math.max(.5, Number(style.strokeMiterlimit)/2, marker?Math.SQRT2*6:0);
      r.paint_envelope_mm = r.bounds_mm.map((v,i)=>v+(i<2?-extent:extent));
    }
    if (el.dataset.kind==="connector") {
      const length=el.getTotalLength();
      r.endpoints_mm=[0,length].map(s=>{const p=el.getPointAtLength(s);return point(p.x,p.y);});
    }
    if (el.dataset.kind==="text") r.font=style.fontFamily;
    if (el.dataset.kind==="image") {
      const img = new Image();
      img.src = el.getAttribute("href");
      try {
        await img.decode();
        const scale = Math.min(box.width/img.naturalWidth,box.height/img.naturalHeight);
        r.bitmap = {status:"measured", pixels:[img.naturalWidth,img.naturalHeight],
          dpi_xy:[25.4/(scale*Math.hypot(m.a,m.b)),25.4/(scale*Math.hypot(m.c,m.d))]};
      } catch {
        r.bitmap = {status:"requires_measurement"};
      }
    }
    return r;
  }));
}
