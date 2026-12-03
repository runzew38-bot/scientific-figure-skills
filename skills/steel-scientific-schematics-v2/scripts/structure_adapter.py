"""Read one explicitly selected input with an installed materials interpreter. No installation or downloads."""
import argparse
from contextlib import redirect_stdout
import hashlib
from importlib.metadata import version
from io import BytesIO, StringIO
import json
import math
from pathlib import Path
import re
import sys
import warnings

from crystal_structure import ELEMENTS, UNKNOWN, fractional, record
from crystal_symmetry import CIF_FIELDS, CRYSTAL_SYSTEMS, MISSING


def cif_declarations(data, backend):
    if backend=="ase":
        from ase.io.cif import parse_cif
        blocks = list(parse_cif(BytesIO(data)))
    else:
        from pymatgen.io.cif import CifFile
        blocks = [{k.lower(): v for k, v in block.data.items()}
                  for block in CifFile.from_str(data.decode("utf-8-sig")).data.values()]
    blocks = [b for b in blocks if "_atom_site_fract_x" in b or "_atom_site_cartn_x" in b]
    if len(blocks)!=1:
        raise ValueError("Use one explicit crystal structure per CIF")
    tags, = blocks
    for key in ("length_a","length_b","length_c","angle_alpha","angle_beta","angle_gamma"):
        if str(tags.get("_cell_"+key,"?")).strip() in ("?",".",""):
            raise ValueError("Missing CIF cell parameter: "+key)
    entries = []
    values = {}
    for tag in tags:
        key = tag.replace(".", "_")
        if key not in CIF_FIELDS:
            continue
        value = tags[tag]
        if isinstance(value, (list, tuple)):
            if len(value) != 1:
                raise ValueError(f"Ambiguous CIF declaration {tag}: {value!r}")
            value = value[0]
        entries.append({"tag": tag, "value": str(value)})
        if str(value).strip().lower() not in MISSING:
            values[key] = str(value)
    group = next((values[k] for k in CIF_FIELDS if k in values and CIF_FIELDS[k] != "system"), UNKNOWN)
    system = next((values[k].strip().lower() for k in CIF_FIELDS if k in values and CIF_FIELDS[k] == "system"), UNKNOWN)
    if system not in CRYSTAL_SYSTEMS:
        system = UNKNOWN  # Keep unrecognised source text in entries for review.
    if group==UNKNOWN and not any(k in tags for k in ("_space_group_symop_operation_xyz","_symmetry_equiv_pos_as_xyz")):
        raise ValueError("Missing explicit CIF symmetry; cannot assume P1")
    raw = tags.get("_atom_site_occupancy", [])
    if any(str(x) in (".","?") for x in raw):
        raise ValueError("Unknown CIF occupancy")
    return group, system, entries, tags


def verify_fractional_occupancies(tags, sites):
    """Account for each asymmetric-unit occupancy before accepting the parser's sites."""
    def cif_number(raw):
        return float(re.sub(r"\(\d+\)$", "", str(raw)))

    occupancies = tags.get("_atom_site_occupancy", [])
    if not len(occupancies):
        return  # The CIF dictionary default for an omitted occupancy column is one.
    coords = [tags.get("_atom_site_fract_"+axis) for axis in "xyz"]
    symbols = tags.get("_atom_site_type_symbol")
    if any(col is None for col in coords) or symbols is None:
        if any(cif_number(x)!=1 for x in occupancies):
            raise ValueError("Partial CIF sites need element symbols and fractional coordinates for verification")
        return
    labels = tags.get("_atom_site_label", [""]*len(occupancies))
    expected = {}
    for label,symbol,occ,x,y,z in zip(labels,symbols,occupancies,*coords,strict=True):
        frac = [cif_number(t) for t in (x,y,z)]
        element = re.fullmatch(r"([A-Z][a-z]?)(?:[\d.+-]+)?", str(symbol))
        if element is None:
            raise ValueError("Unsupported CIF species label: "+str(symbol))
        matching = [idx for idx,site in enumerate(sites) if all(
            abs(math.remainder(u-v,1))<1e-6 for u,v in zip(frac,site["fractional_coordinates"]))]
        if len(matching)!=1:
            raise ValueError(f"CIF site {label!r} could not be traced uniquely through the adapter")
        idx, = matching
        entry = {"label":str(label),"element":element[1],"occupancy":cif_number(occ)}
        if not 0<entry["occupancy"]<=1:
            raise ValueError("Unsupported or invalid CIF occupancy")
        sites[idx].setdefault("source_rows",[]).append(entry)
        totals = expected.setdefault(idx,{})
        totals[element[1]] = totals.get(element[1],0) + entry["occupancy"]
    for idx,totals in expected.items():
        site = sites[idx]
        actual = {}
        for species in site["species"]:
            key = species["element"]
            actual[key] = actual.get(key,0) + species["occupancy"]
        if actual.keys()!=totals.keys() or any(abs(actual[k]-v)>1e-8 for k,v in totals.items()):
            raise ValueError("CIF site occupancy changed during import")
        if site["source_rows"][0]["label"]:
            site["source_id"] = site["source_rows"][0]["label"]


