"""Trusted registry and native vector renderers for dislocations and slip."""
from functools import lru_cache
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

from crystal_components import VERSION, obj, path_text
from crystal_projection import Camera, plane_section
from crystal_structure import cartesian, dot, fractional
from dislocation_model import (IMPLEMENTED, RESERVED, add, displacement, indices, mul, resolve,
                               sample_atoms, sub)
from svg_document import child, explicit_heads

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
COLOR = {"atoms":"#688398", "plane":"#238477", "core":"#a54724", "extra":"#c17534",
         "line":"#303f53", "burgers":"#993b35", "trace":"#66529b"}


def descriptor(name):
    if name not in (*IMPLEMENTED,*RESERVED):
        raise ValueError(f"Unknown dislocation component {name}")
    contract = json.loads((CONTRACTS/"dislocation-v1.schema.json").read_text(encoding="utf-8"))
    host = json.loads((CONTRACTS/"crystal-structure-v1.schema.json").read_text(encoding="utf-8"))
    v = {"$ref":"#/$defs/xyz"}
    length = {"$ref":"#/$defs/positive"}
    view = obj({"camera":v,"up":v,"mm_per_angstrom":length,"radius_mm":length,"show_atoms":{"type":"boolean"},
                "mode":{"enum":["section","spatial"]},"section_thickness_angstrom":length,
                "plane_extent":{"enum":["window","unit_cell"]},
                "tracked_atom":obj({"atom_id":{"type":"string","minLength":1},
                                    "image_shift":{"type":"array","items":{"type":"integer"},"minItems":3,"maxItems":3}},
                                   ["atom_id","image_shift"])},
               ["camera","up","mm_per_angstrom","radius_mm","show_atoms","mode","plane_extent"])
    window = obj({"center_fractional":v, "half_lengths_angstrom":{"type":"array","items":length,"minItems":3,"maxItems":3}},
                 ["center_fractional","half_lengths_angstrom"])
    props = {"structure":{"$ref":host["$ref"]},"observed_structure":{"$ref":host["$ref"]},
             "prototype":{"enum":["bcc","fcc","hcp"]},"model":{"$ref":contract["$ref"]},"window":window,"view":view}
    schema = obj(props,["structure","prototype","model","window","view"])
    schema.update({"$schema":host["$schema"],"$defs":{**host["$defs"],**contract["$defs"]}})
    return dict(component_id=name,component_version=VERSION, parameter_schema=schema,
                default_anchors={"origin":[0,0]},coordinate_system="node_local_mm",renderer_interface="sfd.component.v1",
                geometric_constraints=["Direct-basis directions; reciprocal-basis plane normal",
                                       "Signed Burgers translation and normalized character checks"],
                editable_fields=["atoms","line","slip_plane","burgers","core","annotation"],
                source_requirements=["model.source","model.evidence_status","structure.source"],
                status="implemented" if name in IMPLEMENTED else "interface_only")


def scene_registration(name):
    return {k:v for k,v in descriptor(name).items() if k not in ("editable_fields","source_requirements","status")}


@lru_cache(maxsize=len(IMPLEMENTED))
def _validator(name):
    from jsonschema import Draft202012Validator
    return Draft202012Validator(descriptor(name)["parameter_schema"])


def validate_component(name, p, *, require_confirmed=False):
    json.dumps(p,allow_nan=False)
    _validator(name).validate(p)
    frame = resolve(name,p,require_confirmed=require_confirmed)
    view = p["view"]
    if (view["mode"]=="section") != ("section_thickness_angstrom" in view):
        raise ValueError("A physical slice thickness is required exactly for a section view")
    if name!="slip_system" and (not view["show_atoms"] or view["plane_extent"]!="window"):
        raise ValueError("Defects require material sites and the sampled slip plane")
    camera = Camera(frame.rows,dict(view,projection="orthographic"),[0,0])
    camera.center = cartesian(p["window"]["center_fractional"],frame.rows)
    atoms = sample_atoms(p,frame)
    if view["mode"]=="section":
        half = view["section_thickness_angstrom"]/2
        if abs(dot(sub(frame.core,camera.center),camera.front))>half+p["model"]["length_tolerance_angstrom"]:
            raise ValueError("The specified core or slip origin is outside the physical section")
        visible = [a for a in atoms if abs(dot(sub(a.reference,camera.center),camera.front))<=half]
        if not visible or (frame.extra_hkl and not any(a.half_plane for a in visible)):
            raise ValueError("Section misses the atoms or the identified terminating half-plane")
    else:
        visible = atoms
    if "tracked_atom" in view:
        selected = view["tracked_atom"]
        if not view["show_atoms"] or not any(a.atom_id==selected["atom_id"] and list(a.shift)==selected["image_shift"]
                                            for a in visible):
            raise ValueError("Tracked material point is absent from the visible sample")
    if view["plane_extent"]=="unit_cell":
        plane = p["model"]["slip_plane"]
        plane_section(indices(plane["indices"],p["prototype"],plane=True),plane["offset"])
    return frame,camera,visible


