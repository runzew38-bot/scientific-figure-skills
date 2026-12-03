"""Build M3.2 diagnostic fixtures and render the exact five-record inputs in explicit-arrow mode."""
import argparse
import base64
from copy import deepcopy
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"scripts"))
from backend_adapters import node_call, render_pngs
from crystal_structure import cartesian, dot
from dislocation_components import VERSION, scene_registration
from publication_export import png_info, raster_plan, sized_svg, stamp_density
from scene_renderer import render_svg

spec = spec_from_file_location("crystal_specimens",HERE.parent/"crystal-lattices"/"generate.py")
crystals = module_from_spec(spec)
spec.loader.exec_module(crystals)

NAMES = {"bcc-edge":"edge_dislocation","fcc-screw":"screw_dislocation",
         "fcc-slip":"slip_system","bcc-glide":"dislocation_glide"}
TITLES = {"bcc-edge":"Edge dislocation", "fcc-screw":"Screw dislocation",
          "fcc-slip":"FCC slip system","bcc-glide":"Edge glide"}


def parameters(component, host):
    edge = component in ("edge_dislocation","dislocation_glide")
    slip = component=="slip_system"
    core = [.25,-.25,.25] if edge else [1/3]*3 if slip else [.17,.31,.43]
    b = [.5,.5,.5] if edge else [.5,-.5,0]
    hkl = [-1,-1,2] if edge else [1,1,1]
    kind = "edge" if edge else "slip_system" if slip else "screw"
    field = {"model":"none" if slip else "isotropic_volterra","boundary":"open_window",
             "assumptions":"Ideal unrelaxed infinite isotropic medium sampled in an open finite window."
                           if not slip else "Perfect lattice and explicitly indexed glide system."}
    if not slip:
        field["core_cutoff_angstrom"] = .06
    if edge:
        field.update(poisson_ratio=.30,log_reference_angstrom=math.hypot(*cartesian(b,host["lattice_vectors"])))
    d = dict(dislocation_id="system" if slip else "defect",crystal_id=host["crystal_id"],
             crystal_revision=host["revision"],revision="fixture-1",dislocation_type=kind,model_type="ideal",
             evidence_status="defined_model",coordinate_system="m31_direct_fractional_cartesian_angstrom",
             burgers_vector={"coefficients":b,"basis":"a_b_c","unit":"fractional_translation"},
             slip_plane={"indices":hkl,"offset":dot(hkl,core)},slip_direction=[1,1,1] if edge else [1,-1,0],
             core_position=core,angular_tolerance_deg=.01,length_tolerance_angstrom=1e-6,
             displacement_field=field,source={"locator":"examples/dislocations/generate.py / parameters",
                                             "characterization":"definition"})
    if not slip:
        d["line_direction"] = [1,-1,0]
    if edge:
        d["half_plane_indices"] = [1,1,0]
    if component=="dislocation_glide":
        d["motion"] = {"initial_core":core,"final_core":[c+v for c,v in zip(core,b)],"direction":[1,1,1],
                       "distance_angstrom":math.hypot(*cartesian(b,host["lattice_vectors"])),"progress":0}
    if edge:
        view = dict(mode="section",camera=[1,-1,0],up=[-1,-1,2],section_thickness_angstrom=5.68,
                    mm_per_angstrom=2.45,radius_mm=.72,show_atoms=True,plane_extent="window")
        extent = [12,9,3]
    elif slip:
        view = dict(mode="spatial",camera=[.246,-.919,.309],up=[0,0,1],mm_per_angstrom=7.4,
                    radius_mm=.7,show_atoms=False,plane_extent="unit_cell")
        extent = [4,4,4]
    else:
        view = dict(mode="spatial",camera=[1.31,.01,-.57],up=[1,-1,0],mm_per_angstrom=2.85,
                    radius_mm=.50,show_atoms=True,plane_extent="window")
        extent = [6.2,6.2,7.4]
    if component=="dislocation_glide":
        view["tracked_atom"]={"atom_id":"site2","image_shift":[0,0,0]}
    return dict(structure=host,prototype="bcc" if edge else "fcc",model=d,view=view,
                window={"center_fractional":[.5]*3 if slip else list(core),"half_lengths_angstrom":extent})


