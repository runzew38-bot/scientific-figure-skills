"""Compare real rasters on white, with isolated objects, markers and clip differences."""
import base64
from copy import deepcopy
from xml.etree import ElementTree as ET

from backend_adapters import invoke, node_call
from publication_export import canonical_source, digest, raster_plan, sized_svg, stamp_density


def isolate(root, *, panel=None, node=None, overlays=True):
    copy = deepcopy(root)
    for parent in list(copy.iter()):
        for child in list(parent):
            key = child.get("data-panel")
            if ((key and panel and key != panel)
                    or (child.get("data-node") and node and child.get("id") != node)
                    or (child.get("data-arrow-for") and node and child.get("data-arrow-for") != node)
                    or (not overlays and child.get("id", "").startswith("diagnostic."))):
                parent.remove(child)
    return copy


def probes(svg):
    """Each label identifies its raster sample(s). Clip loss subtracts clipped/unclipped ink."""
    root = ET.fromstring(svg)
    trees, features = [], []
    def add(kind, key, *samples):
        features.append((kind,key,list(range(len(trees), len(trees)+len(samples)))))
        trees.extend(ET.tostring(sample, encoding="utf-8") for sample in samples)
    add("figure", root.get("id"), root)
    for panel in root.findall(".//*[@data-panel]"):
        name = panel.get("data-panel")
        add("viewport", name, isolate(root, panel=name))
        if panel.find(f".//*[@id='diagnostic.{name}']") is not None:
            labels = isolate(root, panel=name)
            local = labels.find(".//*[@data-panel]")
            for child in list(local):
                if child.get("id") != "diagnostic." + name:
                    local.remove(child)
                else:
                    for rect in child.findall("{*}rect"):
                        child.remove(rect)
            add("diagnostic_text", name, labels)
        clipped = isolate(root, panel=name, overlays=False)
        unclipped = deepcopy(clipped)
        owner = unclipped.find(".//*[@data-panel]")
        if "clip-path" not in owner.attrib:
            owner = unclipped.find(f".//*[@id='window.{name}']")
        del owner.attrib["clip-path"]
        add("clip_loss", name, clipped, unclipped)
        for node in panel.findall(".//*[@data-node]"):
            kind, key = node.get("data-kind"), node.get("id")
            if kind not in ("text","path","connector","image"):
                continue
            single = isolate(root, panel=name, node=key, overlays=False)
            el = single.find(".//*[@data-node]")
            if kind == "connector" and any(k.startswith("marker-") for k in el.attrib):
                markers = deepcopy(single)
                markers.find(".//*[@data-node]").set("stroke", "transparent")
                add("arrow", key, markers)
                for attr in ("marker-start","marker-end"):
                    el.attrib.pop(attr, None)
            if kind == "connector" and single.find(".//*[@data-arrow-for]") is not None:
                heads = deepcopy(single)
                heads.find(".//*[@data-node]").set("stroke", "none")
                add("arrow", key, heads)
                for parent in single.iter():
                    for head in parent.findall("*[@data-arrow-for]"):
                        parent.remove(head)
            add(kind,key,single)
    return trees, features


def compare_engines(bundle, source, *, dpi=96, **options):
    svg = canonical_source(bundle, source, **options)
    plan = raster_plan(bundle["scene"]["figure_canvas"], dpi)
    trees, features = probes(svg)
    size = plan["pixels"]
    samples = [sized_svg(s, size) for s in trees]
    versions, hashes, batches = {}, {}, []
    for backend in ("chrome", "sharp"):
        rendered = invoke(backend, "render_pngs", svgs=samples, pixels=size)
        versions[backend], pngs = rendered["versions"], rendered["output"]
        hashes[backend] = digest(stamp_density(pngs[0], plan["ppm"]))
        batches.append([base64.b64encode(png).decode() for png in pngs])
    pairs = [[batch[i] for batch in batches for i in indices] for _,_,indices in features]
    metrics = node_call("compare", pairs=pairs)
    mm_per_px = max(plan["width_mm"]/size[0],plan["height_mm"]/size[1])
    results = []
    for (kind,key,_), metric in zip(features,metrics,strict=True):
        threshold = (.60 if kind in ("text","diagnostic_text") else .35) + mm_per_px
        boxes = metric["boxes_px"]
        delta = None
        if all(b is not None for b in boxes):
            delta = max(abs(x-y) for x,y in zip(*boxes))*mm_per_px
            passed = delta <= threshold and metric["iou"] >= .55 and metric["ink_mae"] <= .22
            status = "within_tolerance" if passed else "review_required"
        elif kind=="clip_loss" and not metric["ink_pixels"]:
            status = "no_detectable_loss"
        else:
            status = "requires_measurement" if not metric["ink_pixels"] else "review_required"
        results.append(dict(feature=kind,id=key,status=status,bbox_delta_mm=delta,tolerance_mm=threshold,**metric))
    return dict(source_sha256=digest(svg), png_sha256=hashes, versions=versions, plan=plan, results=results,
                absent=[kind for kind in ("text","path","connector","arrow","image")
                        if not any(f==kind for f,_,_ in features)],
                metrics={"ink_threshold_on_white":240, "min_iou":.55, "max_ink_mae":.22,
                         "clip_loss":"Raster difference, within the figure only. Empty means below threshold."})
