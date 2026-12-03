"""Native editable phase and morphology projections, with immutable science inputs."""
from functools import lru_cache
from itertools import product
import json
import math
from xml.etree import ElementTree as ET

from crystal_components import VERSION, obj
from crystal_projection import EDGES
from crystal_structure import cartesian, cross, dot, unit
from dislocation_components import convex_hull
from grain_boundary_components import (PAINT, arrow, descriptor as boundary_descriptor,
    direction_glyph, label, line, miller, minus, part, plus, times, triplet, unpack_resource)
from svg_document import child

PRECIPITATES = ("precipitate", "precipitate_morphology")
COMPONENTS = (*PRECIPITATES, "phase_interface", "coherent_interface", "semi_coherent_interface",
              "incoherent_interface", "orientation_relationship", "interface_misfit_overlay")
TITLES = dict(zip(COMPONENTS, ("Precipitate", "Precipitate morphology", "Phase interface",
              "Coherent interface", "Semi-coherent interface", "Incoherent interface",
              "Orientation relationship", "Interfacial misfit dislocations"), strict=True))
CLASS_FOR = dict(coherent_interface="coherent_candidate", semi_coherent_interface="semi_coherent_candidate",
                 incoherent_interface="incoherent_candidate", interface_misfit_overlay="semi_coherent_candidate")
INK, MUTED, MATRIX, PRECIP, GREEN, DEFECT = (PAINT[s] for s in ("ink","muted","A","B","plane","defect"))
ZERO = (0.,0.,0.)


def descriptor(name):
    if name not in COMPONENTS:
        raise ValueError(f"Unknown phase component {name}")
    fields = boundary_descriptor("bicrystal")["parameter_schema"]["properties"]
    payload, string = fields["spec"], fields["title"]
    vector = fields["view"]["properties"]["camera_lab"]
    props = dict(science_id=string, source_scene_id=string, source_revision=string, title=string,
                 view=obj(dict(projection={"const":"orthographic"},camera_lab=vector,up_lab=vector),["projection"]),
                 spec=payload, resources=payload)
    required = list(props)
    if name == "interface_misfit_overlay":
        props.update(overlay=payload, precipitate=payload, precipitate_resources=payload)
    schema = obj(props, required)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    editable = (["morphology_envelope","annotations"] if name == "precipitate_morphology" else
                ["morphology_envelope","structure_projection","atomic_sites","annotations"] if name=="precipitate" else
                ["interface_plane","interface_normal","lattice_directions","annotations"])
    if name in ("phase_interface","coherent_interface"):
        editable.append("atomic_sites")
    if name in ("phase_interface","semi_coherent_interface","incoherent_interface","interface_misfit_overlay"):
        editable.append("surface_nets")
    if name == "interface_misfit_overlay":
        editable.extend(("dislocation_line","burgers_vector","morphology_inset"))
    return dict(component_id=name, component_version=VERSION, parameter_schema=schema, coordinate_system="node_local_mm",
                default_anchors={"origin":[0,0]}, renderer_interface="sfd.component.v1", status="implemented",
                editable_fields=editable, geometric_constraints=["Bound physical coordinates projected orthographically",
                     "Shared length scale within each physical view; independent scale and origin per inset"],
                source_requirements=["Versioned science spec, QA binding and referenced resources",
                                     "Source and geometry mode determine available editable parts"])


def scene_registration(name):
    return {k:v for k,v in descriptor(name).items() if k not in ("status","editable_fields","source_requirements")}


@lru_cache(maxsize=len(COMPONENTS))
def _validator(name):
    from jsonschema import Draft202012Validator
    return Draft202012Validator(descriptor(name)["parameter_schema"])


def _resolve(ref, resources):
    from phase_interface_model import resolve_reference
    if ref is None:
        return None
    try:
        return resolve_reference({k:ref[k] for k in ("id","revision","sha256")},resources)
    except KeyError as exc:
        raise ValueError(f"Missing referenced phase resource {exc}") from exc


def _particle_inputs(spec, resources):
    from precipitate_model import verify_precipitate_binding, validate_precipitate
    verify_precipitate_binding(spec)
    matrix = _resolve(spec["matrix_crystal_reference"],resources)
    crystal = _resolve(spec["crystal_structure_reference"],resources)
    candidate = None
    if spec["geometry_mode"]=="atomistic":
        candidate = _resolve(spec["atomic_sites_reference"],resources)
        if _resolve(spec["atom_lineage_reference"],resources) != candidate:
            raise ValueError("Atom and lineage references identify different candidates")
    qa = validate_precipitate(spec,matrix=matrix,precipitate=crystal,candidate=candidate,resources=resources)
    if qa["status"]=="blocked":
        raise ValueError(f"Blocked precipitate provenance or geometry: {qa}")
    return dict(matrix=matrix,crystal=crystal,candidate=candidate,qa=qa)


def validate_component(name, p, *, require_confirmed=False):
    _validator(name).validate(p)
    keys = ("spec","resources","overlay","precipitate","precipitate_resources")
    p = {**p,**{k:unpack_resource(p[k]) for k in keys if k in p}}
    spec, res = p["spec"],p["resources"]
    particle = name in PRECIPITATES or (name=="orientation_relationship" and "precipitate_id" in spec)
    if p["science_id"] != spec["precipitate_id" if particle else "interface_id"]:
        raise ValueError("Source identity differs from the versioned phase definition")
    if require_confirmed:
        raise ValueError("Scientific and publication review of this phase component is pending")
    if particle:
        return p,_particle_inputs(spec,res)
    from phase_interface_model import verify_phase_binding
    qa = verify_phase_binding(spec,res)
    if qa["status"]=="blocked":
        raise ValueError(f"Blocked interface geometry or provenance: {qa}")
    classification = qa["classification"]
    if name in CLASS_FOR and classification!=CLASS_FOR[name]:
        raise ValueError(f"{name} requires supported {CLASS_FOR[name]} classification, got {classification}")
    data = dict(qa=qa, matrix=_resolve(spec["matrix_crystal"],res),
                crystal=_resolve(spec["precipitate_crystal"],res),
                candidate=_resolve(spec["candidate_reference"],res),
                registry=_resolve(spec["registry_reference"],res),
                overlay=_resolve(spec["misfit_dislocation_reference"],res))
    if name=="interface_misfit_overlay":
        if data["overlay"] is None or ("overlay" in p and p["overlay"]!=data["overlay"]):
            raise ValueError("A validated interface-bound dislocation record is required")
        if ("precipitate" in p)!=("precipitate_resources" in p):
            raise ValueError("The inset requires the versioned precipitate and its sources")
        if "precipitate" in p:
            inputs = _particle_inputs(p["precipitate"],p["precipitate_resources"])
            for side in ("matrix","crystal"):
                if data[side] is None or inputs[side] != data[side]:
                    raise ValueError("Particle inset and interface must bind the same two parent crystal records")
    return p,data


