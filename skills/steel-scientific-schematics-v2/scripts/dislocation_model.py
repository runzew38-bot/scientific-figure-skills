"""DislocationSpec v1. All physical tests use Cartesian angstrom and the M3.1 row basis."""
from dataclasses import dataclass
import hashlib
import itertools
from pathlib import Path
import math

from crystal_structure import cartesian, check_prototype, cross, dot, fractional, unit, validate_structure

IMPLEMENTED = {"edge_dislocation": "edge", "screw_dislocation": "screw",
               "slip_system": "slip_system", "dislocation_glide": None}
RESERVED = ("mixed_dislocation", "dislocation_pileup", "dislocation_wall", "dislocation_interaction")


def add(a, b):
    return tuple(x+y for x,y in zip(a,b,strict=True))


def sub(a, b):
    return tuple(x-y for x,y in zip(a,b,strict=True))


def mul(k, a):
    return tuple(k*x for x in a)


def indices(values, prototype, *, plane=False):
    """[UVTW] -> [U-T,V-T,W]; (hkil) -> (hkl). Coordinate scale is retained."""
    if len(values) not in (3,4) or not all(type(x) is int for x in values) or not any(values):
        raise ValueError("A nonzero integer plane or direction index is required")
    if len(values)==3:
        return tuple(values)
    u,v,t,w = values
    if prototype!="hcp" or u+v+t!=0:
        raise ValueError("Four-index notation requires HCP and zero basal index sum")
    return (u,v,w) if plane else (u-t,v-t,w)


def reciprocal(h, rows):
    # The ith Cartesian component is h dotted with the fractional form of e_i.
    return tuple(dot(h,fractional(axis,rows)) for axis in ((1,0,0),(0,1,0),(0,0,1)))


def character(line, burgers, tolerance_deg):
    if not 0<tolerance_deg<=.1:
        raise ValueError("angular_tolerance_deg must be in (0, 0.1]")
    t,b = unit(line),unit(burgers)
    limit = math.sin(math.radians(tolerance_deg))
    if abs(dot(t,b))<=limit:
        return "edge"
    if math.hypot(*cross(t,b))<=limit:
        return "screw"
    return "mixed"


@dataclass(frozen=True)
class Frame:
    rows: list
    core: tuple
    burgers: tuple
    normal: tuple
    slip: tuple
    m: tuple
    n: tuple
    t: tuple
    extra_hkl: tuple
    symmetry_status: str

    def point(self, x, y, z):
        return add(self.core,add(mul(x,self.m),add(mul(y,self.n),mul(z,self.t))))

    def local(self, point):
        delta = sub(point,self.core)
        return tuple(dot(delta,axis) for axis in (self.m,self.n,self.t))


def check_translation(coeff, sites, rows, tol):
    # A perfect translation must permute the *whole* occupied basis modulo the cell.
    for site in sites:
        translated = add(site["fractional_coordinates"],coeff)
        for target in sites:
            delta = sub(translated,target["fractional_coordinates"])
            residual = [x-round(x) for x in delta]
            if site["species"][0]["element"]==target["species"][0]["element"] and math.hypot(*cartesian(residual,rows))<=tol:
                break
        else:
            raise ValueError("Burgers coefficients are not a perfect translation of the declared lattice")


def characterized_source(observed, characterization_file, method):
    """Bind a supplied characterization artifact and the parsed coordinates by their file digests."""
    validate_structure(observed)
    if observed["structure_type"]!="file_backed" or method not in ("burgers_circuit","ovito_dxa","independent_analysis"):
        raise ValueError("Supply parsed coordinates and an explicit defect characterization method")
    path = Path(characterization_file)
    raw = path.read_bytes()
    if not raw:
        raise ValueError("Empty defect characterization artifact")
    return {"locator":path.name,"characterization":method,"characterization_sha256":hashlib.sha256(raw).hexdigest(),
            "structure_sha256":observed["source"]["sha256"]}