def ase_input(data, fmt):
    import ase.io
    stream = BytesIO(data) if fmt=="cif" else StringIO(data.decode("utf-8-sig"))
    options = dict(store_tags=True, fractional_occupancies=True) if fmt=="cif" else {}
    frames = ase.io.read(stream, index=":", format={"poscar":"vasp"}.get(fmt,fmt), **options)
    if len(frames)!=1:
        raise ValueError("Select a single structure/frame before importing")
    atoms, = frames
    rows = atoms.cell.array.tolist()
    if atoms.cell.rank not in (0,3):
        raise ValueError("Incomplete cell: no third vector will be inferred")
    if not atoms.cell.rank:
        rows = UNKNOWN
    occ_map = atoms.info.get("occupancy", {})
    kinds = atoms.arrays.get("spacegroup_kinds",range(len(atoms)))
    labels = atoms.info.get("_atom_site_label", [])
    identifiers = atoms.arrays.get("atom_id",atoms.arrays.get("id"))
    occ_fields = [key for key in atoms.arrays if "occup" in key.lower()]
    if len(occ_fields)>1 or any(k not in ("occupancy","occupancies") for k in occ_fields):
        raise ValueError("Ambiguous site occupancies")
    sites = []
    for i,(atom,kind) in enumerate(zip(atoms,kinds,strict=True)):
        key = str(kind)
        if occ_map:
            mixture = occ_map[key]
        else:
            mixture = {atom.symbol: float(atoms.arrays[occ_fields[0]][i]) if occ_fields else 1}
        label = str(identifiers[i]) if identifiers is not None else str(labels[kind]) if labels else "site"+str(i+1)
        sites.append(site(i,label,atom.position.tolist(),rows,
                          [dict(element=e,occupancy=float(o)) for e,o in mixture.items()]))
    meta = {}
    if labels:
        meta["asymmetric_unit_labels"]=list(labels)
    return rows,atoms.pbc.tolist(),sites,meta


def site(index,label,xyz,rows,species):
    return dict(atom_id="site"+str(index+1),source_id=label,cartesian_coordinates=xyz,
                fractional_coordinates=fractional(xyz,rows) if rows!=UNKNOWN else UNKNOWN,
                species=species,atomic_radius=UNKNOWN)


def pymatgen_input(data,fmt,symprec,angle_tolerance):
    from pymatgen.io.cif import CifParser
    from pymatgen.io.vasp import Poscar
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    text = data.decode("utf-8-sig")
    meta = {}
    if fmt=="poscar":
        structure = Poscar.from_str(text).structure
    elif fmt=="cif":
        parser = CifParser.from_str(text,frac_tolerance=0,occupancy_tolerance=1)
        structures = parser.parse_structures(primitive=False,on_error="raise")
        if len(structures)!=1:
            raise ValueError("Expected one CIF structure")
        structure, = structures
        blocks = list(parser.as_dict().values())
        if len(blocks)==1 and "_atom_site_label" in blocks[0]:
            meta["asymmetric_unit_labels"]=blocks[0]["_atom_site_label"]
        if parser.warnings:
            meta["parser_messages"]=list(parser.warnings)
    else:
        raise ValueError("pymatgen adapter accepts CIF or POSCAR")
    rows = structure.lattice.matrix.tolist()
    sites = []
    for i,s in enumerate(structure):
        species = [dict(element=e.symbol,occupancy=float(o),species_label=str(e)) for e,o in s.species.items()]
        sites.append(site(i,s.label,s.coords.tolist(),rows,species))
    if symprec is not None:
        if (not math.isfinite(symprec) or not symprec>0 or angle_tolerance is None
                or not 0<angle_tolerance<=180):
            raise ValueError("Provide positive symmetry tolerances in angstrom and degrees")
        analyzer = SpacegroupAnalyzer(structure,symprec=symprec,angle_tolerance=angle_tolerance)
        meta["symmetry_candidate"]=dict(crystal_system=analyzer.get_crystal_system(),
            space_group=analyzer.get_space_group_symbol(),number=analyzer.get_space_group_number(),
            symprec_angstrom=symprec, angle_tolerance_deg=angle_tolerance,
            pymatgen_version=version("pymatgen"), spglib_version=version("spglib"))
    return rows,list(structure.lattice.pbc),sites,meta