class Projection:
    """Orthographic screen map; signed depth retains the inverse of the 3D frame."""
    def __init__(self, view, default_camera, default_up):
        self.front = unit(view.get("camera_lab", default_camera))
        up = view.get("up_lab", default_up)
        if abs(dot(unit(up),self.front)) > 1-1e-10 and "up_lab" not in view:
            up=min(((1,0,0),(0,1,0),(0,0,1)),key=lambda x:abs(dot(x,self.front)))
        self.right = unit(cross(up,self.front))
        self.up = cross(self.front,self.right)
        self.center, self.origin, self.scale = ZERO,(0,0),1.

    def xy(self, v):
        return dot(self.right,v), -dot(self.up,v)

    def screen(self, v):
        return plus(self.origin,times(self.scale,self.xy(minus(v,self.center))))

    def fit(self, points, box):
        xmin,ymin,xmax,ymax = box
        positions = [self.xy(p) for p in points]
        lo,hi = ([op(column) for column in zip(*positions)] for op in (min,max))
        ranges = [b-a for a,b in zip(lo,hi)]
        ratios = [extent/span for extent,span in zip((xmax-xmin,ymax-ymin),ranges) if span>1e-10]
        if not ratios:
            raise ValueError("Physical drawing has no projected extent")
        self.scale=min(ratios)
        self.origin=((xmin+xmax-self.scale*(lo[0]+hi[0]))/2,(ymin+ymax-self.scale*(lo[1]+hi[1]))/2)
        self.center=ZERO

    def metadata(self):
        return dict(screen_right=self.right,screen_up=self.up,camera_unit=self.front,
                    projection_center_angstrom=self.center,screen_center_mm=self.origin,mm_per_angstrom=self.scale)


def _points(values):
    return " ".join(f"{x:.10g},{y:.10g}" for x,y in values)


def _rot(matrix,v):
    return tuple(dot(row,v) for row in matrix)


def _metadata(group, kind, data):
    child(group,"metadata",**{"data-kind":kind}).text=json.dumps(data,allow_nan=False,ensure_ascii=False)


def _metric_bar(root, key, proj, x, y, max_mm=24):
    max_length = max_mm/proj.scale
    multiple = 10**math.floor(math.log10(max_length))
    length = max(v*multiple for v in (1,2,5,10) if v*multiple<=max_length*(1+1e-12))
    line(root,key,(x,y),(x+length*proj.scale,y),INK,.5,**{"data-length-angstrom":length})
    label(root,key+"-label",x,y-1.8,f"{length:g} Å",2.6,MUTED)


def _projected_path(root, key, points, projection, color, width, **attrs):
    return part(root,"polyline",key,points=_points(map(projection.screen,points)),
                stroke=color,fill="none",**{"stroke-width":width},**attrs)


def _label_short(value,limit=26):
    return value if len(value)<=limit else value[:limit-1]+"…"


def _draw_envelope(root, spec, settings, box, key="morphology-envelope"):
    params = spec["morphology_parameters"]
    boundary = params["boundary"]
    rotation = params["shape_rotation"]
    semi = times(.5, params["dimensions_angstrom"])
    kind = boundary["kind"]
    proj = Projection(settings,(.55,-1,.57),(0,0,1))
    shape = part(root,"g",key+"-group",**{"data-role":"morphology_envelope",
                 "data-science-id":spec["precipitate_id"],"data-source-revision":spec["revision"]})
    attrs = {"data-editor-check":"envelope","data-morphology":spec["morphology"],
             "data-dimensions-angstrom":triplet(params["dimensions_angstrom"]),
             "data-shape-rotation":json.dumps(rotation),"data-length-unit":"angstrom"}
    def lab(v):
        return _rot(rotation,v)
    theta = [math.tau*i/160 for i in range(161)]
    if kind=="ellipsoid":
        # Orthographic silhouette of a rotated ellipsoid. Its squared semiaxes are
        # eigenvalues of P R diag(a²,b²,c²) Rᵀ Pᵀ in screen coordinates.
        vec = [proj.xy(lab(tuple(r if j==i else 0 for j in range(3)))) for i,r in enumerate(semi)]
        xx = sum(x*x for x,y in vec)
        yy = sum(y*y for x,y in vec)
        xy = sum(x*y for x,y in vec)
        delta = math.hypot(xx-yy,2*xy)
        major = math.sqrt((xx+yy+delta)/2)
        minor = math.sqrt(sum((a[0]*b[1]-a[1]*b[0])**2 for i,a in enumerate(vec) for b in vec[i+1:]))/major
        angle = math.degrees(.5*math.atan2(2*xy,xx-yy))
        x,y = (box[0]+box[2])/2, (box[1]+box[3])/2
        proj.scale=min((box[2]-box[0])/(2*math.sqrt(xx)), (box[3]-box[1])/(2*math.sqrt(yy)))
        proj.origin=x,y
        part(shape,"ellipse",key,cx=x,cy=y,rx=major*proj.scale,ry=minor*proj.scale,
             transform=f"rotate({angle:.10g} {x:.10g} {y:.10g})",fill="#E8C59B",stroke=PRECIP,
             **{"stroke-width":.53},**attrs)
        for axis in range(3):
            j,k=(axis+1)%3,(axis+2)%3
            # Locate the front-facing half of each principal section by surface normal.
            local_front=[dot(proj.front,col) for col in zip(*rotation)]
            start=math.atan2(local_front[k]/semi[k],local_front[j]/semi[j])-math.pi/2
            points=[]
            for i in range(81):
                t=start+i*math.pi/80
                point=[0.,0.,0.]
                point[j],point[k]=semi[j]*math.cos(t),semi[k]*math.sin(t)
                points.append(lab(point))
            _projected_path(shape,key+"-meridian-"+str(axis),points,proj,PRECIP,.22,opacity=.62)
    elif kind=="elliptic_cylinder":
        a,b,c=semi
        rings=[[lab((a*math.cos(t),b*math.sin(t),z)) for t in theta] for z in (-c,c)]
        proj.fit(rings[0]+rings[1],box)
        front_ring=1 if dot(proj.front,lab((0,0,1)))>=0 else 0
        hull=convex_hull([proj.screen(pos) for ring in rings for pos in ring])
        part(shape,"polygon",key,points=_points(hull),fill="#C5915E",stroke=PRECIP,**{"stroke-width":.55},**attrs)
        face=rings[front_ring]
        part(shape,"polygon",key+"-cap",points=_points(map(proj.screen,face)),fill="#EDD0A9",
             stroke=PRECIP,**{"stroke-width":.36,"data-role":"plate-face"})
    elif kind=="polyhedron":
        vertices=list(map(lab,boundary["vertices_angstrom"]))
        proj.fit(vertices,box)
        hull=convex_hull(list(map(proj.screen,vertices)))
        part(shape,"polygon",key,points=_points(hull),fill="#E9C99F",stroke=PRECIP,**{"stroke-width":.55},**attrs)
        centroid=times(1/len(vertices),tuple(map(sum,zip(*vertices))))
        for i,face in enumerate(boundary["faces"]):
            corners=[vertices[j] for j in face]
            normal=cross(minus(corners[1],corners[0]),minus(corners[2],corners[0]))
            if dot(normal,minus(corners[0],centroid))<0:
                normal=times(-1,normal)
            if dot(normal,proj.front)<=1e-10:
                continue
            shade=dot(unit(normal),proj.front)
            color=("#CB9B6E","#D9AF80","#E7C59B","#F0D7B6")[min(3,int(shade*4))]
            part(shape,"polygon",f"{key}-facet-{i}",points=_points(map(proj.screen,corners)),stroke=PRECIP,
                 fill=color,**{"stroke-width":.33,"data-vertex-indices":" ".join(map(str,face))})
    else:
        raise ValueError(f"Unsupported physical boundary {kind}")
    _metadata(shape,"phase-projection",dict(**proj.metadata(),role=key,shape_rotation=rotation,
                                            dimensions_angstrom=params["dimensions_angstrom"],boundary=boundary))
    return proj