def validate_source(component, p, require_confirmed):
    d,host = p["model"],p["structure"]
    field,source = d["displacement_field"],d["source"]
    kind,policy = d["model_type"],field["model"]
    system_only = component=="slip_system"
    expected = {"ideal":"defined_model", "schematic":"conceptual", "structure_backed":"provided_characterization"}
    if d["evidence_status"]!=expected[kind]:
        raise ValueError("Model type and evidence status disagree")
    if kind=="schematic":
        if require_confirmed or source["characterization"]!="illustration" or policy!="schematic":
            raise ValueError("Conceptual dislocations require schematic evidence and diagnostic mode")
        if component=="dislocation_glide":
            raise ValueError("A glide sequence needs an atom displacement model")
    elif kind=="ideal":
        if source["characterization"]!="definition" or policy!=("none" if system_only else "isotropic_volterra"):
            raise ValueError("Ideal dislocation requires a documented analytical definition")
    else:
        if source["characterization"] not in ("burgers_circuit","ovito_dxa","independent_analysis") or "characterization_sha256" not in source:
            raise ValueError("Structure-backed rendering needs an independently characterized defect or slip system")
        actual = host if system_only else p.get("observed_structure")
        if not actual or actual["structure_type"]!="file_backed" or actual["source"]["sha256"]!=source.get("structure_sha256"):
            raise ValueError("Structure-backed evidence must identify the actual atomic coordinate file")
        validate_structure(actual)
        if require_confirmed and actual["source"]["origin"] not in ("computed","experimental_reported"):
            raise ValueError("Unverified or fixture coordinates require scientific confirmation")
        if policy!=("none" if system_only else "mapped_sites"):
            raise ValueError("Measured or simulated atom positions require an explicit site mapping")
    if ("observed_structure" in p)!=(policy=="mapped_sites") or ("mapping" in field)!=(policy=="mapped_sites"):
        raise ValueError("Observed coordinates and site mappings must be supplied together")
    if ("mapping_frame" in field)!=(policy=="mapped_sites"):
        raise ValueError("Mapped coordinates require an explicitly aligned Cartesian frame in angstrom")
    if kind!="structure_backed" and ("structure_sha256" in source or "characterization_sha256" in source):
        raise ValueError("An analytical or schematic field cannot claim file-backed defect evidence")
    elastic = policy=="isotropic_volterra"
    if ("poisson_ratio" in field)!=(elastic and d["dislocation_type"]=="edge"):
        raise ValueError("The isotropic edge solution requires an explicit Poisson ratio")
    if ("core_cutoff_angstrom" in field)!=elastic or ("log_reference_angstrom" in field)!=(elastic and d["dislocation_type"]=="edge"):
        raise ValueError("Record the cutoff and, for edge displacement, the logarithm reference length")


