"""M3.3.1 candidate adapter. Use the selected materials Python for generation.

Cartesian lengths are in angstrom. A parent cell stores a,b,c as rows. A side
transform acts on a Cartesian column; its translation is in output coordinates.
Scientific review is an independent human decision.
"""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
import math
from pathlib import Path

from crystal_structure import cartesian, validate_structure
from structure_adapter import read_structure
from interface_candidate_qa import validate_interface_candidate


def digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()


def identifier(prefix, *parts):
    return prefix + "-" + digest(parts)[:24]


def composition(species):
    """Keep element/site occupancy together (including partial occupancies)."""
    return sorted((dict(element=s["element"], occupancy=float(s["occupancy"]))
                   for s in species), key=lambda s: s["element"])


def versions():
    return {name: version(name) for name in ("ase", "pymatgen", "pymatgen-core", "spglib")}


def read_parent(path, crystal_id, revision, *, fmt="poscar", origin="unverified",
                symprec=1e-5, angle_tolerance=.01):
    """Read an immutable file through both adapters, compare sites in the input cell.

    POSCAR lacks site identifiers. For that format the source identity is the
    species/fractional-site fingerprint *within the specified crystal revision*.
    No sort position or generated array index becomes a permanent atom ID.
    """
    import numpy as np
    import spglib
    from pymatgen.core import Lattice, Structure
    from pymatgen.util.coord import pbc_diff

    path = Path(path)
    if not math.isfinite(symprec) or not symprec > 0 or not 0 < angle_tolerance <= 180:
        raise ValueError("Explicit finite symmetry tolerances are required")
    args = dict(fmt=fmt, crystal_id=crystal_id, revision=revision, origin=origin)
    primary = read_structure(path, backend="pymatgen", **args)
    independent = read_structure(path, backend="ase", **args)
    rows = primary["lattice_vectors"]
    if (not all(primary["pbc"]) or not all(independent["pbc"])
            or not np.allclose(rows, independent["lattice_vectors"], rtol=0, atol=1e-7)):
        raise ValueError("Periodic parent bases from ASE and pymatgen differ; reconcile explicitly")
    source_sites = primary["atomic_sites"]
    ase_sites = independent["atomic_sites"]
    if len(source_sites) != len(ase_sites):
        raise ValueError("ASE/pymatgen disagree on source site count")
    claimed = set()
    for site in source_sites:
        species = composition(site["species"])
        f = site["fractional_coordinates"]
        matches = [i for i, other in enumerate(ase_sites)
                   if composition(other["species"]) == species
                   and np.linalg.norm(pbc_diff(f, other["fractional_coordinates"]) @ rows) < 1e-7]
        if len(matches) != 1 or matches[0] in claimed:
            raise ValueError("Ambiguous ASE/pymatgen correspondence; explicit site identities required")
        claimed.add(matches[0])
        # Canonicalize -0 and periodic representatives for a stable input-site key.
        canonical = [float(v) % 1 or 0.0 for v in f]
        site["atom_id"] = identifier("parent", crystal_id, revision, canonical, species)
    validate_structure(primary)
    species = [{s.get("species_label", s["element"]):s["occupancy"] for s in atom["species"]}
               for atom in source_sites]
    fractions = [s["fractional_coordinates"] for s in source_sites]
    structure = Structure(Lattice(rows), species, fractions, site_properties={
        "parent_atom": [s["atom_id"] for s in source_sites]})
    # spglib types encode whole site compositions; no majority-element substitution.
    signatures = [digest(composition(site["species"])) for site in source_sites]
    type_numbers = {s:i + 1 for i, s in enumerate(sorted(set(signatures)))}
    dataset = spglib.get_symmetry_dataset(
        (rows, fractions, [type_numbers[s] for s in signatures]),
        symprec=symprec, angle_tolerance=angle_tolerance)
    primary["source"]["interface_symmetry_candidate"] = dict(
        number=None if dataset is None else int(dataset.number), symprec_angstrom=symprec,
        angle_tolerance_deg=angle_tolerance, version=version("spglib"),
        type_convention="distinct elemental occupancy signatures", applied_to_coordinates=False)
    file_hash = sha256(path.read_bytes()).hexdigest()
    if not file_hash == primary["source"]["sha256"] == independent["source"]["sha256"]:
        raise ValueError("Input changed during independent reads")
    return dict(record=primary, structure=structure, sha256=file_hash, path=path,
                ase_validation="bijective species, occupancy and periodic site comparison")


def _source_options(side, row, parents):
    options = {}
    for option in row["candidates"]:
        pid, shift = option["parent_atom_id"], option["image_shift"]
        if (pid not in parents[side] or len(shift) != 3 or
                any(type(x) is not int for x in shift)):
            raise ValueError("Invalid parent atom or noninteger parent-cell image")
        options[(pid, tuple(shift))] = deepcopy(option)
    return [options[k] for k in sorted(options)]