def _atom(root, proj, key, site, xyz, attrs, *, radius=1.2):
    x,y=proj.screen(xyz)
    depth=dot(minus(xyz,proj.center),proj.front)
    side=attrs["data-side"]
    part(root,"circle",key,cx=x,cy=y,r=radius,fill=MATRIX if side=="A" else PRECIP,stroke="#FFFFFF",
         **{"stroke-width":.17,"data-editor-check":"atomic-site","data-xyz-angstrom":triplet(xyz),
            "data-projection-depth-angstrom":depth,"data-element":" ".join(s["element"] for s in site["species"])},**attrs)


def _seed_attrs(row):
    return {"data-atom-id":row["derived_atom_id"],"data-side":row["side"],"data-scientific-id":row["atom_lineage_id"],
            "data-parent-atom-id":row["parent_atom_id"],"data-parent-crystal-id":row["crystal_id"],
            "data-parent-revision":row["crystal_revision"],"data-parent-image-shift":triplet(row["image_shift"]),
            "data-transform-id":row["transformation_id"],"data-output-image-shift":"0 0 0"}


def _draw_structure(root, spec, data, view):
    proj=Projection(view,(.65,-1,.62),(0,0,1))
    crystal=data["crystal"]
    mode=spec["geometry_mode"]
    key="crystal-projection"
    group=part(root,"g",key,**{"data-role":mode})
    edges=[]
    if mode=="structure_projection":
        rotation=spec["orientation_matrix"]
        if rotation is None:
            # A parent alone has an intrinsic crystal Cartesian frame.
            rotation=((1,0,0),(0,1,0),(0,0,1))
            group.set("data-coordinate-frame","intrinsic_parent_cartesian")
        else:
            group.set("data-coordinate-frame","matrix_cartesian")
        rows=crystal["lattice_vectors"]
        if rows!="unknown":
            edges=[[_rot(rotation,cartesian(p,rows)) for p in pair] for pair in EDGES]
        subset=set(spec["atomic_sites_reference"]["site_ids"])
        atoms=[]
        for site in crystal["atomic_sites"]:
            if site["atom_id"] in subset:
                xyz=_rot(rotation,site["cartesian_coordinates"])
                attrs={"data-side":"B","data-atom-id":site["atom_id"],"data-parent-atom-id":site["atom_id"],
                       "data-parent-crystal-id":crystal["crystal_id"],"data-parent-revision":crystal["revision"],
                       "data-parent-image-shift":"0 0 0","data-output-image-shift":"0 0 0"}
                atoms.append((site,xyz,attrs))
        caption="Parent unit cell" if edges else "Source-site projection"
    else:
        c=data["candidate"]
        subset=set(spec["atomic_sites_reference"]["site_ids"])
        lineage={r["derived_atom_id"]:r for r in c["atom_lineage"]}
        atoms=[(s,s["cartesian_coordinates"],_seed_attrs(lineage[s["derived_atom_id"]]))
               for s in c["structure"]["sites"] if s["derived_atom_id"] in subset]
        caption="Selected candidate sites"
        group.set("data-coordinate-frame","candidate_cartesian")
    if not atoms:
        raise ValueError("No bound sites to project")
    points=[p for edge in edges for p in edge]+[q for _,q,_ in atoms]
    projected=[proj.xy(q) for q in points]
    single_projection=all(math.dist(q,projected[0])<1e-10 for q in projected)
    if single_projection:
        # An isolated point has no measurable projected length.
        proj.center=points[0]
        proj.origin=(141,42)
    else:
        proj.fit(points,(118,29,164,55))
    for i,edge in enumerate(edges):
        line(group,key+f"-edge-{i}",*map(proj.screen,edge),MUTED,.26)
    for i,(site,xyz,attrs) in enumerate(sorted(atoms,key=lambda a:dot(a[1],proj.front))):
        _atom(group,proj,key+f"-site-{i}",site,xyz,attrs,radius=1.5)
    label(root,"structure-caption",114,66,caption,3.2,INK)
    if not single_projection:
        _metric_bar(root,"structure-scale",proj,114,76,20)
    _metadata(group,"phase-projection",dict(**proj.metadata(),role=key,projection_frame=group.get("data-coordinate-frame")))


