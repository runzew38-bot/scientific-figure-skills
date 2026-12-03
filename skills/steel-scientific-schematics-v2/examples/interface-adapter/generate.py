"""Reproduce the archived, synthetic M3.3.1 controls in a NEW directory.

Run with V2 Python. SFD_STRUCTURE_PYTHON selects the audited materials process.
All candidate records, including alternatives, are retained. Relative paths in
the manifest identify the three particular structures that were visualized.
"""
import argparse
import base64
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
INPUTS={"substrate":"db5220e10f4e6e32a0f2b089bea74cf0ceddc27385c94d45dbb0caed301e04e6",
        "film":"0bfddc9a897834fd14826fadd0be97cc3a477af53658edc6f60ba2b086c7a005"}


def save(path, value):
    with path.open("w",encoding="utf-8",newline="\n") as stream:
        json.dump(value,stream,ensure_ascii=False,sort_keys=True,allow_nan=False,indent=2)
        stream.write("\n")


def build_records(directory):
    from interface_adapter import (generate_coherent_interface_candidates,generate_grain_boundary_candidate,
                                   generate_zsl_matches,read_parent,versions)
    from pymatgen.analysis.interfaces.substrate_analyzer import SubstrateAnalyzer

    parents={}
    for key,expected in INPUTS.items():
        path=HERE/"inputs"/f"synthetic-{key}.vasp"
        if sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError(f"Audit input changed: {path.name}")
        parents[key]=read_parent(path,key,"fixture-1",origin="synthetic_fixture")
    substrate,film=parents["substrate"],parents["film"]
    records=directory/"records"
    records.mkdir()
    groups={}
    for case,axis,plane,angle in (("sigma3",[1,1,1],[1,1,1],60),
                                 ("sigma5",[0,0,1],[3,1,0],math.degrees(2*math.atan(1/3)))):
        c=generate_grain_boundary_candidate(substrate,interface_id=case,interface_revision="1",
                                             axis=axis,angle=angle,plane=plane,expand_times=2,max_search=20)
        save(records/(case+".json"),c)
        groups[case]=dict(record=case+".json",site_count=len(c["atom_lineage"]),
                          structure_sha256=c["output_sha256"],qa_status=c["qa_status"])
    coherent=generate_coherent_interface_candidates(substrate,film,interface_id="coherent",interface_revision="1")
    catalog=[]
    for c in coherent:
        params=c["source"]["parameters"]
        match=params["match"]["match_index"]
        name=f"coherent-t{params['termination_index']}-m{match}.json"
        save(records/name,c)
        catalog.append(dict(record=name,candidate_id=c["candidate_id"],match_index=match,
            site_count=len(c["atom_lineage"]),qa_status=c["qa_status"],structure_sha256=c["output_sha256"],
            termination=c["termination"],provider_label_counts=dict(Counter(
                row["provider_label"] for row in c["atom_lineage"]))))
    # Reproduce the audit's first generated termination+match for its *specific* 8-site illustration.
    if not catalog or catalog[0]["site_count"]!=8:
        raise ValueError("Audit coherent illustration cannot be identified in this installed version")
    groups["coherent"]=catalog[0]
    f=[[4.08,0,0],[0,4.08,0]]
    s=[[4.,0,0],[0,4.,0]]
    zsl={p:generate_zsl_matches(f,s,max_area=25,max_length_tol=tol,max_angle_tol=.002,max_area_ratio_tol=.1)
         for p,tol in (("three_percent",.03),("half_percent",.005))}
    analyzer=SubstrateAnalyzer(max_area=32,max_length_tol=.03,max_angle_tol=.002)
    comparison=[dict(film_plane=list(map(int,m.film_miller)),substrate_plane=list(map(int,m.substrate_miller)),
                     green_lagrange=m.strain.tolist(),von_mises=float(m.von_mises_strain))
                for m in analyzer.calculate(film["structure"],substrate["structure"],
                         film_millers=[(0,0,1)],substrate_millers=[(0,0,1)],lowest=False)]
    save(records/"zsl.json",dict(square_net=zsl,substrate_analyzer=dict(
        parameters=dict(max_area=32,max_length_tol=.03,max_angle_tol=.002,lowest=False,
                        film_millers=[[0,0,1]],substrate_millers=[[0,0,1]]),
        elastic_constants_supplied=False,matches=comparison)))
    save(records/"index.json",dict(versions=versions(),input_sha256=INPUTS,illustrated=groups,
                                  coherent_candidates=catalog,scientific_review="pending",
                                  record_sha256={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(records.glob("*.json"))}))


