"""Versioned editable crystal primitives. Scientific radii and display radii have separate fields."""
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

from crystal_projection import Camera, CORNERS, EDGES, indices, periodic_images, plane_section
from crystal_structure import PROTOTYPES, check_prototype, scalar, vector
from crystal_symmetry import GROUPS
from svg_document import child

VERSION = "1.0"
IDS = (*PROTOTYPES,"unit_cell","atomic_plane","atomic_direction","atomic_cluster")
VEC = {"type":"array","minItems":3,"maxItems":3,"items":{"type":"number"}}
INDEX = dict(VEC,items={"type":"integer"})
COLOR = {"type":"string","pattern":"^#[0-9A-Fa-f]{6}$"}
POS = {"type":"number","exclusiveMinimum":0}


def obj(properties,required):
    return dict(type="object",properties=properties,required=list(required),additionalProperties=False)


def descriptor(name):
    if name not in IDS:
        raise ValueError("Unknown crystal component")
    contract = Path(__file__).resolve().parents[1] / "contracts" / "crystal-structure-v1.schema.json"
    structure_schema = json.loads(contract.read_text(encoding="utf-8"))
    props = {"structure":{"$ref":structure_schema["$ref"]}, "camera":VEC, "up":VEC,
             "projection":{"enum":["orthographic","perspective"]}, "mm_per_angstrom":POS,
             "display_radius":POS, "atom_color":COLOR, "opacity":{"type":"number","minimum":0,"maximum":1},
             "depth_sort":{"type":"boolean"}}
    req = list(props)
    props.update(eye_distance=POS, radius_mode={"enum":["display","site"]},
                 basis_inset=obj({"origin":{"type":"array","minItems":2,"maxItems":2,
                                            "items":{"type":"number"}}, "scale":POS},("origin","scale")),
                 plane=obj({"hkl":INDEX,"offset":{"type":"number"}},("hkl","offset")),
                 direction=obj({"uvw":INDEX,"tail":VEC},("uvw","tail")))
    if name=="atomic_plane":
        req.append("plane")
    elif name=="atomic_direction":
        req.append("direction")
    elif name=="atomic_cluster":
        props["site_ids"]={"type":"array","minItems":1,"uniqueItems":True,"items":{"type":"string"}}
        req.append("site_ids")
    schema = obj(props,req)
    schema.update({"$schema":structure_schema["$schema"], "$defs":structure_schema["$defs"],
                   "allOf":[{"if":{"properties":{"projection":{"const":"perspective"}}},
                             "then":{"required":["eye_distance"]}}]})
    constraints = ["Right-handed basis in angstrom","Stable source sites and periodic image offsets"]
    if name in PROTOTYPES:
        constraints.append(f"Full monatomic {name.upper()} basis in the declared conventional setting")
        group = GROUPS[name]
        constraints.append(f"Expected crystal system {group.system}, space group {group.label}")
    elif name=="atomic_plane":
        constraints.append("h*u+k*v+l*w=offset intersects the fractional cell in a polygon")
    elif name=="atomic_direction":
        constraints.append("Nonzero direct-basis [uvw] with explicit fractional tail")
    elif name=="atomic_cluster":
        constraints.append("All selected site_ids belong to the same crystal revision")
    return dict(component_id=name,component_version=VERSION,parameter_schema=schema,
                default_anchors={"origin":[0,0]},coordinate_system="node_local_mm",
                geometric_constraints=constraints,
                renderer_interface="sfd.component.v1", editable_fields=["geometry","style","transform"],
                source_requirements=["structure.source","structure.evidence_status","structure.revision"],
                status="implemented" if name in PROTOTYPES else "interface_only")


def scene_registration(name):
    fields = descriptor(name)
    return {k:v for k,v in fields.items() if k not in ("editable_fields","source_requirements","status")}


@lru_cache(maxsize=len(PROTOTYPES))
def _trusted_validator(name):
    from jsonschema import Draft202012Validator
    return Draft202012Validator(descriptor(name)["parameter_schema"])