def _particle(root, p, data):
    spec=p["spec"]
    mode=spec["geometry_mode"]
    proj=_draw_envelope(root,spec,p["view"],(12,25,98,65))
    dims=spec["dimensions"]
    role={"morphology_envelope":"Shape envelope","structure_projection":"Shape and parent-cell projection",
          "atomistic":"Shape and independently selected candidate sites"}[mode]
    phase=spec["phase_id"]
    if data["crystal"]:
        elements={s["element"] for site in data["crystal"]["atomic_sites"] for s in site["species"]}
        if len(elements)==1 and next(iter(elements)).lower()==phase.lower():
            phase=next(iter(elements))
    subtitle=phase+"   ·   "+role
    label(root,"subtitle",5,15,subtitle,3.35,MUTED)
    if mode in ("structure_projection","atomistic") and p["component"]!="precipitate_morphology":
        _draw_structure(root,spec,data,p["view"])
    else:
        label(root,"dimensions-heading",114,26,"Particle dimensions",3.7,INK,**{"font-weight":"bold"})
        for i,(key,name) in enumerate((("length","Length"),("width","Width"),("thickness","Thickness"))):
            y=35+8*i
            label(root,"dimension-"+key,114,y,name,3.15,MUTED)
            unit_label={"angstrom":"Å","um":"µm","nm":"nm"}[dims["unit"]]
            label(root,"dimension-"+key+"-value",145,y,f"{dims[key]:g} {unit_label}",3.25)
        label(root,"envelope-note",114,65,"Projected shape envelope",2.9,MUTED)
        label(root,"envelope-note-units",114,71,"Full principal-axis lengths",2.9,MUTED)
    _metric_bar(root,"morphology-scale",proj,6,78)
    matrix=data["matrix"]
    if matrix is not None:
        elements={sp["element"] for atom in matrix["atomic_sites"] for sp in atom["species"]}
        name=next(iter(elements)) if len(elements)==1 else _label_short(matrix["crystal_id"],20)
        context=part(root,"g","matrix-context",**{"data-role":"schematic-surroundings",
                     "data-parent-crystal-id":matrix["crystal_id"],"data-parent-revision":matrix["revision"],
                     "data-source-locator":matrix["source"]["locator"],
                     "data-resource-sha256":spec["matrix_crystal_reference"]["sha256"]})
        label(context,"matrix-context-label",32,77,name+" matrix  ·  schematic surroundings",2.9,MATRIX)
        # The entire label leader stays below the physical envelope box (y <= 65 mm).
        line(context,"matrix-context-leader",(62,72.7),(67,67.5),MATRIX,.32,
             **{"data-editor-check":"matrix-context-leader","data-target":"outside-projected-envelope"})
    unique=dims["length"]>dims["width"]
    if unique:
        axis=spec["morphology_parameters"]["long_axis_matrix_cartesian"]
        caption="Long axis in the matrix frame    ("+", ".join(f"{x:.3g}" for x in axis)+")"
    else:
        caption="Equal principal diameters   ·   no unique long axis" if spec["morphology"]=="spherical" else "No unique long axis"
    label(root,"particle-caption",5,86,caption,2.9,MUTED)


def _direction(root,key,proj,vector,origin,color,length,role):
    direction_glyph(root,key,proj,unit(vector),origin,color,length,.48,
                    **{"data-vector-lab":triplet(vector),"data-editor-check":role})
    # The established glyph helper creates separate native shaft and head geometry.
    head=root[-1]
    head.set("data-editor-check",role+"-head")
    head.set("data-vector-lab",triplet(vector))


def _basis_directions(root, spec, data, proj, *, y=65):
    for side,label_key,parent,color,x in (("A","matrix","matrix",MATRIX,119),("B","precipitate","crystal",PRECIP,150)):
        orientation=spec[label_key+"_orientation"]
        if orientation is None or data[parent] is None:
            continue
        v=_rot(orientation,data[parent]["lattice_vectors"][0])
        group=part(root,"g","basis-"+side,**{"data-parent-crystal-id":data[parent]["crystal_id"],
                   "data-parent-revision":data[parent]["revision"],"data-uvw":"1 0 0"})
        _direction(group,"lattice-direction-"+side,proj,v,(x,y),color,8,"lattice-direction")
        label(root,"basis-label-"+side,x-4,y+8,side+"   [100]",2.75,color)


def _plane_notes(root, spec, data, proj):
    label(root,"plane-heading",114,25,"Interface planes",3.65,INK,**{"font-weight":"bold"})
    for i,(side,key,parent,color) in enumerate((("A","matrix","matrix",MATRIX),("B","precipitate","crystal",PRECIP))):
        name=spec[key+"_phase"]
        y=33+i*8
        part(root,"circle","legend-"+side,cx=115,cy=y-.9,r=1.05,stroke="none",fill=color)
        label(root,"plane-"+side,118,y,_label_short(name,16)+"   "+miller(spec[key+"_interface_plane"],"()"),2.95,color)
    _direction(root,"interface-normal",proj,spec["interface_normal"],(116,53),GREEN,6,"interface-normal")
    label(root,"normal-label",123,52.5,"Plane normal",2.9,GREEN)
    _basis_directions(root,spec,data,proj,y=65)