def bundle_for(name):
    component = NAMES[name]
    slip = component=="slip_system"
    glide = component=="dislocation_glide"
    proto = name.split("-")[0]
    bundle = crystals.specimen(proto,"spatial")
    for record in bundle.values():
        record.update(figure_id=name,revision="dislocation-fixture-1")
    scene,visual = bundle["scene"],bundle["visual"]
    visual["colors"]["figure_background"] = "#FFFFFF"
    lattice,title,view_label,caption = scene["objects"]
    host = lattice["geometry"]["parameters"]["structure"]
    p = parameters(component,host)
    feature = p["model"]["dislocation_id"]
    mechanism = bundle["mechanism"]
    evidence = {"status":"reported","source_ids":["design"]}
    mechanism["objects"][feature] = {"label":TITLES[name],"object_type":"slip_system" if slip else "defect",
                                     "evidence":evidence}
    mechanism.update(question="What do the indexed plane, signed translation and material sites imply in this model?",
                     claim={"text":TITLES[name]+" in a defined ideal lattice.","evidence":evidence})
    mechanism["objects"]["cell"]["label"] = "Reference lattice"
    mechanism["relations"]["contains"].update(subject="cell",object=feature)
    mechanism["sources"]["design"]["locator"] = p["model"]["source"]["locator"]
    mechanism["sources"]["design"]["metadata"].update(title="Ideal dislocation and slip test geometry",
                identifier="sfd-m3.2-ideal-fixtures",location={"section":"parameters"})
    if not slip:
        theory=deepcopy(mechanism["sources"]["design"])
        theory["locator"]="https://www.ctcms.nist.gov/potentials/atomman/tutorial/4.4._Volterra_dislocation_solutions.html"
        theory["metadata"].update(title="atomman tutorial 4.4: Volterra dislocation solutions",
                                  identifier=theory["locator"],location={"section":"Isotropic solution"})
        mechanism["sources"]["field"]=theory
        mechanism["claim"]["evidence"]={"status":"reported","source_ids":["design","field"]}
    visual["hierarchy"].update(primary=[feature],secondary=["sites","cell"])
    visual.update(archetype="Successive material states" if glide else "Single indexed feature",
                  shape_language="Editable material sites, line and slip plane")
    visual["focus"]["message"] = TITLES[name]
    node = deepcopy(lattice)
    node.update(id="feature",scientific_ids=[feature,"sites","cell"],
                geometry={"component":component,"component_version":VERSION,"parameters":p})
    title["text"]["content"] = TITLES[name]+("  ·  initial" if glide else "")
    view_label["text"]["content"] = {"bcc-edge":"BCC   ·   ½[111] on (−1 −1 2)   ·   normal section",
        "fcc-screw":"FCC   ·   ½[1 −1 0] on (111)   ·   oblique view",
        "fcc-slip":"(111)   ·   [1 −1 0]   ·   oblique view",
        "bcc-glide":"BCC   ·   fixed material section   ·   ½[111]"}[name]
    caption["text"]["content"] = ("Amber: terminating sheet    Ring: core    b: Burgers vector" if edge_case(name)
                                  else "Violet: one material turn    Rise: one signed b" if not slip
                                  else "s: slip direction    b: Burgers vector    Green: (111)")
    scene["objects"] = ([lattice] if slip else [])+[node,title,view_label,caption]
    scene["component_registry"] = (scene["component_registry"] if slip else [])+[scene_registration(component)]
    a, = bundle["panels"]["panels"]
    a["inherit"] = [item["id"] for item in scene["objects"]]
    if glide:
        visual["reading_direction"]="left_to_right"
        visual["composition"]["columns"]=2
        visual["composition"]["placement"]["b"] = {"row":1,"column":2,"viewport":{
            "x_mm":101,"y_mm":4,"width_mm":92,"height_mm":84}}
        scene["figure_canvas"]["width_mm"] = 197
        final = deepcopy(node)
        model = final["geometry"]["parameters"]["model"]
        model["core_position"] = model["motion"]["final_core"]
        model["motion"]["progress"] = 1
        final_title = deepcopy(title)
        final_title["text"]["content"] = "Edge glide  ·  final"
        from dislocation_model import sample_atoms, resolve, sub
        def tracked_position(params):
            frame = resolve(component,params)
            return next(a.position for a in sample_atoms(params,frame) if a.atom_id=="site2" and a.shift==(0,0,0))
        shift = dot(sub(tracked_position(final["geometry"]["parameters"]),tracked_position(p)),resolve(component,p).m)
        caption["text"]["content"] = "Blue ring: tracked site    Δu along glide = 0 Å"
        final_caption = deepcopy(caption)
        final_caption["text"]["content"] = f"Same site    Δu along glide = {shift:+.3f} Å"
        bundle["panels"]["panels"].append(dict(id="b",parent="a",inherit=["view"],add=[],remove=[],
            modify=[final,final_title,final_caption],event={"relation_ids":["contains"],"reason":"Advance core by one perfect Burgers translation on the same slip plane."}))
        bundle["panels"]["invariants"] = [{"object_id":"feature","fields":["scientific_ids","transform","anchors"],
                                         "reason":"Track the same material frame and defect across panels."}]
    return bundle


def edge_case(name):
    return name in ("bcc-edge","bcc-glide")


def generate(directory):
    directory.mkdir(parents=True,exist_ok=True)
    report = {"mode":"diagnostic","arrow_mode":"explicit","scientific_review":"pending","views":{}}
    for name in NAMES:
        bundle = bundle_for(name)
        svg = render_svg(bundle,arrow_mode="explicit")
        plan = raster_plan(bundle["scene"]["figure_canvas"],dpi=152.4)
        sized = sized_svg(svg,plan["pixels"])
        files = {name+".svg":svg,name+".bundle.json":(json.dumps(bundle,ensure_ascii=False,separators=(",",":"))+"\n").encode()}
        pngs = []
        for backend,suffix in (("sharp",""),("chrome","-chrome")):
            versions,(raw,) = render_pngs(backend,[sized],plan["pixels"])
            report.setdefault("versions",{}).update(versions)
            png = stamp_density(raw,plan["ppm"])
            if png_info(png)["pixels"]!=plan["pixels"]:
                raise ValueError(f"{name}: incorrect raster size")
            files[name+suffix+".png"] = png
            pngs.append(base64.b64encode(raw).decode())
        metric, = node_call("compare",pairs=[pngs])
        if not metric["ink_pixels"] or metric["iou"]<.8 or metric["ink_mae"]>.15:
            raise ValueError(f"{name}: cross-engine difference {metric}")
        report["views"][name] = dict(raster=plan,cross_engine=metric,sha256={k:sha256(v).hexdigest() for k,v in files.items()})
        for file,data in files.items():
            (directory/file).write_bytes(data)
    (directory/"verification.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    generate(parser.parse_args().output)