def build_previews(directory):
    from backend_adapters import node_call,render_pngs
    from interface_diagnostic import scene_for
    from publication_export import png_info,raster_plan,sized_svg,stamp_density
    from scene_renderer import render_svg
    from xml.etree.ElementTree import fromstring
    records=directory/"records"
    diagnostics=directory/"diagnostics"
    diagnostics.mkdir(exist_ok=True)
    if any(diagnostics.iterdir()):
        raise FileExistsError(diagnostics)
    manifest=json.loads((records/"index.json").read_text(encoding="utf-8"))
    report=dict(scientific_review="pending",mode="diagnostic",arrow_mode="explicit",views={})
    for name,ref in manifest["illustrated"].items():
        candidate=json.loads((records/ref["record"]).read_text(encoding="utf-8"))
        scene,view=scene_for(name,candidate)
        svg=render_svg(scene,mode="diagnostic",arrow_mode="explicit")
        xml=fromstring(svg)
        drawn=[n.get("data-node") for n in xml.iter() if (n.get("data-node") or "").startswith("atom-")]
        if sorted(drawn)!=sorted(r["derived_atom_id"] for r in candidate["atom_lineage"]):
            raise ValueError("Rendered atom identity differs from the candidate inventory")
        if any(n.tag.endswith("}marker") for n in xml.iter()):
            raise ValueError("An unexpected SVG marker survived explicit rendering")
        (diagnostics/(name+".svg")).write_bytes(svg)
        plan=raster_plan(scene["scene"]["figure_canvas"],dpi=152.4)
        sized=sized_svg(svg,plan["pixels"])
        pngs=[]
        for engine,suffix in (("sharp",""),("chrome","-chrome")):
            versions,(raw,)=render_pngs(engine,[sized],plan["pixels"])
            report.setdefault("versions",{}).update(versions)
            png=stamp_density(raw,plan["ppm"])
            if png_info(png)["pixels"]!=plan["pixels"]:
                raise ValueError(f"{name}: wrong PNG dimensions")
            (diagnostics/(name+suffix+".png")).write_bytes(png)
            pngs.append(base64.b64encode(raw).decode("ascii"))
        metric,=node_call("compare",pairs=[pngs])
        if not metric["ink_pixels"] or metric["iou"]<.80 or metric["ink_mae"]>.15:
            raise ValueError(f"{name}: cross-engine mismatch {metric}")
        report["views"][name]=dict(view=view,raster=plan,cross_engine=metric,editable_atoms=len(drawn),
            candidate_id=candidate["candidate_id"],qa_status=candidate["qa_status"],record=ref["record"],
            sha256={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(diagnostics.glob(name+".*"))+sorted(diagnostics.glob(name+"-chrome.png"))})
    save(diagnostics/"verification.json",report)


def generate(output):
    from backend_adapters import run_materials
    if output.exists():
        raise FileExistsError("Use a new directory so previously reviewed records are preserved")
    with TemporaryDirectory(dir=output.parent) as scratch:
        stage=Path(scratch)/"stage"
        stage.mkdir()
        run_materials("-X","utf8",str(Path(__file__).resolve()),str(stage),"--materials-only")
        build_previews(stage)
        stage.rename(output)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--materials-only",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.materials_only:
        build_records(args.output.resolve())
    else:
        generate(args.output.resolve())