def _parent_image(candidate, row, shift):
    """Recover the displayed parent site after translating a primitive surface cell.

    A conventional-cell parent ID may change for an odd primitive repeat. Resolve
    the atom in the transformed parent basis rather than copying its seed ID.
    """
    attrs=_seed_attrs(row)
    if not any(shift):
        return attrs
    side=row["side"].lower()
    parent=candidate["crystal_"+side]
    transform=candidate["transformation_"+side]["matrix"]
    basis=[_rot(transform,v) for v in parent["lattice_vectors"]]
    delta=cartesian(shift,candidate["structure"]["lattice_vectors"])
    a,b,c=basis
    det=dot(a,cross(b,c))
    translated=[dot(delta,dual)/det for dual in (cross(b,c),cross(c,a),cross(a,b))]
    initial=next(s for s in parent["atomic_sites"] if s["atom_id"]==row["parent_atom_id"])
    f=plus(plus(initial["fractional_coordinates"],row["image_shift"]),translated)
    matches=[]
    for site in parent["atomic_sites"]:
        residual=minus(f,site["fractional_coordinates"])
        offsets=tuple(round(x) for x in residual)
        if math.dist(residual,offsets)<1e-6 and site["species"]==initial["species"]:
            matches.append((site,offsets))
    if len(matches)!=1:
        raise ValueError("Periodic output image has no unique transformed parent atom")
    site,offset=matches[0]
    attrs.update({"data-parent-atom-id":site["atom_id"],"data-parent-image-shift":triplet(offset),
                  "data-seed-parent-atom-id":initial["atom_id"],"data-output-image-shift":triplet(shift)})
    return attrs


def _draw_coherent(root,p,data):
    c=data["candidate"]
    spec=p["spec"]
    plane=data["qa"]["checks"]["registry"]["plane_point_lab_angstrom"]
    rows=c["structure"]["lattice_vectors"]
    n=unit(spec["interface_normal"])
    proj=Projection(p["view"],rows[1],n)
    lineage={r["derived_atom_id"]:r for r in c["atom_lineage"]}
    group=part(root,"g","candidate-sites",**{"data-role":"atomic_candidate","data-candidate-id":c["candidate_id"],
               "data-record-sha256":spec["candidate_reference"]["sha256"]})
    samples=[]
    # One surface-cell repeat in depth and seven across; never replicate the slab along its vacuum axis.
    for i in (range(-3,4) if c["structure"]["pbc"][0] else (0,)):
        shift=(i,0,0)
        for site in c["structure"]["sites"]:
            xyz=plus(site["cartesian_coordinates"],cartesian(shift,rows))
            row=lineage[site["derived_atom_id"]]
            samples.append((site,xyz,_parent_image(c,row,shift)))
    extent=3.55
    corners=[plus(plane,plus(times(i,rows[0]),times(j,rows[1]))) for i,j in
             ((-extent,-.25),(extent,-.25),(extent,.75),(-extent,.75))]
    proj.fit([q for _,q,_ in samples]+corners,(8,23,103,70))
    edge_on=abs(dot(proj.front,n))<1e-7
    if edge_on:
        line(group,"interface-trace",proj.screen(corners[0]),proj.screen(corners[1]),GREEN,.51,
             **{"data-editor-check":"interface-trace","data-point-angstrom":triplet(plane),"data-normal-lab":triplet(n)})
    else:
        part(group,"polygon","interface-plane",points=_points(map(proj.screen,corners)),fill="#C4DFD4",stroke=GREEN,
             **{"stroke-width":.35,"data-editor-check":"interface-plane","data-vertices-angstrom":json.dumps(corners)})
    for index,(site,xyz,attrs) in enumerate(sorted(samples,key=lambda s:dot(s[1],proj.front))):
        _atom(group,proj,f"atom-{index}",site,xyz,attrs,radius=1.35)
    if not edge_on:
        plane_node=group[0]
        # Paint the plane between the far and near physical half spaces, even for a reversed camera.
        far,near=[],[]
        sign=1 if dot(proj.front,n)>0 else -1
        for atom in list(group)[1:]:
            q=tuple(map(float,atom.get("data-xyz-angstrom").split()))
            (far if sign*dot(minus(q,plane),n)<0 else near).append(atom)
        group[:]=[*far,plane_node,*near]
    _metadata(group,"phase-projection",dict(**proj.metadata(),role="atomic_candidate",image_axes=[0],
                                            plane_point_lab_angstrom=plane))
    _plane_notes(root,spec,data,proj)
    _metric_bar(root,"candidate-scale",proj,6,79)
    pairs=data["qa"]["checks"]["registry"]["pairs"]
    label(root,"face-pairs",5,86,f"Terminating sites in lateral registry   ·   {len(pairs)} pair(s) per surface cell",2.95,MUTED)


def _clip_segment(origin,axis,limits):
    # Clip the infinite indexed lattice line to an axis-aligned physical window.
    low,high=-math.inf,math.inf
    for x,dx,bounds in zip(origin,axis,limits):
        if abs(dx)<1e-13:
            if x<bounds[0]-1e-9 or x>bounds[1]+1e-9:
                return None
        else:
            t=sorted((v-x)/dx for v in bounds)
            low,high=max(low,t[0]),min(high,t[1])
    if high-low < 1e-8:
        return None
    return [plus(origin,times(t,axis)) for t in (low,high)]


def _surface_window(root, reg, proj, bounds, key, *, ticks=False):
    u,v=reg["axes_lab"]
    plane=reg["plane_point_lab_angstrom"]
    def world(xy):
        return plus(plane,plus(times(xy[0],u),times(xy[1],v)))
    corners=[world(xy) for xy in ((bounds[0][0],bounds[1][0]),(bounds[0][1],bounds[1][0]),
                                  (bounds[0][1],bounds[1][1]),(bounds[0][0],bounds[1][1]))]
    part(root,"polygon",key+"-plane",points=_points(map(proj.screen,corners)),fill="#F2F5F2",stroke=GREEN,
         **{"stroke-width":.34,"data-editor-check":"interface-plane","data-vertices-angstrom":json.dumps(corners)})
    for side,color in (("matrix",MATRIX),("precipitate",PRECIP)):
        rows=reg[side+"_rows_lab_angstrom"]
        origin=minus(reg["origin_"+side+"_lab_angstrom"],plane)
        origin=(dot(origin,u),dot(origin,v))
        rows2=[(dot(r,u),dot(r,v)) for r in rows]
        det=rows2[0][0]*rows2[1][1]-rows2[0][1]*rows2[1][0]
        floats=[((x*rows2[1][1]-y*rows2[1][0])/det,(rows2[0][0]*y-rows2[0][1]*x)/det)
                for x,y in [minus(p,origin) for p in product(*bounds)]]
        for family,(a,b) in enumerate(((0,1),(1,0))):
            values=[p[b] for p in floats]
            indices=range(math.ceil(min(values)-1e-8),math.floor(max(values)+1e-8)+1)
            # For the narrow semi-coherent overview, show only the indexed rows perpendicular
            # to m. Use the full two-family net in the local windows.
            if ticks and a==0:
                continue
            for i in indices:
                seg=_clip_segment(plus(origin,times(i,rows2[b])),rows2[a],bounds)
                if seg is None:
                    continue
                coords=list(map(world,seg))
                attrs={"stroke-dasharray":"1 .45"} if side=="precipitate" and not ticks else {}
                if i==indices.start or i==0:
                    attrs["data-editor-check"]="registry-"+side
                line(root,f"{key}-{side}-{family}-{i}",*map(proj.screen,coords),color,.24 if ticks else .30,
                     **{"data-role":"indexed-lattice-row","data-side":side,"data-family":family,
                        "data-row-index":i,"data-endpoints-angstrom":json.dumps(coords)},**attrs)
    return world


