"""Generate six diagnostic component specimens through the normal five-record renderer."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from backend_adapters import node_call, render_pngs
from crystal_components import VERSION, scene_registration
from crystal_structure import ideal_lattice
from publication_export import png_info, raster_plan, sized_svg, stamp_density
from scene_renderer import render_svg

TITLES = {"bcc": "Body-centred cubic", "fcc": "Face-centred cubic", "hcp": "Hexagonal close-packed"}
COLORS = {"bcc": "#286185", "fcc": "#277365", "hcp": "#8b502f"}
CANVAS = {"width_mm": 100, "height_mm": 92}
IDENTITY = {"translate": [0, 0], "rotate_deg": 0, "scale": [1, 1], "pivot": [0, 0]}


def specimen(name, view):
    if view not in ("plan", "spatial"):
        raise ValueError("Use plan or spatial")
    # Reuse only the shared visual defaults, pending QA and structural envelope.
    base = json.loads((HERE.parent / "synthetic-renderer-test" / "fixture.json").read_text(encoding="utf-8"))
    revision = "ideal-1"
    for item in base.values():
        item.update(figure_id=name+"-"+view, revision=revision)
    a = 3 if name == "hcp" else 4
    model = ideal_lattice(name, crystal_id=name+"-fixture", revision=revision, element="Fe",
                          a=a, c=4.8 if name=="hcp" else None,
                          source={"locator":"examples/crystal-lattices/generate.py / specimen",
                                  "parameter_origin":"arbitrary test lengths in angstrom"})
    evidence = {"status":"reported", "source_ids":["design"]}
    mechanism = base["mechanism"]
    meta = mechanism["sources"]["design"]["metadata"]
    meta.update(title=TITLES[name]+" ideal prototype and explicit fixture dimensions",
                identifier=model["source"]["prototype"], location={"section":"specimen"})
    mechanism["sources"]["design"]["locator"] = model["source"]["locator"]
    mechanism.update(question="How is the specified basis positioned within its unit cell?",
        claim={"text":"The periodic images are generated from the declared fractional basis.","evidence":evidence},
        objects={key:{"label":label,"object_type":"structure","evidence":evidence}
                 for key,label in (("cell","Unit cell"),("sites","Atomic basis"))},
        relations={"contains":{"subject":"cell","object":"sites","predicate":"contains",
                               "relation_type":"spatial","evidence":evidence}},
        constraints={"basis":{"kind":"fractional_basis","object_ids":["sites","cell"],
                              "value":"Use the explicit prototype setting and origin.","evidence":evidence}},
        context={"material":{"value":"Ideal monatomic Fe test model","evidence":evidence},
                 "experimental_conditions":{"setting":{"value":"Mathematical fixture","evidence":evidence}}})
    visual = base["visual"]
    visual.update(archetype="Single unit cell",shape_language="Editable atoms and unit-cell edges",
        focus={"relation_ids":["contains"],"message":"Locate the basis inside the cell"})
    visual["hierarchy"].update(primary=["sites"], secondary=["cell"])
    visual["composition"].update(panel_aspect_ratio=92/84, placement={"a":{"row":1,"column":1,
        "viewport":{"x_mm":4,"y_mm":4,"width_mm":92,"height_mm":84}}})
    plan = view == "plan"
    spatial_camera = [-.8,-1.6,1.5] if name=="hcp" else [.246,-.919,.309]
    params = dict(structure=model, camera=[0,0,1] if plan else spatial_camera,
                  up=[0,1,0] if plan else [0,0,1], projection="orthographic",
                  mm_per_angstrom=7.4, display_radius=.30, atom_color=COLORS[name], opacity=1, depth_sort=True,
                  basis_inset={"origin":[-34,16],"scale":.22})
    node = dict(id="lattice", scientific_ids=["sites","cell"], node_type="component", semantic_role="scientific",
                layer="shapes", transform=dict(IDENTITY,translate=[46,44]), anchors={},
                style={"fill":"ink","stroke":None,"line":None}, editable=["geometry","transform","anchors","style"],
                geometry={"component":name,"component_version":VERSION,"parameters":params})
    objects = [node]
    def label(key, content, y, size):
        objects.append(dict(id=key, scientific_ids=[], node_type="text", semantic_role="annotation",
            layer="labels", transform=IDENTITY.copy(), anchors={"origin":[4,y]},
            style={"fill":"ink","stroke":None,"line":None}, editable=["text","transform","style"],
            text={"content":content,"font_family":"Arial","size_pt":size,"align":"start"}))
    label("title", TITLES[name], 8, 15)
    label("view", "Basal view along c" if plan else "Oblique orthographic view", 13, 8)
    lengths = "a = 3 Å, c = 4.8 Å" if name=="hcp" else "a = 4 Å"
    label("caption", f"Ideal {name.upper()}  ·  {lengths}  ·  {len(model['atomic_sites'])} basis sites", 76, 8)
    scene = base["scene"]
    scene.update(objects=objects, layers=["shapes","labels"], figure_canvas=CANVAS.copy(),
                 panel_canvas={"width_mm":92,"height_mm":84}, component_registry=[scene_registration(name)])
    panel, = base["panels"]["panels"]
    panel.update(event={"relation_ids":["contains"],"reason":"Project the specified crystal basis."},
                 inherit=[n["id"] for n in objects])
    return base


def generate(directory):
    directory.mkdir(parents=True,exist_ok=True)
    svgs = {name+"-"+view:render_svg(specimen(name,view)) for name in TITLES for view in ("plan","spatial")}
    plan = raster_plan(CANVAS,dpi=152.4)
    sized = [sized_svg(svg,plan["pixels"]) for svg in svgs.values()]
    sharp_version, sharp = render_pngs("sharp",sized,plan["pixels"])
    chrome_version, chrome = render_pngs("chrome",sized,plan["pixels"])
    pairs = [[base64.b64encode(p).decode() for p in pair] for pair in zip(sharp,chrome,strict=True)]
    comparisons = node_call("compare",pairs=pairs)
    report = dict(structure_type="ideal", evidence_status="defined_model", scientific_review="pending",
                  versions={**sharp_version,**chrome_version}, raster=plan, views={})
    for (key,svg), a,b,metric in zip(svgs.items(),sharp,chrome,comparisons,strict=True):
        if not metric["ink_pixels"] or metric["iou"] < .80 or metric["ink_mae"] > .15:
            raise ValueError(f"{key}: inconsistent cross-engine rendering: {metric}")
        files = {key+".svg":svg, key+".png":stamp_density(a,plan["ppm"]),
                 key+"-chrome.png":stamp_density(b,plan["ppm"])}
        for filename, data in files.items():
            if filename.endswith(".png") and png_info(data)["pixels"]!=plan["pixels"]:
                raise ValueError(f"{filename}: wrong raster size")
            (directory/filename).write_bytes(data)
        report["views"][key] = {"cross_engine":metric,
                                "sha256":{k:hashlib.sha256(d).hexdigest() for k,d in files.items()}}
    (directory/"verification.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    generate(parser.parse_args().output)