def validate_lattice(name, parameters, *, require_confirmed=False):
    """Enforce the library contract even when a scene supplies a weaker registry record."""
    _trusted_validator(name).validate(parameters)
    status = check_prototype(name, parameters["structure"], require_confirmed=require_confirmed)
    if parameters.get("radius_mode")=="site":
        for site in parameters["structure"]["atomic_sites"]:
            if site["atomic_radius"]=="unknown":
                raise ValueError(f"{site['atom_id']}: missing physical atomic radius in angstrom")
    return status


def path_text(points):
    return "M"+" L".join(f"{x:.8g} {y:.8g}" for x,y in points)


def tint(hex_color, fraction):
    if not re.fullmatch(COLOR["pattern"],hex_color):
        raise ValueError("Expected #RRGGBB")
    return "#"+"".join(f"{round(v+(255-v)*fraction):02x}" for v in
                       (int(hex_color[i:i+2],16) for i in (1,3,5)))


def render_lattice(name, params, anchors, *, require_confirmed=False):
    s = params["structure"]
    symmetry_status = validate_lattice(name,params,require_confirmed=require_confirmed)
    cam = Camera(s["lattice_vectors"],params,anchors["origin"])
    radius,opacity = scalar(params["display_radius"]),scalar(params["opacity"])
    if radius<=0 or not 0<=opacity<=1 or type(params["depth_sort"])!=bool:
        raise ValueError("Invalid atom display style")
    g = ET.Element("g",{"data-crystal-id":s["crystal_id"],"data-structure-type":s["structure_type"],
                        "data-evidence":s["evidence_status"],"data-revision":s["revision"]})
    child(g,"metadata").text=json.dumps(s,ensure_ascii=False,sort_keys=True)
    if symmetry_status != "matched":
        g.set("data-symmetry-status", symmetry_status)
        messages = {
            "requires_confirmation": "Input space group unknown; prototype requires confirmation.",
            "candidate_consistent": "Input group unknown; explicit symmetry analysis matches the prototype.",
            "declared_group_consistent": "Declared space group matches; crystal system not separately declared.",
        }
        child(g, "desc").text = messages[symmetry_status]
    parts = []
    depths = [cam.depth(f) for f in CORNERS]
    low,high = min(depths),max(depths)
    def depth_ratio(f):
        return (cam.depth(f)-low)/(high-low)
    def add(tag,key,z,**attrs):
        attrs["data-part"]=key
        el=ET.Element(tag,{k:str(v) for k,v in attrs.items()})
        parts.append((z,el))
        return el
    corner_site = next((site for site in s["atomic_sites"] if
                       all(abs(math.remainder(v,1))<1e-8 for v in site["fractional_coordinates"])), None)
    for i,(a,b) in enumerate(EDGES):
        mid=tuple((x+y)/2 for x,y in zip(a,b))
        front=depth_ratio(mid)
        ends = [cam.project(a),cam.project(b)]
        edge = add("path","edge-"+str(i),cam.depth(mid),d=path_text(ends),
            fill="none",stroke=tint("#405768",.45*(1-front)),**{"stroke-width":.26+.12*front,
            "data-fractional-from":str(a),"data-fractional-to":str(b)})
        if opacity==1 and corner_site is not None:
            # Keep the full editable segment; clip only its ink inside opaque endpoint glyphs.
            corner_radius = corner_site["atomic_radius"] if params.get("radius_mode")=="site" else radius
            length = math.dist(*ends)
            start,stop = (corner_radius*cam.factor(f) for f in (a,b))
            if length > start+stop:
                edge.set("stroke-dasharray",f"0 {start} {length-start-stop} {stop+1}")
            else:
                edge.set("stroke-opacity","0")
    if "plane" in params:
        plane=params["plane"]
        points=plane_section(plane["hkl"],plane["offset"])
        add("polygon","plane",sum(map(cam.depth,points))/len(points),
            points=" ".join("%.8g,%.8g"%cam.project(f) for f in points),fill="#83b5a6",
            stroke="#669887",**{"stroke-width":.22,"fill-opacity":.25,"data-hkl":str(plane["hkl"])})
    for site in s["atomic_sites"]:
        site_radius = scalar(site["atomic_radius"]) if params.get("radius_mode")=="site" else radius
        for f,shift in periodic_images(site):
            x,y=cam.project(f)
            suffix="-".join(map(str,shift))
            add("circle","atom-"+site["atom_id"]+"-"+suffix,cam.depth(f),cx=x,cy=y,r=site_radius*cam.factor(f),
                fill=tint(params["atom_color"],.46*(1-depth_ratio(f))),opacity=opacity,stroke="#264455",
                **{"stroke-width":.20,"data-atom-id":site["atom_id"],"data-image-shift":" ".join(map(str,shift)),
                   "data-element":site["species"][0]["element"],"data-occupancy":site["species"][0]["occupancy"]})
    for _,el in sorted(parts,key=lambda item:item[0]) if params["depth_sort"] else parts:
        g.append(el)
    def arrow(key,tail,tip,label,color,offset,inset=None):
        a,b=cam.project(tail),cam.project(tip)
        dx,dy=b[0]-a[0],b[1]-a[1]
        if inset:
            a = inset["origin"]
            dx,dy = dx*inset["scale"],dy*inset["scale"]
            b = (a[0]+dx,a[1]+dy)
        length=math.hypot(dx,dy)
        if length<1e-7:
            towards = cam.depth(tip)>cam.depth(tail)
            child(g,"circle",cx=str(a[0]),cy=str(a[1]),r=".72",fill="white",stroke=color,
                  **{"stroke-width":".20","data-part":key,"data-projected":"towards" if towards else "away"})
            if towards:
                child(g,"circle",cx=str(a[0]),cy=str(a[1]),r=".25",fill=color,stroke="none",
                      **{"data-part":key+"-tip"})
            else:
                x,y = a
                child(g,"path",d=path_text([(x-.5,y-.5),(x+.5,y+.5)])+" "+path_text([(x-.5,y+.5),(x+.5,y-.5)]),
                      fill="none",stroke=color,**{"stroke-width":".18","data-part":key+"-tip"})
        else:
            ux,uy=dx/length,dy/length
            arm=min(1.45,length*.25)
            wings=[(b[0]-arm*ux+side*.45*arm*uy,b[1]-arm*uy-side*.45*arm*ux) for side in (-1,1)]
            child(g,"path",d=path_text([a,b])+" "+path_text([wings[0],b,wings[1]]),
                  fill="none",stroke=color,**{"stroke-width":".4","data-part":key})
        alignment = "start"
        if inset and length>=1e-7:
            offset = (1.3*ux,1.3*uy + (.9 if abs(uy)<.5 else 2 if uy>0 else 0))
            alignment = "middle" if abs(ux)<.3 else "end" if ux<0 else "start"
        child(g,"text",x=str(b[0]+offset[0]),y=str(b[1]+offset[1]),fill=color,stroke="none",
              **{"font-family":"Arial","font-size":"2.6","text-anchor":alignment,"data-part":key+"-label"}).text=label
    for i,label in enumerate(("a","b","c")):
        end=[int(j==i) for j in range(3)]
        arrow("basis-"+label,(0,0,0),end,label,"#344c59",[(1.3,2.3),(-2.7,-1),(1.1,-1)][i],
              params.get("basis_inset"))
    if "direction" in params:
        values=params["direction"]; uvw=indices(values["uvw"]);tail=vector(values["tail"])
        if any(not 0<=v<=1 for v in tail):
            raise ValueError("Direction tail outside the unit cell")
        t=min(((1-v)/d if d>0 else -v/d) for v,d in zip(tail,uvw) if d)
        if t<=0:
            raise ValueError("Direction points out of cell at its tail")
        tip=[v+t*d for v,d in zip(tail,uvw)]
        arrow("direction",tail,tip,"["+" ".join(map(str,uvw))+"]","#963f30",(1,-1))
    return g