def _draw_indexed(root,p,data):
    reg=data["registry"]
    spec=p["spec"]
    n=unit(spec["interface_normal"])
    u,v=reg["axes_lab"]
    semi=reg["kind"]=="periodic_disregistry_stripes"
    proj=Projection(p["view"],n,v)
    if abs(dot(proj.front,n))<.12:
        raise ValueError("Indexed surface nets require a view resolving their two-dimensional plane")
    overlay=data["overlay"] if p["component"]=="interface_misfit_overlay" else None
    plane=reg["plane_point_lab_angstrom"]
    def point(x,y):
        return plus(plane,plus(times(x,u),times(y,v)))
    mx,my=reg["window_extent_angstrom"]
    section=part(root,"g","registry",**{"data-role":"indexed-surface-nets",
                 "data-resource-sha256":spec["registry_reference"]["sha256"]})
    if overlay is not None:
        _draw_overlay(root,p,reg,overlay,proj,data)
        return
    if semi:
        pitch=math.hypot(*reg["matrix_rows_lab_angstrom"][0])
        for i,(center,kind) in enumerate(((reg["patch_centers_angstrom"][0],"Registered patch"),
                                          (reg["core_positions_angstrom"][1],"Phase slip"))):
            a,b=center-2.1*pitch,center+2.1*pitch
            y0,y1=0,min(my,3.4*pitch)
            local=Projection(p["view"],n,v)
            local.fit([point(x,y) for x,y in product((a,b),(y0,y1))],(8+50*i,29,51+50*i,57))
            label(root,f"window-{i}-title",8+50*i,23,kind,3.1,INK,**{"font-weight":"bold"})
            _surface_window(section,reg,local,((a,b),(y0,y1)),f"registry-{i}")
            label(root,f"window-{i}-position",8+50*i,63,f"m = {center:.1f} Å",2.8,MUTED)
            _metric_bar(root,f"window-{i}-scale",local,8+50*i,73,14)
            _metadata(section,"phase-projection",dict(**local.metadata(),role=f"registry-{i}",bounds=[[a,b],[y0,y1]]))
        distance=reg["period_angstrom"]
        label(root,"evidence-caption",5,85,f"Indexed nets   ·   repeat distance {distance:.2f} Å along m",3.,MUTED)
    else:
        # A local window makes both row families legible; the full sampled footprint stays in the QA.
        length=min(mx,8*math.hypot(*reg["matrix_rows_lab_angstrom"][0]))
        width=min(my,6*math.hypot(*reg["matrix_rows_lab_angstrom"][1]))
        limits=((0,length),(0,width))
        proj.fit([point(x,y) for x,y in product(*limits)],(7,23,102,68))
        _surface_window(section,reg,proj,limits,"registry-detail")
        _metric_bar(root,"net-scale",proj,6,79)
        _metadata(section,"phase-projection",dict(**proj.metadata(),role="registry-detail",bounds=limits))
        q=data["qa"]["checks"]["registry"]
        label(root,"evidence-caption",5,86,f"Registry within tolerance   ·   {q['registered_sites']} of {q['examined_sites']} sampled sites",3.,MUTED)
    _plane_notes(root,spec,data,proj)