def build_atom_lineage(raw, crystal_a, crystal_b, *, candidate_id):
    """Resolve only one-to-one provider witnesses, quarantine collisions on both ends."""
    parents = {side:{s["atom_id"]: s for s in c["atomic_sites"]}
               for side,c in (("A",crystal_a),("B",crystal_b))}
    crystals = {"A": crystal_a, "B": crystal_b}
    rows = raw["sites"]
    options = [_source_options(row["side"], row, parents) for row in rows]
    # A competing ambiguous witness also prevents an otherwise singleton inheritance.
    owners = Counter((row["side"], o["parent_atom_id"], tuple(o["image_shift"]))
                     for row,opts in zip(rows,options,strict=True) for o in opts)
    lineages, sites, movements = [], [], []
    for row,opts,atom in zip(rows,options,raw["structure"],strict=True):
        side = row["side"]
        crystal, transform = crystals[side], raw["transforms"][side]
        fs = composition([dict(element=e.symbol,occupancy=v) for e,v in atom.species.items()])
        final = dict(fractional=atom.frac_coords.tolist(),cartesian=atom.coords.tolist())
        unique = (len(opts)==1 and owners[side,opts[0]["parent_atom_id"],tuple(opts[0]["image_shift"])]==1)
        parent_id = image = original = ospecies = lineage_id = None
        if unique:
            parent_id, image = opts[0]["parent_atom_id"], opts[0]["image_shift"]
            original_site = parents[side][parent_id]
            ospecies = composition(original_site["species"])
            f = [x+y for x,y in zip(original_site["fractional_coordinates"],image,strict=True)]
            original = dict(fractional=f, cartesian=cartesian(f,crystal["lattice_vectors"]))
            lineage_id = identifier("lineage",side,crystal["crystal_id"],crystal["revision"],parent_id,image)
            did = identifier("atom",candidate_id,lineage_id)
            status = "resolved"
        else:
            status = "ambiguous" if opts else "unresolved"
            did = identifier("observation",candidate_id,side,final,fs)
        tid = transform["transformation_id"]
        operation = "unresolved"
        effects = []
        if unique:
            if any(image): effects.append("duplicated_by_periodicity")
            delta = [v-u for u,v in zip(original["cartesian"],final["cartesian"],strict=True)]
            if math.hypot(*delta)>1e-8:
                matrix=transform["matrix"]
                metric=[[sum(matrix[k][i]*matrix[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
                if any(abs(metric[i][j]-(i==j))>1e-8 for i in range(3) for j in range(3)):
                    effects.append("strained")
                if any(abs(matrix[i][j]-(i==j))>1e-8 for i in range(3) for j in range(3)):
                    effects.append("transformed")
                if math.hypot(*transform["translation_angstrom"])>1e-8:
                    effects.append("translated")
                if not effects or effects==["duplicated_by_periodicity"]: effects.append("transformed")
                movements.append(dict(derived_atom_id=did,transformation_id=tid,from_coordinates=original,
                                      to_coordinates=final,delta_cartesian_angstrom=delta))
            operation=effects[0] if effects else "unchanged"
        lineages.append(dict(derived_atom_id=did,atom_lineage_id=lineage_id,mapping_status=status,
            side=side,crystal_id=crystal["crystal_id"],crystal_revision=crystal["revision"],
            parent_atom_id=parent_id,image_shift=image,transformation_id=tid,operation=operation,
            operations=effects or [operation],original_species=ospecies,final_species=fs,
            original_occupancy=None if ospecies is None else [e["occupancy"] for e in ospecies],
            final_occupancy=[e["occupancy"] for e in fs],original_coordinates=original,final_coordinates=final,
            candidates=opts,provider_label=row.get("source_label")))
        sites.append(dict(derived_atom_id=did,side=side,species=fs,
                          fractional_coordinates=final["fractional"],cartesian_coordinates=final["cartesian"],
                          provider_properties=json.loads(json.dumps(getattr(atom,"properties",{}),
                              allow_nan=False,default=lambda value:value.tolist())),
                          provider_species={str(e):float(o) for e,o in atom.species.items()}))
    if len({s["derived_atom_id"] for s in sites})!=len(sites):
        raise AmbiguousObservations(lineages)
    for collection in (sites,lineages,movements):
        collection.sort(key=lambda item:item["derived_atom_id"])
    return lineages,sites,movements


class AmbiguousObservations(ValueError):
    """Coincident, chemically indistinguishable output cannot have persistent IDs."""
    def __init__(self, observations):
        super().__init__("ambiguous: indistinguishable observations; provide independent site evidence")
        self.mapping_status = "ambiguous"
        self.observations = observations


def removal_records(reported, parents, transforms):
    """Make tombstones only for named parent images that a provider reports removing."""
    removals = []
    for entry in reported:
        side, pid = entry["side"], entry["parent_atom_id"]
        crystal = parents[side]
        shift = entry["image_shift"]
        if not entry.get("reason") or len(shift)!=3 or any(type(i) is not int for i in shift):
            raise ValueError("A removal needs a reason and integer periodic image")
        source = next((s for s in crystal["atomic_sites"] if s["atom_id"]==pid),None)
        if source is None:
            raise ValueError("Removed parent ID has no input evidence")
        f = [s+i for s,i in zip(source["fractional_coordinates"],shift,strict=True)]
        original = composition(source["species"])
        removals.append(dict(entry,operation="removed",transformation_id=transforms[side]["transformation_id"],
            crystal_id=crystal["crystal_id"],crystal_revision=crystal["revision"],
            atom_lineage_id=identifier("lineage",side,crystal["crystal_id"],crystal["revision"],pid,shift),
            original_coordinates=dict(fractional=f,cartesian=cartesian(f,crystal["lattice_vectors"])),
            original_species=original,original_occupancy=[s["occupancy"] for s in original],
            final_coordinates=None,final_species=None,final_occupancy=None))
    return sorted(removals,key=lambda r:r["atom_lineage_id"])


def normalize_interface_output(raw, parent_a, parent_b, *, qa_options=None):
    a,b = parent_a["record"],parent_b["record"]
    transforms = deepcopy(raw["transforms"])
    key = identifier("candidate",raw["interface_id"],raw["interface_revision"],
                     [(p["record"]["crystal_id"],p["record"]["revision"],p["sha256"]) for p in (parent_a,parent_b)],
                     raw["parameters"],raw["termination"],raw["translation"],transforms)
    for side, transform in transforms.items():
        transform["transformation_id"]=identifier("transform",key,side)
    lineages,sites,moves = build_atom_lineage(dict(raw, transforms=transforms),a,b,candidate_id=key)
    struct = raw["structure"]
    structure=dict(lattice_vectors=struct.lattice.matrix.tolist(),pbc=list(struct.lattice.pbc),sites=sites)
    inputs={side:dict(sha256=p["sha256"],locator=p["record"]["source"]["locator"],
                      ase_validation=p["ase_validation"]) for side,p in (("A",parent_a),("B",parent_b))}
    mapped={r["mapping_status"] for r in lineages}
    candidate=dict(contract_version="1.0",interface_id=raw["interface_id"],interface_revision=raw["interface_revision"],
        candidate_id=key,crystal_a=deepcopy(a),crystal_b=deepcopy(b),structure=structure,
        output_sha256=digest(structure),atom_lineage=lineages,interface_normal=raw["normal"],
        interface_plane_a=raw["plane_a"],interface_plane_b=raw["plane_b"],
        orientation_a=transforms["A"]["orientation"],orientation_b=transforms["B"]["orientation"],
        transformation_a=transforms["A"],transformation_b=transforms["B"],termination=raw["termination"],
        interface_translation=raw["translation"],deletion_log=removal_records(raw["deletion_log"],{"A":a,"B":b},transforms),displacement_log=moves,
        source=dict(inputs=inputs,versions=versions(),parameters=deepcopy(raw["parameters"]),
            model_type="synthetic" if any(p["record"]["source"]["origin"]=="synthetic_fixture" for p in (parent_a,parent_b))
                       else "ideal_interface_candidate"),
        evidence_status="generated_candidate",generation_status="generated",
        mapping_status="ambiguous" if "ambiguous" in mapped else "unresolved" if "unresolved" in mapped else "resolved",
        scientific_review="pending")
    # Optional provider receipts are part of the record, not implicit reconstruction defaults.
    consumed={"interface_id","interface_revision","structure","sites","transforms","normal","plane_a","plane_b",
              "translation","termination","parameters","deletion_log"}
    candidate["provider_evidence"]={k:deepcopy(v) for k,v in raw.items() if k not in consumed}
    if "pre_deletion_inventory" in raw:
        candidate["pre_deletion_inventory"]=deepcopy(raw["pre_deletion_inventory"])
    candidate["qa"] = validate_interface_candidate(candidate,source_paths={"A":parent_a["path"],"B":parent_b["path"]},
                                                 **(qa_options or {}))
    candidate["qa_status"] = candidate["qa"]["status"]
    return candidate


def generate_grain_boundary_candidate(parent, **parameters):
    from gb_candidate import generate_grain_boundary_candidate as generate
    return normalize_interface_output(generate(parent,**parameters),parent,parent)


def generate_coherent_interface_candidates(substrate,film,**parameters):
    from coherent_candidate import generate_coherent_interface_candidates as generate
    return [normalize_interface_output(raw,substrate,film) for raw in generate(substrate,film,**parameters)]


def generate_zsl_matches(film_vectors,substrate_vectors,**parameters):
    from coherent_candidate import generate_zsl_matches as generate
    return generate(film_vectors,substrate_vectors,**parameters)
