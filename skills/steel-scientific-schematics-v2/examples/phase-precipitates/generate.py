"""Rebuild six M3.3.4 diagnostics from the two immutable synthetic phase parents."""
import argparse
import base64
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from interface_adapter import digest

CASE_COMPONENTS = {
    "sphere": "precipitate", "plate": "precipitate_morphology",
    "coherent": "coherent_interface", "semicoherent": "semi_coherent_interface",
    "incoherent": "incoherent_interface", "misfit-overlay": "interface_misfit_overlay",
}
IDENTITY = [[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
                    + "\n", encoding="utf-8", newline="\n")


def known_resources():
    """Index exact, previously audited objects without copying or rewriting their bytes."""
    result = {}
    source = ROOT / "examples/interface-adapter/records"
    for path in sorted(source.glob("coherent-t*.json")):
        record = json.loads(path.read_bytes())
        relative = path.relative_to(ROOT).as_posix()
        for keys in ([], ["crystal_a"], ["crystal_b"], ["atom_lineage"], ["structure"]):
            child = record[keys[0]] if keys else record
            result.setdefault(digest(child), dict(base="skill", file=relative, keys=keys))
    path = ROOT / "examples/interface-validation/diagnostic.json"
    provider = json.loads(path.read_bytes())["provider"]
    for i, match in enumerate(provider["candidates"]):
        for keys in ([], ["natural_mismatch"], ["applied_strain"], ["residual_mismatch"], ["supercell"]):
            child = match[keys[0]] if keys else match
            result.setdefault(digest(child), dict(base="skill", file=path.relative_to(ROOT).as_posix(),
                                                   keys=["provider", "candidates", i, *keys]))
    return result


def archive_case(records, catalog, name, spec, resources, qa=None):
    """Keep each distinct resource body once. Keys/metadata belong to the referring case."""
    pointers = {}
    for key, entry in resources.items():
        body = entry["data"]
        checksum = digest(body)
        if checksum not in catalog:
            file = "resource-" + checksum + ".json"
            save(records / file, body)
            catalog[checksum] = dict(base="records", file=file, keys=[])
        pointers[key] = {**{k:v for k,v in entry.items() if k != "data"}, "resource_digest": checksum}
    document = dict(spec=spec, resources=pointers)
    if qa is not None and qa != spec.get("qa"):
        raise ValueError("Conflicting QA reports supplied for the same spec")
    save(records / (name + ".json"), document)


def read_case(output, name):
    records = output / "records"
    case = json.loads((records / (name + ".json")).read_bytes())
    catalog = json.loads((records / "catalog.json").read_bytes())
    files = {}
    resources = {}
    for key, pointer in case["resources"].items():
        checksum = pointer["resource_digest"]
        item = catalog[checksum]
        base = {"records": records, "skill": ROOT}[item["base"]]
        path = (base / item["file"]).resolve()
        if not path.is_relative_to(base.resolve()):
            raise ValueError("Resource file escaped its declared directory")
        if path not in files:
            files[path] = json.loads(path.read_bytes())
        body = files[path]
        for step in item["keys"]:
            body = body[step]
        if digest(body) != checksum:
            raise ValueError(f"Changed resource {key} in {name}")
        resources[key] = {**{k:v for k,v in pointer.items() if k != "resource_digest"}, "data":body}
    return case["spec"], resources


def record_controls(output):
    from phase_interface_adapter import build_phase_controls
    from precipitate_model import build_precipitate

    inputs = ROOT / "examples/interface-adapter/inputs"
    controls = build_phase_controls(inputs)
    records = output / "records"
    records.mkdir()
    catalog = known_resources()
    for name in ("coherent", "semicoherent", "incoherent"):
        value = controls[name]
        archive_case(records, catalog, name, value["spec"], value["resources"], value.get("qa"))

    phase, resources = controls["semicoherent"]["spec"], controls["semicoherent"]["resources"]
    parents = [resources[phase[k]["id"]]["data"] for k in ("matrix_crystal", "precipitate_crystal")]
    crystals = {p["crystal_id"]: dict(id=p["crystal_id"], revision=p["revision"], kind="crystal", data=p) for p in parents}
    source = dict(origin="synthetic_fixture", locator="examples/phase-precipitates/generate.py / prescribed envelope")
    relationship = dict(name="custom", variant_id="cube-on-cube", source="Synthetic cube-on-cube matrix/particle design",
                         matrix=dict(role="matrix", plane=[0,0,1], direction=[1,0,0]),
                         precipitate=dict(role="precipitate", plane=[0,0,1], direction=[1,0,0]))
    for name, shape, sizes, angle in (("sphere","spherical",[8,8,8],0), ("plate","plate",[14,9,2],30)):
        theta = math.radians(angle)
        rotation = [[math.cos(theta),-math.sin(theta),0], [math.sin(theta),math.cos(theta),0], [0,0,1]]
        spec = build_precipitate(precipitate_id="synthetic-ni-" + name, revision="1", phase_id="ni",
            matrix=parents[0], precipitate=parents[1], morphology=shape, shape_rotation=rotation,
            dimensions=dict(length=sizes[0],width=sizes[1],thickness=sizes[2],unit="angstrom"),
            orientation_matrix=IDENTITY, orientation_relationship=relationship, source=source,
            source_paths={"matrix": inputs / "synthetic-substrate.vasp", "precipitate": inputs / "synthetic-film.vasp"})
        archive_case(records, catalog, name, spec, crystals)
    used = {p["resource_digest"] for name in ("coherent","semicoherent","incoherent","sphere","plate")
            for p in json.loads((records / (name + ".json")).read_bytes())["resources"].values()}
    save(records / "catalog.json", {k:catalog[k] for k in sorted(used)})


def bundle_for(output, name):
    from phase_scene import phase_bundle
    if name == "misfit-overlay":
        spec, resources = read_case(output, "semicoherent")
        plate, crystals = read_case(output, "plate")
        return phase_bundle(CASE_COMPONENTS[name], spec, resources, precipitate=plate, precipitate_resources=crystals)
    spec, resources = read_case(output, name)
    return phase_bundle(CASE_COMPONENTS[name], spec, resources)


def render_controls(output):
    from backend_adapters import node_call, render_pngs
    from publication_export import png_info, raster_plan, sized_svg, stamp_density
    from scene_renderer import render_svg

    directory = output / "diagnostics"
    directory.mkdir()
    report = dict(tools={}, views={}, mode="diagnostic", arrow_mode="explicit", scientific_review="pending")
    for name, component in CASE_COMPONENTS.items():
        bundle = bundle_for(output, name)
        svg = render_svg(bundle, mode="diagnostic", arrow_mode="explicit")
        root = ET.fromstring(svg)
        ids = [node.get("id") for node in root.iter() if node.get("id")]
        if (root.get("data-mode") != "diagnostic" or len(ids) != len(set(ids)) or
                any(n.tag.endswith(("}image", "}marker")) for n in root.iter())):
            raise ValueError(f"{name}: expected unique native vector objects and explicit arrow geometry")
        (directory / (name + ".svg")).write_bytes(svg)
        hashes = dict(svg=sha256(svg).hexdigest())
        plan = raster_plan(bundle["scene"]["figure_canvas"], dpi=152.4)
        pair = []
        for backend in ("chrome", "sharp"):
            versions, (raw,) = render_pngs(backend, [sized_svg(svg, plan["pixels"])], plan["pixels"])
            png = stamp_density(raw, plan["ppm"])
            if png_info(png)["pixels"] != plan["pixels"]:
                raise ValueError(f"{name}: wrong {backend} dimensions")
            (directory / f"{name}-{backend}.png").write_bytes(png)
            report["tools"].update(versions)
            hashes[backend] = sha256(png).hexdigest()
            pair.append(base64.b64encode(raw).decode("ascii"))
        comparison, = node_call("compare", pairs=[pair])
        if comparison["ink_pixels"] <= 0 or comparison["iou"] < .80 or comparison["ink_mae"] > .15:
            raise ValueError(f"{name}: cross-engine differences exceed the established diagnostic tolerances: {comparison}")
        report["views"][name] = dict(component=component, sha256=hashes, raster=plan, cross_engine=comparison,
            native_atom_views=sum(bool(n.get("data-atom-id")) for n in root.iter()), unique_xml_ids=len(ids))
    save(directory / "render-qa.json", report)


def generate(output):
    from backend_adapters import run_materials
    if output.exists():
        raise FileExistsError("Choose a new output directory")
    with TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "stage"
        stage.mkdir()
        run_materials("-X", "utf8", str(Path(__file__).resolve()), str(stage), "--records-only")
        render_controls(stage)
        stage.rename(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--records-only", action="store_true", help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.records_only:
        record_controls(args.output.resolve())
    else:
        generate(args.output.resolve())