def _draw_overlay(root,p,reg,overlay,proj,data):
    section=part(root,"g","misfit-detail",**{"data-role":"dislocation-overlay"})
    u,v=reg["axes_lab"]
    plane=reg["plane_point_lab_angstrom"]
    def point(x,y):
        return plus(plane,plus(times(x,u),times(y,v)))
    occurrence=overlay["occurrences"][1] if len(overlay["occurrences"])>1 else overlay["occurrences"][0]
    core=occurrence["core_cartesian_angstrom"]
    mid=dot(minus(core,plane),u)
    cy=dot(minus(core,plane),v)
    pitch=math.hypot(*reg["matrix_rows_lab_angstrom"][0])
    limits=((mid-3.1*pitch,mid+3.1*pitch),(cy-2.5*pitch,cy+2.5*pitch))
    proj.fit([point(x,y) for x,y in product(*limits)],(8,23,101,60))
    _surface_window(section,reg,proj,limits,"overlay-detail")
    ends=occurrence["line_endpoints_cartesian_angstrom"]
    attrs={"data-dislocation-id":overlay["dislocation_id"],"data-occurrence-id":occurrence["occurrence_id"],
           "data-record-revision":overlay["dislocation_revision"],
           "data-source-locator":overlay["source"]["locator"]}
    line(section,"dislocation-line",*map(proj.screen,ends),DEFECT,.79,
         **{"data-editor-check":"dislocation-line","data-endpoints-angstrom":json.dumps(ends)},**attrs)
    burgers=overlay["burgers_cartesian_angstrom"]
    start,end=proj.screen(core),proj.screen(plus(core,burgers))
    arrow(section,"burgers-vector",start,end,DEFECT,.72,**{"data-editor-check":"burgers-vector",
          "data-b-angstrom":triplet(burgers),"data-start-angstrom":triplet(core)},**attrs)
    section[-1].set("data-editor-check","burgers-vector-head")
    section[-1].attrib.update(attrs)
    part(section,"circle","dislocation-core",cx=start[0],cy=start[1],r=1.01,
         fill="white",stroke=DEFECT,**{"stroke-width":.55,"data-core-angstrom":triplet(core)},**attrs)
    label(root,"burgers-label",end[0]+1.5,end[1]-1,"b",3.7,DEFECT,**{"font-style":"italic"})
    if "precipitate" in p:
        _direction(root,"interface-normal",proj,p["spec"]["interface_normal"],(97,29),GREEN,6,"interface-normal")
        label(root,"normal-label",99.6,30,"n",2.85,GREEN)
    _metadata(section,"phase-projection",dict(**proj.metadata(),role="overlay-detail",bounds=limits))
    _metric_bar(root,"overlay-scale",proj,7,58,10)
    # Preserve the physical array scale, independent of the magnified core window.
    overview=Projection(p["view"],proj.front,proj.up)
    all_ends=[q for occ in overlay["occurrences"] for q in occ["line_endpoints_cartesian_angstrom"]]
    overview.fit(all_ends,(10,72,100,77))
    track=part(root,"g","misfit-array",**{"data-role":"explicit-array","data-spacing-angstrom":overlay["spacing_angstrom"],
               "data-dislocation-id":overlay["dislocation_id"],"data-record-revision":overlay["dislocation_revision"],
               "data-source-locator":overlay["array_source"]["locator"]})
    centers=[occ["core_cartesian_angstrom"] for occ in overlay["occurrences"]]
    line(track,"array-spacing-guide",overview.screen(centers[0]),overview.screen(centers[-1]),MUTED,.24,
         **{"stroke-dasharray":"1 .7","data-role":"spacing-guide"})
    for i,occ in enumerate(overlay["occurrences"]):
        ends=occ["line_endpoints_cartesian_angstrom"]
        line(track,f"array-line-{i}",*map(overview.screen,ends),DEFECT,.53,
             **{"data-editor-check":"dislocation-line","data-dislocation-id":overlay["dislocation_id"],
                "data-occurrence-id":occ["occurrence_id"],"data-endpoints-angstrom":json.dumps(ends)})
    label(root,"array-spacing",7,68.4,f"Defined array   ·   D = {overlay['spacing_angstrom']:.2f} Å",2.95)
    _metadata(track,"phase-projection",dict(**overview.metadata(),role="explicit-array"))
    if "precipitate" in p:
        particle=p["precipitate"]
        inset=part(root,"g","linked-precipitate",**{"data-precipitate-id":particle["precipitate_id"],
                   "data-source-locator":particle["source"]["locator"],
                   "data-source-revision":particle["revision"],"data-association":"same_parent_crystals"})
        label(root,"inset-title",115,25,"Precipitate envelope",3.55,INK,**{"font-weight":"bold"})
        # Independent camera for the particle; the main view is along the interface normal.
        morph=_draw_envelope(inset,particle,{},(118,32,167,55),"inset-envelope")
        label(root,"inset-caption",115,63,particle["morphology"].capitalize()+"   ·   independent scale",2.85,MUTED)
        _metric_bar(root,"inset-scale",morph,115,74,22)
    else:
        _plane_notes(root,p["spec"],data,proj)
    label(root,"overlay-scope",5,86,"Indexed surface detail and specified line positions   ·   atomic core unresolved",2.9,MUTED)


def _orientation(root,p,data):
    spec=p["spec"]
    particle="precipitate_id" in spec
    report=data["qa"]["checks"]["orientation_relationship"]
    relation=(spec["orientation_relationship"] if particle else _resolve(spec["orientation_relationship"],p["resources"]))
    named=bool(relation and relation.get("name")!="unknown" and report.get("ideal_rotation_matrix"))
    ideal_only=False
    if particle:
        observed=spec["orientation_matrix"]
        ideal_only=named and observed is None
        orientations=[((1,0,0),(0,1,0),(0,0,1)),report["ideal_rotation_matrix"] if ideal_only else observed]
    else:
        orientations=[spec["matrix_orientation"],spec["precipitate_orientation"]]
        if data["qa"]["checks"]["orientations_planes"]["status"]!="pass":
            orientations=[None,None]
    proj=Projection(p["view"],(.55,-1,.64),(0,0,1))
    for i,(key,parent,color,x) in enumerate((("matrix",data["matrix"],MATRIX,43),
                                            ("precipitate",data["crystal"],PRECIP,126))):
        group=part(root,"g","or-"+key,**{"data-role":"or-frame","data-side":key})
        label(group,"or-heading-"+key,x-25,24,key.capitalize()+" frame",3.6,color,**{"font-weight":"bold"})
        if orientations[i] is None or parent is None or parent["lattice_vectors"]=="unknown":
            label(group,"or-no-frame-"+key,x-25,48,"Orientation unresolved",3,MUTED)
            continue
        orientation=orientations[i]
        group.set("data-parent-crystal-id",parent["crystal_id"])
        group.set("data-parent-revision",parent["revision"])
        if named:
            frame=report[key+"_frame_rows"]
            axes=[(frame[0],miller(relation[key]["direction"],"[]"),"direction"),
                  (frame[2],miller(relation[key]["plane"],"()")+" normal","normal")]
        else:
            axes=[(vec,title,tag) for vec,title,tag in zip(parent["lattice_vectors"],("a","b","c"),"abc")]
        for value,title,tag in axes:
            vector=_rot(orientation,value)
            _direction(group,"or-"+key+"-"+tag,proj,vector,(x,50),color,18,
                       "interface-normal" if tag=="normal" else "lattice-direction")
            tip=plus((x,50),times(19,proj.xy(unit(vector))))
            anchor="end" if tip[0]<x-.5 else "start"
            label(group,"or-label-"+key+"-"+tag,tip[0],tip[1]+(3.2 if tip[1]>50 else -.7),title,2.8,color,
                  **{"text-anchor":anchor})
        label(group,"or-parent-"+key,x-25,72,_label_short(parent["crystal_id"],23)+"   ·   "+parent["revision"],3.,MUTED)
    caption=(relation["name"]+"   ·   "+relation["variant_id"] if named else "Indexed orientation relationship unspecified")
    label(root,"or-relation",5,15,caption,3.2,MUTED)
    errors=[report.get(k) for k in ("plane_error_deg","direction_error_deg")]
    if named and all(x is not None for x in errors):
        caption=f"Signed pair comparison   ·   plane error {errors[0]:.3g}°   ·   direction error {errors[1]:.3g}°"
    elif ideal_only:
        caption="Ideal indexed variant   ·   comparison rotation unavailable"
    else:
        caption="Each view uses the available parent frame. Indexed correspondences require a stated variant."
    label(root,"or-caption",5,85,caption,2.95,MUTED)
    _metadata(root,"phase-or",dict(matrix_orientation=orientations[0],precipitate_orientation=orientations[1],
                                  indexed_relationship=relation,comparison=report,projection=proj.metadata()))


