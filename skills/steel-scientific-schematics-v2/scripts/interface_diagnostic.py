"""Small, editable orthographic SceneSpecs for the three named synthetic controls."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
from statistics import median

from crystal_structure import dot, unit

ROOT=Path(__file__).resolve().parents[1]
TITLES={"sigma3":"Σ3 coherent twin", "sigma5":"Σ5 tilt boundary", "coherent":"Tracing a periodic image"}
WIDTH, HEIGHT=144, 82


def scene_for(name,candidate):
    template=ROOT/"examples/synthetic-renderer-test/fixture.json"
    bundle=json.loads(template.read_text(encoding="utf-8"))
    model,visual,scene,panels,qa=(bundle[k] for k in ("mechanism","visual","scene","panels","qa"))
    for record in bundle.values():
        record.update(figure_id=name,revision=candidate["interface_revision"])
    original=scene["objects"]
    path_template,connector_template,text_template=original[0],original[2],original[3]
    scene.update(objects=[],layers=["paper","interface","sites","guides","labels"],
                 panel_canvas=dict(width_mm=WIDTH,height_mm=HEIGHT),
                 figure_canvas=dict(width_mm=WIDTH+8,height_mm=HEIGHT+8))
    visual["composition"]["panel_aspect_ratio"]=WIDTH/HEIGHT
    visual["composition"]["placement"]["a"]["viewport"].update(width_mm=WIDTH,height_mm=HEIGHT)
    visual.update(archetype="Orthographic interface cross section with a separate measurement key",
        shape_language="Native, independently selectable sites and interface-normal arrow",
        colors=dict(ink="#203442",accent="#9D3424",context="#617788",a="#247680",b="#A8703C",
                    paper="#FFFFFF",weak="#CBD9D9",boundary="#44575B",fault="#BA3127"))
    visual["lines"]={"strong":dict(width_pt=1.2,pattern="solid"),"fine":dict(width_pt=.6,pattern="solid"),
                     "guide":dict(width_pt=.6,pattern="dashed")}
    visual["hierarchy"].update(primary=["interface"],secondary=["domain-a","domain-b","normal"])
    visual["focus"].update(relation_ids=["normal-direction"],message="Locate the interface and trace candidate sites")
    source=model["sources"]["design"]
    source.update(locator=candidate["candidate_id"]+" / structure.sites, atom_lineage, qa")
    source["metadata"].update(title="Generated synthetic interface candidate")
    ev={"status":"reported","source_ids":["design"]}
    def obj(title,kind):
        return dict(label=title,object_type=kind,evidence=deepcopy(ev))
    model.update(question="Where are the two parent domains and their derived sites?",
                 claim=dict(text="Generated synthetic candidate; scientific review pending.",evidence=deepcopy(ev)),
                 objects={"domain-a":obj("Side A","region"),"domain-b":obj("Side B","region"),
                          "interface":obj("Mid-gap plane guide","interface"),"normal":obj("Interface normal","field")},
                 relations={"normal-direction":dict(subject="interface",object="normal",predicate="has_normal",
                     relation_type="spatial",evidence=deepcopy(ev))})
    model["constraints"]={"midplane":dict(kind="relative_position",object_ids=["interface","domain-a","domain-b"],
        value="Guide midway between the two facing atomic layers in this orthographic projection",evidence=deepcopy(ev))}
    model["context"]["material"]["value"]="Synthetic atomistic construction"
    model["context"]["experimental_conditions"]["setting"]["value"]="Explicit synthetic cell and construction parameters"
    panels["panels"][0]["event"].update(relation_ids=["normal-direction"],reason="Inspect this unrelaxed candidate")
    qa["unresolved_issues"]=["Scientific review pending; synthetic interface diagnostic only"]

    def path(name,layer,data,fill=None,stroke=None,line=None,ids=(),at=(0,0),role="annotation"):
        p=deepcopy(path_template)
        p.update(id=name,layer=layer,scientific_ids=list(ids),semantic_role="scientific" if ids else role,
                 style=dict(fill=fill,stroke=stroke,line=line),geometry={"svg_path":data},anchors={"origin":[0,0]},
                 transform=dict(translate=list(at),rotate_deg=0,scale=[1,1],pivot=[0,0]))
        scene["objects"].append(p)
        return p

    def text(name,value,point,size,*,fill="ink",align="start",ids=()):
        p=deepcopy(text_template)
        p.update(id=name,layer="labels",scientific_ids=list(ids),semantic_role="annotation",
                 anchors={"origin":list(point)},style=dict(fill=fill,stroke=None,line=None))
        p["text"].update(content=value,font_family="Arial",size_pt=size,align=align)
        scene["objects"].append(p)
        return p

    def disk(r):
        return f"M{-r} 0 a{r} {r} 0 1 0 {2*r} 0 a{r} {r} 0 1 0 {-2*r} 0 Z"

    path("page","paper",f"M0 0H{WIDTH}V{HEIGHT}H0Z",fill="paper",role="layout")
    text("title",TITLES[name],(4,8),15)
    atoms=candidate["structure"]["sites"]
    normal=unit(candidate["interface_normal"])
    rows=candidate["structure"]["lattice_vectors"]
    tangent=unit([x+.371*y for x,y in zip(*rows[:2])])
    coord={p["derived_atom_id"]:(dot(p["cartesian_coordinates"],normal),-dot(p["cartesian_coordinates"],tangent))
           for p in atoms}
    xs,ys=zip(*coord.values())
    sx,sy=min(xs),min(ys)
    scale=min(84/max(max(xs)-sx,1e-8),43/max(max(ys)-sy,1e-8))
    def project(x,y):
        return (49+(x-(sx+max(xs))/2)*scale,43+(y-(sy+max(ys))/2)*scale)
    levels={s:[coord[p["derived_atom_id"]][0] for p in atoms if p["side"]==s] for s in "AB"}
    lo,hi=sorted("AB",key=lambda s:median(levels[s]))
    if max(levels[lo])>min(levels[hi])+1e-5:
        raise ValueError("The projection does not separate the two slabs; a plane cannot be inferred")
    face=(max(levels[lo])+min(levels[hi]))/2
    xx=project(face,0)[0]
    guide=path("interface-guide","interface","M0 0 v48",stroke="boundary",line="guide",ids=["interface"],at=(xx,17))
    guide["anchors"]["arrow"]=[0,0]
    text("normal-tip","n",(xx+9,17),8,ids=["normal"])
    end=scene["objects"][-1]
    end["anchors"]["arrow"]=[xx+7,17]
    arr=deepcopy(connector_template)
    arr.update(id="normal-arrow",layer="guides",scientific_ids=["interface","normal"],
               style=dict(fill=None,stroke="ink",line="strong"))
    arr["connector"].update(relation_id="normal-direction",start=dict(node_id="interface-guide",anchor="arrow"),
                            end=dict(node_id="normal-tip",anchor="arrow"),routing={"type":"straight"})
    scene["objects"].append(arr)
    lineages=candidate["atom_lineage"]
    highlighted=[]
    selected=None
    if name=="sigma5":
        # Pick an actual, shortest same-cell pair so the drawn segment needs no wrapped extrapolation.
        contacts=[p for p in candidate["qa"]["short_contacts"] if p["pair_pbc_shift"]==[0,0,0]]
        if not contacts: raise ValueError("This diagnostic needs an actual unwrapped short pair")
        selected=min(contacts,key=lambda p:p["distance_angstrom"])
        highlighted=[selected[k]["derived_atom_id"] for k in ("first","second")]
    elif name=="coherent":
        counts=Counter((r["side"],r["parent_atom_id"]) for r in lineages)
        group=next(k for k in sorted(counts) if counts[k]>1)
        highlighted=[r["derived_atom_id"] for r in lineages if (r["side"],r["parent_atom_id"])==group]
    radius=min(1.18,max(.62,.27*scale))
    for site in atoms:
        atom=site["derived_atom_id"]
        side=site["side"]
        xy=project(*coord[atom])
        model["objects"][atom]=obj(f"Derived site {atom} (side {side})","structure")
        path(atom,"sites",disk(radius),fill=side.lower(),ids=[atom],at=xy)
        if atom in highlighted:
            path("ring-"+atom,"guides",disk(radius+.63),stroke="fault",line="strong",ids=[atom],at=xy)
    text("key-title","Candidate check",(98,21),10)
    for s,y in (("A",29),("B",35)):
        path("swatch-"+s.lower(),"labels",disk(1.05),fill=s.lower(),at=(99,y-1),role="legend")
        elements=sorted({e["element"] for p in atoms if p["side"]==s for e in p["species"]})
        text("key-"+s.lower(),f"Side {s}   {' / '.join(elements)}",(102,y),8)
    status=candidate["qa_status"]
    if name=="sigma5":
        pa,pb=[project(*coord[i]) for i in highlighted]
        path("short-pair","guides",f"M{pa[0]} {pa[1]} L{pb[0]} {pb[1]}",stroke="fault",line="fine",ids=highlighted)
        lines=[("Short contact","fault"),(f"{selected['distance_angstrom']:.3f} Å  /  Cu–Cu","ink"),
               (f"Bulk reference  {selected['reference_distance_angstrom']:.3f} Å","ink")]
    elif name=="coherent":
        lines=[("Same parent site","accent"),(f"{len(highlighted)} periodic images","ink"),("Cu–Ni reference pending","ink")]
    else:
        lines=[("Σ3   [111]   60°","ink"),(f"{len(atoms)} resolved sites","ink"),("Geometry checks passed","ink")]
    for i,(msg,color) in enumerate(lines):
        text("note-"+str(i),msg,(98,47+5*i),8.5 if not i else 7.6,fill=color)
    text("status",{"blocked":"QA blocked","pass":"QA passed","requires_confirmation":"QA needs confirmation",
                   "warning":"QA warning"}[status],(4,72),8.5,fill="accent" if status!="pass" else "ink")
    text("review","Synthetic  ·  scientific review pending",(140,72),8,align="end")
    panels["panels"][0]["inherit"]=[p["id"] for p in scene["objects"]]
    return bundle,dict(normal=normal,tangent=tangent,projection="orthographic edge-on",
                       midgap_coordinate_angstrom=face,scale_mm_per_angstrom=scale,
                       highlighted=highlighted,short_pair=selected)