def read_structure(path, *, backend, fmt, crystal_id, revision, origin, symprec=None, angle_tolerance=None):
    if origin not in ("experimental_reported","computed","synthetic_fixture","unverified"):
        raise ValueError("Specify the provenance of the supplied file")
    if fmt not in ("cif","poscar","xyz","extxyz"):
        raise ValueError("Unknown input format")
    if (symprec is None)!=(angle_tolerance is None) or (backend!="pymatgen" and symprec is not None):
        raise ValueError("Symmetry analysis needs pymatgen and explicit tolerances")
    path = Path(path)
    data = path.read_bytes()
    input_details = {}
    declared, system = UNKNOWN, UNKNOWN
    if fmt=="poscar":
        lines = data.decode("utf-8-sig").splitlines()
        if len(lines)<8 or not lines[5].split() or not all(e in ELEMENTS for e in lines[5].split()):
            raise ValueError("POSCAR must explicitly name the elements")
        mode = lines[8 if lines[7].lower().lstrip().startswith("s") else 7].strip().lower()
        if not mode.startswith(("d","c","k")):
            raise ValueError("POSCAR must declare Direct or Cartesian coordinates")
        input_details.update(input_scale=[float(x) for x in lines[1].split()],
                             input_coordinates="fractional" if mode.startswith("d") else "scaled_cartesian",
                             input_units="POSCAR scale applied by parser; resulting coordinates in angstrom")
        if lines[0]:
            input_details["poscar_comment"] = lines[0]
    elif fmt in ("xyz","extxyz"):
        input_details.update(input_coordinates="cartesian",input_units="angstrom (XYZ format convention)")
    if fmt=="xyz" and "Properties=" in data.splitlines()[1].decode():
        raise ValueError("Select EXTXYZ to preserve extended properties")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        if backend not in ("ase","pymatgen"):
            raise ValueError("Select ase or pymatgen explicitly")
        tags = None
        if fmt == "cif":
            declared, system, entries, tags = cif_declarations(data, backend)
            if entries:
                input_details["declared_symmetry"] = entries
        if backend=="ase":
            rows,pbc,sites,meta = ase_input(data,fmt)
        else:
            rows,pbc,sites,meta = pymatgen_input(data,fmt,symprec,angle_tolerance)
        if tags is not None:
            verify_fractional_occupancies(tags, sites)
            input_details.update(input_coordinates="fractional" if "_atom_site_fract_x" in tags else "cartesian",
                                 input_units="CIF cell lengths in angstrom, cell angles in degrees",
                                 symmetry_handling="Expand declared CIF symmetry in input cell")
    labels = [s["source_id"] for s in sites]
    if len(set(labels))==len(labels) and all(re.fullmatch("[A-Za-z][A-Za-z0-9_-]*",l) for l in labels):
        for s in sites:
            s["atom_id"]=s["source_id"]
    if caught:
        meta["warnings"] = list(dict.fromkeys(str(w.message) for w in caught))
    source = dict(locator=path.name,sha256=hashlib.sha256(data).hexdigest(),origin=origin,format=fmt,
                  adapter=backend,adapter_version=version(backend),
                  conversion="Parser Cartesian in angstrom; fractional = Cartesian @ inverse(row basis); no wrapping or refinement",
                  **input_details, **meta)
    if backend=="pymatgen":
        from importlib.metadata import PackageNotFoundError
        try:
            source["core_version"] = version("pymatgen-core")
        except PackageNotFoundError:
            pass  # Earlier monolithic distributions report only the pymatgen version.
    return record(crystal_id,revision,"file_backed",source,rows,pbc,sites,system=system,group=declared)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("path",type=Path)
    p.add_argument("--backend",required=True,choices=["ase","pymatgen"])
    p.add_argument("--fmt",required=True,choices=["cif","poscar","xyz","extxyz"])
    for key in ("crystal-id","revision","origin"):
        p.add_argument("--"+key,required=True)
    p.add_argument("--symprec",type=float)
    p.add_argument("--angle-tolerance",type=float)
    with redirect_stdout(sys.stderr):
        result=read_structure(**vars(p.parse_args()))
    print(json.dumps(result,allow_nan=False))