def _interface_only(root,p,data):
    spec=p["spec"]
    checked=data["qa"]["checks"]["orientations_planes"]["status"]=="pass"
    if checked:
        normal=unit(spec["interface_normal"])
        rows=data["matrix"]["lattice_vectors"]
        test=min((_rot(spec["matrix_orientation"],r) for r in rows),key=lambda r:abs(dot(unit(r),normal)))
        u=unit(minus(test,times(dot(test,normal),normal)))
        v=unit(cross(normal,u))
        proj=Projection(p["view"],plus(v,plus(times(.3,u),times(.65,normal))),normal)
        origin=(54,46)
        def display(pos):
            return plus(origin,proj.xy(pos))
        attrs={"data-origin-kind":"arbitrary_display_origin","data-normal-lab":triplet(normal)}
        if abs(dot(proj.front,normal))<1e-7:
            trace=unit(cross(proj.front,normal))
            line(root,"indexed-interface-trace",display(times(-37,trace)),display(times(37,trace)),GREEN,.56,
                 **{"data-editor-check":"interface-trace"},**attrs)
        else:
            corners=[display(plus(times(i,u),times(j,v))) for i,j in ((-30,-16),(30,-16),(30,16),(-30,16))]
            part(root,"polygon","indexed-interface-plane",points=_points(corners),fill="#D8E8E1",stroke=GREEN,
                 **{"stroke-width":.5,"data-editor-check":"interface-plane"},**attrs)
        _plane_notes(root,spec,data,proj)
        label(root,"indexed-scope",8,73,"Indexed plane at a display origin   ·   offset unspecified",2.95,MUTED)
        _metadata(root,"phase-orientation-view",dict(screen_right=proj.right,screen_up=proj.up,
                  camera_unit=proj.front,display_origin_mm=origin,physical_plane_offset_angstrom=None))
    else:
        for i,(key,color) in enumerate((("matrix",MATRIX),("precipitate",PRECIP))):
            # Conceptual regions have illustrative dimensions and no atomistic offset.
            y=28+i*18
            part(root,"rect","region-"+key,x=8,y=y,width=90,height=18,fill=("#D9E5ED","#EFDDCA")[i],
                 stroke="none",**{"data-role":"conceptual-region","data-phase":spec[key+"_phase"]})
            label(root,"region-label-"+key,12,y+11,spec[key+"_phase"],3.45,color)
        line(root,"conceptual-interface",(8,46),(98,46),GREEN,.52,
             **{"data-editor-check":"interface-trace","data-origin-kind":"arbitrary_display_origin"})
    label(root,"interface-scope",5,84,"Interface only   ·   atomic registry and defect character unresolved",3.1,MUTED)


def render(name, parameters, anchors, *, require_confirmed=False):
    p,data=validate_component(name,parameters,require_confirmed=require_confirmed)
    p["component"]=name
    spec=p["spec"]
    root=ET.Element("g",{"transform":"translate("+triplet(anchors["origin"])+")","data-feature":p["science_id"],
                    "data-evidence":spec["evidence_status"],"data-review":"pending",
                    "data-source-locator":spec["source"]["locator"],"data-source-origin":spec["source"]["origin"],
                    "data-science-revision":spec["revision"],"data-source-scene-id":p["source_scene_id"],
                    "data-source-revision":p["source_revision"]})
    title=p["title"]
    if name in PRECIPITATES and title==TITLES[name]:
        title=spec["morphology"].capitalize()+" precipitate"
    label(root,"title",5,8.5,title,5.3,INK,**{"font-weight":"bold"})
    if name in PRECIPITATES:
        _particle(root,p,data)
    elif name=="orientation_relationship":
        _orientation(root,p,data)
    else:
        scope=data["qa"]["classification"]
        if scope=="coherent_candidate":
            text="Registered terminating layers   ·   unrelaxed atomic candidate"
        elif scope=="semi_coherent_candidate":
            text="Indexed surface nets   ·   prescribed single dislocation family"
        elif scope=="incoherent_candidate":
            text="Independent rotated surface nets   ·   indexed model"
        else:
            text="Interface geometry   ·   character unresolved"
        label(root,"subtitle",5,15,text,3.1,MUTED)
        if scope=="interface_only":
            _interface_only(root,p,data)
        elif data["candidate"] is not None:
            _draw_coherent(root,p,data)
        else:
            _draw_indexed(root,p,data)
    origin=spec["source"]["origin"].replace("_"," ").capitalize()
    evidence=spec["evidence_status"].replace("_"," ")
    source_line=origin if origin.lower()==evidence.lower() else origin+"   ·   "+evidence
    label(root,"source-review",5,93,source_line+"   ·   scientific review pending",2.95,MUTED)
    def bind_parts(group, source_id, revision, locator):
        for node in group:
            if node.get("data-part"):
                ident=next((node.get(k) for k in ("data-dislocation-id","data-parent-crystal-id","data-precipitate-id",
                           "data-science-id","data-candidate-id") if node.get(k)),source_id)
                rev=next((node.get(k) for k in ("data-record-revision","data-parent-revision","data-source-revision")
                          if node.get(k)),revision)
                loc=node.get("data-source-locator",locator)
                node.attrib.update({"data-source-entity":ident,"data-entity-revision":rev,"data-source-locator":loc})
                bind_parts(node,ident,rev,loc)
    bind_parts(root,p["science_id"],spec["revision"],spec["source"]["locator"])
    _metadata(root,"phase-source",dict(science_id=p["science_id"],revision=spec["revision"],source=spec["source"],
                      evidence_status=spec["evidence_status"],source_scene_id=p["source_scene_id"],
                      source_revision=p["source_revision"],qa_binding_sha256=spec["qa"]["record_binding_sha256"]))
    return root