def convex_hull(points):
    points = sorted(set(points))
    def half(seq):
        result = []
        for x,y in seq:
            while len(result)>=2:
                a,b = result[-2:]
                if (b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0])>1e-8:
                    break
                result.pop()
            result.append((x,y))
        return result
    return half(points)[:-1]+half(reversed(points))[:-1] if len(points)>1 else points


def render(name, p, anchors, *, require_confirmed=False):
    frame,cam,atoms = validate_component(name,p,require_confirmed=require_confirmed)
    cam.origin = anchors["origin"]
    d,view = p["model"],p["view"]
    kind = d["dislocation_type"]
    group = ET.Element("g",{"data-feature":d["dislocation_id"],"data-character":kind,
                            "data-model-type":d["model_type"],"data-evidence":d["evidence_status"],
                            "data-crystal-id":d["crystal_id"],"data-crystal-revision":d["crystal_revision"],
                            "data-symmetry-status":frame.symmetry_status})
    child(group,"metadata").text = json.dumps(p,sort_keys=True,ensure_ascii=False,separators=(",",":"))
    def draw(tag,key,**attrs):
        return child(group,tag,**{"data-part":key},**{k:str(v) for k,v in attrs.items()})
    def project(point):
        return cam.project(fractional(point,frame.rows))
    def path(key,points,color,width,**attrs):
        return draw("path",key,d=path_text([project(v) for v in points]),fill="none",stroke=color,
                    **{"stroke-width":width},**attrs)
    def area(key,points,color):
        return draw("polygon",key,points=" ".join(f"{x:.7g},{y:.7g}" for x,y in points),
                    fill=color,stroke=color,**{"fill-opacity":".12","stroke-width":".22"})
    def arrow(key,tail,tip,color,label,open_head=False):
        a,b = project(tail),project(tip)
        dx,dy = sub(b,a)
        if math.hypot(dx,dy)<1e-7:
            toward = dot(sub(tip,tail),cam.front)>0
            draw("circle",key,cx=a[0],cy=a[1],r=.8,stroke=color,fill="white",**{"stroke-width":.35})
            draw("text",key+"-sense",x=a[0],y=a[1]+.56,fill=color,stroke="none",
                 **{"text-anchor":"middle","font-size":1.7}).text="•" if toward else "×"
        else:
            width = .48
            path(key,[tail,tip],color,width)
            relation = d["dislocation_id"]
            explicit_heads(group,{"id":key,"stroke":color,"stroke-width":width,"data-relation":relation},
                           [a,b],"open" if open_head else "filled")
            head = group[-1]
            head.attrib.pop("id")
            head.set("data-part",key+"-head")
            head.set("data-arrow-for",key)
        draw("text",key+"-label",x=b[0]+1.2,y=b[1]-1.4,fill=color,stroke="white",
             **{"stroke-width":.7,"paint-order":"stroke","font-size":2.7,"font-family":"Arial","font-weight":"bold"}).text=label
    hx,hy,hz = p["window"]["half_lengths_angstrom"]
    cx,cy,cz = frame.local(cam.center)
    if view["plane_extent"]=="unit_cell":
        spec = d["slip_plane"]
        poly = [cartesian(f,frame.rows) for f in plane_section(indices(spec["indices"],p["prototype"],plane=True),spec["offset"])]
    else:
        poly = [frame.point(cx+sx*hx,0,cz+sz*hz) for sx,sz in ((-1,-1),(1,-1),(1,1),(-1,1))]
    area("slip-plane",[project(v) for v in poly],COLOR["plane"])
    if kind=="edge":
        group.set("data-plane-phase-winding",str(round(dot(frame.extra_hkl,d["burgers_vector"]["coefficients"]))))
        members = [project(a.position) for a in atoms if a.half_plane]
        hull = convex_hull([*members,project(frame.core)])
        if len(hull)>=3:
            area("extra-half-plane",hull,COLOR["extra"])
        else:
            draw("path","extra-half-plane",d=path_text(hull),fill="none",stroke=COLOR["extra"],**{"stroke-width":.5})
        if view["mode"]=="section":
            layers = {}
            for a in atoms:
                x,y,_ = frame.local(a.reference)
                layers.setdefault(round(y,6),{})[round(x,6)] = a.position
            for i,row in enumerate(layers.values()):
                if len(row)>1:
                    path("row-"+str(i),[row[x] for x in sorted(row)],"#c9d2d8",.20)
    depth = lambda a: dot(sub(a.position,cam.center),cam.front)
    if view["show_atoms"]:
        ordered = sorted(atoms,key=depth)
        lo,hi = depth(ordered[0]),depth(ordered[-1])
        for a in ordered:
            x,y = project(a.position)
            weight = (depth(a)-lo)/(hi-lo) if hi>lo+1e-8 else .6
            token = a.atom_id.replace("_","_u").replace("-","_h")
            key = "atom-"+token+"-"+"-".join(map(str,a.shift))
            fill = COLOR["extra"] if a.half_plane else COLOR["atoms"]
            attrs = {"data-atom-id":a.atom_id,"data-image-shift":" ".join(map(str,a.shift)),
                     "data-parent-xyz":" ".join(map(str,a.reference)),"data-xyz":" ".join(map(str,a.position)),
                     "data-half-plane":str(a.half_plane).lower()}
            if a.observed_id:
                attrs["data-observed-id"] = a.observed_id
                if kind=="screw":
                    path(key+"-displacement",[a.reference,a.position],COLOR["trace"],.28)
            draw("circle",key,cx=x,cy=y,r=view["radius_mm"]*(.85+.15*weight),fill=fill,
                 stroke="#344958",**{"stroke-width":.15,"fill-opacity":.55+.45*weight},**attrs)
        if "tracked_atom" in view:
            tracked = view["tracked_atom"]
            a = next(a for a in atoms if a.atom_id==tracked["atom_id"] and list(a.shift)==tracked["image_shift"])
            x,y = project(a.position)
            draw("circle","tracked-site",cx=x,cy=y,r=1.22,fill="none",stroke="#164b8a",
                 **{"stroke-width":.44,"data-atom-id-ref":a.atom_id,"data-image-shift":" ".join(map(str,a.shift))})
    if kind!="slip_system":
        ends = [frame.point(0,0,cz-hz),frame.point(0,0,cz+hz)]
        if math.dist(*map(project,ends))<1e-7:
            x,y = project(frame.core)
            draw("circle","dislocation-line",cx=x,cy=y,r=1.55,stroke=COLOR["line"],fill="none",
                 **{"stroke-width":.23,"data-sense":"towards" if dot(cam.front,frame.t)>0 else "away"})
        else:
            path("dislocation-line",ends,COLOR["line"],.52)
        x,y = project(frame.core)
        draw("circle","core",cx=x,cy=y,r=1.15,fill="white",stroke=COLOR["core"],**{"stroke-width":.42})
        if math.dist(*map(project,ends))<1e-7 and dot(cam.front,frame.t)<0:
            draw("path","core-centre",d=f"M{x-.45} {y-.45}l.9 .9m0 -.9l-.9 .9",fill="none",
                 stroke=COLOR["core"],**{"stroke-width":.25})
        else:
            draw("circle","core-centre",cx=x,cy=y,r=.36,fill=COLOR["core"],stroke="none")
    if kind=="screw" and d["displacement_field"]["model"]=="isotropic_volterra":
        # A transverse material circle maps to an open trace with one signed Burgers rise.
        radius = .71*min(hx,hy)
        points = []
        for i in range(65):
            angle = -math.pi+math.tau*i/64
            x,y = radius*math.cos(angle),radius*math.sin(angle)
            points.append(add(frame.point(x,y,0),displacement(frame,d["displacement_field"],kind,x,y)))
        path("one-turn-material-trace",points,COLOR["trace"],.55)
        for i,point in enumerate((points[0],points[-1])):
            x,y = project(point)
            draw("circle","trace-end-"+str(i),cx=x,cy=y,r=.62,fill=COLOR["trace"],stroke="none")
    if kind=="slip_system":
        along = math.hypot(*frame.burgers)
        tail = frame.point(-.45*along,0,-.23*along)
        arrow("slip-direction",tail,add(tail,mul(along,frame.slip)),COLOR["plane"],"s",True)
        start = frame.point(-.45*along,0,.22*along)
    else:
        start = frame.core
    if kind=="screw" and d["displacement_field"]["model"]=="isotropic_volterra":
        start = points[0]
    arrow("burgers",start,add(start,frame.burgers),COLOR["burgers"],"b")
    return group
