"""CrystalStructure v1. Row vectors in angstrom, Cartesian = fractional @ lattice_vectors."""
import math
import re

from crystal_symmetry import CRYSTAL_SYSTEMS, GROUPS, compare_metadata

UNKNOWN = "unknown"
COORDINATES = {"length_unit": "angstrom", "angle_unit": "degree", "fractional_unit": "dimensionless",
               "basis": "rows a,b,c in right-handed Cartesian xyz"}
PROTOTYPES = {
    "bcc": (GROUPS["bcc"].system, GROUPS["bcc"].label, "A_cI2_229_a-001", [(0,0,0), (.5,.5,.5)]),
    "fcc": (GROUPS["fcc"].system, GROUPS["fcc"].label, "A_cF4_225_a-001", [(0,0,0), (0,.5,.5), (.5,0,.5), (.5,.5,0)]),
    "hcp": (GROUPS["hcp"].system, GROUPS["hcp"].label, "A_hP2_194_c-001", [(0,0,0), (2/3,1/3,.5)]),
}
ELEMENTS = set(("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr "
                "Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm "
                "Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr "
                "Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og").split())


def scalar(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("Expected a finite number")
    return x


def vector(x):
    if not isinstance(x, (tuple,list)) or len(x) != 3:
        raise ValueError("Expected three Cartesian or fractional components")
    return tuple(scalar(v) for v in x)


def dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def unit(v):
    v = vector(v)
    length = math.hypot(*v)
    if not length:
        raise ValueError("Zero direction")
    return tuple(x/length for x in v)


def cartesian(f, rows):
    return [dot(vector(f), column) for column in zip(*rows,strict=True)]


def fractional(cart, rows):
    a,b,c = rows
    det = dot(a,cross(b,c))
    if det <= 0:
        raise ValueError("Expected a nonsingular right-handed cell")
    return [dot(vector(cart),dual)/det for dual in (cross(b,c),cross(c,a),cross(a,b))]


def cell_parameters(rows):
    a,b,c = map(vector,rows)
    fractional((0,0,0),rows)
    def angle(x,y):
        return math.degrees(math.acos(max(-1,min(1,dot(unit(x),unit(y))))))
    return dict(a=math.hypot(*a), b=math.hypot(*b), c=math.hypot(*c),
                alpha=angle(b,c), beta=angle(a,c), gamma=angle(a,b))


def record(crystal_id, revision, kind, source, rows, pbc, sites, *, system=UNKNOWN, group=UNKNOWN):
    result = dict(crystal_id=crystal_id, revision=revision, structure_type=kind, source=source,
                  evidence_status={"file_backed":"parsed_input","ideal":"defined_model","conceptual":"schematic"}[kind],
                  crystal_system=system, space_group=group, lattice_vectors=rows,
                  lattice_parameters=cell_parameters(rows) if rows != UNKNOWN else UNKNOWN,
                  pbc=pbc, coordinate_system=COORDINATES.copy(), atomic_sites=sites)
    validate_structure(result)
    return result


def validate_structure(s):
    kind, source = s["structure_type"], s["source"]
    evidence = {"file_backed":"parsed_input","ideal":"defined_model","conceptual":"schematic"}
    identifiers = (s["crystal_id"], s["revision"], source["locator"], s["space_group"])
    if (kind not in evidence or evidence[kind]!=s["evidence_status"]
            or any(not isinstance(v,str) or not v.strip() for v in identifiers)
            or s["coordinate_system"] != COORDINATES or s["crystal_system"] not in CRYSTAL_SYSTEMS | {UNKNOWN}):
        raise ValueError("Invalid provenance, coordinate system or evidence state")
    if kind=="ideal" and source["origin"]!="ideal_definition":
        raise ValueError("Ideal models need an explicit definition")
    if kind=="conceptual" and source["origin"]!="conceptual_design":
        raise ValueError("Conceptual models need a design source")
    if kind=="file_backed" and (source["origin"] not in ("experimental_reported","computed","synthetic_fixture","unverified")
                                or not re.fullmatch("[0-9a-f]{64}",source.get("sha256",""))
                                or not all(source.get(k) for k in ("adapter","adapter_version","format"))):
        raise ValueError("File-backed model needs a file digest and parser version")
    rows = s["lattice_vectors"]
    if len(s["pbc"])!=3 or any(type(t)!=bool for t in s["pbc"]):
        raise ValueError("Invalid periodicity")
    if rows == UNKNOWN:
        if any(s["pbc"]) or s["lattice_parameters"]!=UNKNOWN:
            raise ValueError("Missing periodic cell")
    else:
        for key,value in cell_parameters(rows).items():
            if not math.isclose(value,scalar(s["lattice_parameters"][key]),abs_tol=1e-8,rel_tol=1e-9):
                raise ValueError("Cell parameters disagree with basis")
    ids = set()
    if not s["atomic_sites"]:
        raise ValueError("No atomic sites")
    for site in s["atomic_sites"]:
        name = site["atom_id"]
        if not re.fullmatch("[A-Za-z][A-Za-z0-9_-]*", name) or name in ids:
            raise ValueError("Invalid or duplicate atom_id")
        ids.add(name)
        position = vector(site["cartesian_coordinates"])
        f = site["fractional_coordinates"]
        if rows==UNKNOWN and f!=UNKNOWN or rows!=UNKNOWN and math.dist(position,cartesian(f,rows))>1e-7:
            raise ValueError("Inconsistent site coordinates")
        radius = site["atomic_radius"]
        if radius!=UNKNOWN and scalar(radius)<=0:
            raise ValueError("Invalid atomic radius")
        species = site["species"]
        if (not species or any(t["element"] not in ELEMENTS or not 0<scalar(t["occupancy"])<=1 for t in species)
                or sum(t["occupancy"] for t in species)>1+1e-9):
            raise ValueError("Invalid site species or occupancy")
    return s


def resolve_atom(structure, *, crystal_id, revision, atom_id, image_shift=(0,0,0)):
    """Resolve a stable atom/image reference to source identity and coordinates in angstrom."""
    validate_structure(structure)
    if (crystal_id,revision)!=(structure["crystal_id"],structure["revision"]):
        raise ValueError("Crystal reference identifies another structure or revision")
    if len(image_shift)!=3 or any(type(delta)!=int or (delta and not periodic)
                                  for delta,periodic in zip(image_shift,structure["pbc"])):
        raise ValueError("Invalid image offset for the specified periodicity")
    site = next((s for s in structure["atomic_sites"] if s["atom_id"]==atom_id), None)
    if site is None:
        raise ValueError(f"Unknown atom_id {atom_id!r}")
    f = site["fractional_coordinates"]
    if f == UNKNOWN:
        return {"atom_id":atom_id, "fractional_coordinates":UNKNOWN,
                "cartesian_coordinates":list(site["cartesian_coordinates"])}
    translated = [x+t for x,t in zip(f,image_shift)]
    return {"atom_id":atom_id, "fractional_coordinates":translated,
            "cartesian_coordinates":cartesian(translated,structure["lattice_vectors"])}


def ideal_lattice(name, *, crystal_id, revision, element, a, source, c=None):
    if source.get("origin","ideal_definition")!="ideal_definition":
        raise ValueError("An ideal definition cannot claim experimental origin")
    system, group, prototype, basis = PROTOTYPES[name]
    if scalar(a)<=0 or (name=="hcp" and scalar(c)<=0) or (name!="hcp" and c is not None):
        raise ValueError("Cubic cells require a; HCP requires explicit positive a and c")
    rows = [[a,0,0],[0,a,0],[0,0,a]]
    if name=="hcp":
        rows = [[a,0,0],[-a/2,math.sqrt(3)*a/2,0],[0,0,c]]
    source = dict(source, prototype="https://aflow.org/p/"+prototype+"/", origin="ideal_definition")
    sites = [dict(atom_id="site"+str(i+1), species=[dict(element=element,occupancy=1)],
                  atomic_radius=UNKNOWN, fractional_coordinates=list(f), cartesian_coordinates=cartesian(f,rows))
             for i,f in enumerate(basis)]
    return record(crystal_id,revision,"ideal",source,rows,[True]*3,sites,system=system,group=group)


def check_prototype(name, s, *, require_confirmed=False):
    """Check declarations and periodic motif; return the symmetry evidence status."""
    validate_structure(s)
    if s["structure_type"]=="conceptual" or not all(s["pbc"]):
        raise ValueError("A periodic structural model is required")
    symmetry_status = compare_metadata(name, s, require_confirmed=require_confirmed)
    p = s["lattice_parameters"]
    targets = dict(b=p["a"], alpha=90, beta=90, gamma=120 if name=="hcp" else 90)
    if name!="hcp":
        targets["c"]=p["a"]
    if any(not math.isclose(p[k],v,abs_tol=1e-7,rel_tol=1e-8) for k,v in targets.items()):
        raise ValueError("Wrong lattice metric for "+name)
    basis = PROTOTYPES[name][3]
    positions = []
    element = None
    for site in s["atomic_sites"]:
        species = site["species"]
        if len(species)!=1 or species[0]["occupancy"]!=1 or element not in (None,species[0]["element"]):
            raise ValueError("Prototype requires one fully occupied element")
        element = species[0]["element"]
        positions.append(site["fractional_coordinates"])
    if len(positions) != len(basis):
        raise ValueError("Wrong site count for the prototype basis")
    for origin in positions:
        relative = [[x-y for x,y in zip(f,origin)] for f in positions]
        if all(any(all(abs(math.remainder(x-y,1))<1e-8 for x,y in zip(f,ref))
                   for f in relative) for ref in basis):
            return symmetry_status
    raise ValueError("Sites do not match the declared periodic motif")