def resolve(component, p, *, require_confirmed=False):
    host,d = p["structure"],p["model"]
    proto = p["prototype"]
    symmetry = check_prototype(proto,host,require_confirmed=require_confirmed)
    if (d["crystal_id"],d["crystal_revision"])!=(host["crystal_id"],host["revision"]):
        raise ValueError("Dislocation uses a different crystal ID or revision")
    declared = d["dislocation_type"]
    required = IMPLEMENTED[component]
    if (required and declared!=required) or (component=="dislocation_glide" and declared not in ("edge","screw")):
        raise ValueError("Component and declared dislocation type disagree")
    validate_source(component,p,require_confirmed)
    rows = host["lattice_vectors"]
    coeff = d["burgers_vector"]["coefficients"]
    burgers = tuple(cartesian(coeff,rows))
    bhat = unit(burgers)
    tol = d["length_tolerance_angstrom"]
    if not 0<tol<=min(1e-4,1e-4*min(map(lambda v: math.hypot(*v),rows))) or math.hypot(*burgers)<=tol:
        raise ValueError("Invalid length tolerance relative to the lattice or Burgers magnitude")
    check_translation(coeff,host["atomic_sites"],rows,tol)
    def direction(values):
        return unit(cartesian(indices(values,proto),rows))
    hkl = indices(d["slip_plane"]["indices"],proto,plane=True)
    dual = reciprocal(hkl,rows)
    normal = unit(dual)
    slip = direction(d["slip_direction"])
    angle = d["angular_tolerance_deg"]
    if not 0<angle<=.1:
        raise ValueError("Invalid angular tolerance")
    limit = math.sin(math.radians(angle))
    if abs(dot(slip,normal))>limit or dot(hkl,indices(d["slip_direction"],proto))!=0:
        raise ValueError("Slip direction is outside the slip plane")
    if math.hypot(*cross(slip,bhat))>limit or abs(dot(bhat,normal))>limit:
        raise ValueError("Burgers vector must follow the slip direction in the slip plane")
    f = d["core_position"]
    core = tuple(cartesian(f,rows))
    if abs(dot(hkl,f)-d["slip_plane"]["offset"])/math.hypot(*dual)>tol:
        raise ValueError("Core or slip-system origin is outside the specified plane")
    if declared=="slip_system":
        if "line_direction" in d:
            raise ValueError("A standalone slip system does not define a dislocation line")
        t = unit(cross(slip,normal))
    else:
        t = direction(d["line_direction"])
        if abs(dot(t,normal))>limit or dot(hkl,indices(d["line_direction"],proto))!=0:
            raise ValueError("Dislocation line is outside the slip plane")
        actual = character(t,burgers,angle)
        if actual!=declared:
            raise ValueError(f"Declared {declared} line has {actual} character")
    m = unit(cross(normal,t))
    extra = ()
    if declared=="edge":
        extra = indices(d["half_plane_indices"],proto,plane=True)
        if dot(extra,indices(d["line_direction"],proto))!=0 or abs(dot(extra,coeff))<1e-8:
            raise ValueError("Extra half-plane must contain the line and intersect the Burgers translation")
        divisor = math.gcd(*extra)
        reduced = tuple(i//divisor for i in extra)
        doubled = (proto=="bcc" and sum(reduced)%2!=0 or
                   proto=="fcc" and len({i%2 for i in reduced})!=1)
        if divisor!=(2 if doubled else 1):
            raise ValueError("Half-plane normal must be the first reciprocal vector in this direction")
    elif "half_plane_indices" in d:
        raise ValueError("Only edge geometry has an extra half-plane")
    frame = Frame(rows,core,burgers,normal,slip,m,unit(cross(t,m)),t,extra,symmetry)
    half = p["window"]["half_lengths_angstrom"]
    centre = cartesian(p["window"]["center_fractional"],rows)
    if any(abs(x)>=bound for x,bound in zip(frame.local(centre),half)):
        raise ValueError("The feature origin must lie inside the observation window")
    if ("motion" in d)!=(component=="dislocation_glide"):
        raise ValueError("Only a glide component can carry motion states")
    if component=="dislocation_glide":
        motion = d["motion"]
        axis = direction(motion["direction"])
        if abs(dot(axis,normal))>limit or abs(dot(axis,t))>limit:
            raise ValueError("Glide must move across the line within its slip plane")
        step = mul(motion["distance_angstrom"],axis)
        start,end = (cartesian(motion[k],rows) for k in ("initial_core","final_core"))
        if math.hypot(*step)<=tol or math.dist(add(start,step),end)>tol or math.dist(add(start,mul(motion["progress"],step)),core)>tol:
            raise ValueError("Glide core, direction, distance or progress disagree")
    return frame


def displacement(frame, field, kind, x, y):
    """Right-handed (m,n,t), atan2 cut at x<0. No solution inside the declared core cutoff."""
    r = math.hypot(x,y)
    if r<=field["core_cutoff_angstrom"]:
        raise ValueError("Atomic sample inside excluded Volterra core; supply resolved coordinates or another sampling window")
    theta = math.atan2(y,x)
    if kind=="screw":
        return mul(dot(frame.burgers,frame.t)*theta/math.tau,frame.t)
    nu = field["poisson_ratio"]
    amp = dot(frame.burgers,frame.m)/math.tau
    X,Y = x/r,y/r
    ux = amp*(theta+X*Y/(2*(1-nu)))
    uy = amp*(-(1-2*nu)*math.log(r/field["log_reference_angstrom"])/(2*(1-nu))+Y*Y/(2*(1-nu)))
    return add(mul(ux,frame.m),mul(uy,frame.n))


@dataclass(frozen=True)
class Atom:
    atom_id: str
    shift: tuple
    reference: tuple
    position: tuple
    half_plane: bool
    observed_id: str = ""


def changes_internal_distances(atoms, tol):
    """Distances to an affine basis also reject a rigidly reoriented perfect window."""
    if len(atoms)<2:
        return False
    origin = atoms[0]
    far = max(atoms,key=lambda a: math.dist(a.reference,origin.reference))
    axis = sub(far.reference,origin.reference)
    side = max(atoms,key=lambda a: math.hypot(*cross(axis,sub(a.reference,origin.reference))))
    normal = cross(axis,sub(side.reference,origin.reference))
    fourth = max(atoms,key=lambda a: abs(dot(normal,sub(a.reference,origin.reference))))
    return any(abs(math.dist(a.position,b.position)-math.dist(a.reference,b.reference))>tol
               for b in (origin,far,side,fourth) for a in atoms)


def sample_atoms(p, frame):
    """Enumerate a fixed reference window. Glide changes displacement, never material identity."""
    d,host,window = p["model"],p["structure"],p["window"]
    half = window["half_lengths_angstrom"]
    centre = cartesian(window["center_fractional"],frame.rows)
    axes = (frame.m,frame.n,frame.t)
    corners = [fractional(tuple(centre[j]+sum(s*h*a[j] for s,h,a in zip(signs,half,axes)) for j in range(3)),frame.rows)
               for signs in itertools.product((-1,1),repeat=3)]
    low,high = [list(map(fn,zip(*corners))) for fn in (min,max)]
    if math.prod(math.ceil(b-a)+2 for a,b in zip(low,high))*len(host["atomic_sites"])>200000:
        raise ValueError("Observation window exceeds the local sampling budget")
    field = d["displacement_field"]
    mapping = {(e["atom_id"],tuple(e["image_shift"])):e["observed_id"] for e in field.get("mapping",())}
    observed = {s["atom_id"]:s for s in p.get("observed_structure",{}).get("atomic_sites",())}
    if len(mapping)!=len(field.get("mapping",())) or len(set(mapping.values()))!=len(mapping):
        raise ValueError("Atom/image mapping must be one-to-one")
    atoms = []
    tol = d["length_tolerance_angstrom"]
    for site in host["atomic_sites"]:
        base = site["fractional_coordinates"]
        bounds = [range(math.floor(a-u),math.ceil(b-u)+1) for a,b,u in zip(low,high,base)]
        for shift in itertools.product(*bounds):
            f = add(base,shift)
            ref = tuple(cartesian(f,frame.rows))
            if any(abs(dot(sub(ref,centre),axis))>h+tol for axis,h in zip(axes,half)):
                continue
            x,y,_ = frame.local(ref)
            actual = ref
            observed_id = ""
            if field["model"]=="isotropic_volterra":
                actual = add(ref,displacement(frame,field,d["dislocation_type"],x,y))
            elif field["model"]=="mapped_sites":
                observed_id = mapping.pop((site["atom_id"],shift),None)
                target = observed.get(observed_id)
                if target is None or [(a["element"],a["occupancy"]) for a in site["species"]]!=[(a["element"],a["occupancy"]) for a in target["species"]]:
                    raise ValueError("Missing mapped atom or changed species/occupancy")
                actual = tuple(target["cartesian_coordinates"])
            member = False
            if frame.extra_hkl:
                g = reciprocal(frame.extra_hkl,frame.rows)
                member = (abs(dot(g,sub(ref,frame.core)))<=tol*math.hypot(*g)
                          and dot(frame.burgers,frame.m)*y>0)
            atoms.append(Atom(site["atom_id"],shift,ref,actual,member,observed_id))
    if not atoms or mapping:
        raise ValueError("Empty lattice sample or mapped references outside the declared window")
    if frame.extra_hkl and not any(a.half_plane for a in atoms) and "motion" in d and 0<d["motion"]["progress"]<1:
        # Between registered planes, follow the closest occupied upper sheet. Ties use the lower phase.
        from dataclasses import replace
        g = reciprocal(frame.extra_hkl,frame.rows)
        eligible = [(dot(g,sub(a.reference,frame.core)),i) for i,a in enumerate(atoms)
                    if dot(frame.burgers,frame.m)*frame.local(a.reference)[1]>0]
        if eligible:
            phase = min(eligible,key=lambda item:(round(abs(item[0]),10),item[0]))[0]
            for value,i in eligible:
                if abs(value-phase)<=tol*math.hypot(*g):
                    atoms[i] = replace(atoms[i],half_plane=True)
    if frame.extra_hkl and not any(a.half_plane for a in atoms):
        raise ValueError("No occupied reference half-plane meets the specified core in this window")
    if field["model"]=="mapped_sites" and not changes_internal_distances(atoms,tol):
        raise ValueError("A rigidly mapped perfect reference does not supply a resolved defect")
    return atoms


def check_glide_panels(bundle, states):
    """Track progress through the actual expanded parent graph, including branch leaves."""
    panels = bundle["panels"]["panels"]
    parents = {panel["parent"] for panel in panels}
    for node in bundle["scene"]["objects"]:
        if node.get("geometry",{}).get("component")=="dislocation_glide" and not any(node["id"] in s for s in states.values()):
            raise ValueError("Declared glide is absent from every panel")
    for panel in panels:
        name, parent = panel["id"], panel["parent"]
        before = states[parent] if parent else {}
        after = states[name]
        for node_id in before.keys() | after.keys():
            old = before.get(node_id)
            new = after.get(node_id)
            if not any(n and n.get("geometry",{}).get("component")=="dislocation_glide" for n in (old,new)):
                continue
            if new is None:
                raise ValueError(f"{name}.{node_id}: glide identity removed")
            if new.get("geometry",{}).get("component")!="dislocation_glide" or (old and old.get("geometry",{}).get("component")!="dislocation_glide"):
                raise ValueError(f"{name}.{node_id}: glide component identity changed")
            params = new["geometry"]["parameters"]
            model = params["model"]
            progress = model["motion"]["progress"]
            if old is None and progress!=0 or name not in parents and progress!=1:
                raise ValueError(f"{name}.{node_id}: glide needs initial and final states")
            if old is None or old is new:
                continue
            if any(old[k]!=new[k] for k in ("scientific_ids","transform","anchors")):
                raise ValueError("Glide changed its scene binding or local reference frame")
            previous = old["geometry"]["parameters"]
            old_model = previous["model"]
            immutable = set(params) | set(previous)
            if any(params.get(k)!=previous.get(k) for k in immutable-{"model","observed_structure"}):
                raise ValueError("Glide changed its reference lattice, sampling window or camera")
            for key in model.keys() | old_model.keys():
                if key in ("core_position","motion"):
                    continue
                if key=="source" and model["model_type"]=="structure_backed":
                    continue  # Each independently characterized frame carries its own file hash.
                if model.get(key)!=old_model.get(key):
                    raise ValueError(f"Glide changed its scientific identity or definition: {key}")
            a,b = old_model["motion"],model["motion"]
            if any(a[k]!=b[k] for k in a if k!="progress") or progress<a["progress"]:
                raise ValueError("Glide reversed or changed the declared trajectory")
            if progress>a["progress"] and model["displacement_field"]["model"]=="mapped_sites":
                ids = {pair["observed_id"] for pair in model["displacement_field"]["mapping"]}
                def positions(record):
                    return {s["atom_id"]:s["cartesian_coordinates"] for s in record["observed_structure"]["atomic_sites"]
                            if s["atom_id"] in ids}
                if positions(params)==positions(previous):
                    raise ValueError("Glide changed no mapped atom positions")
