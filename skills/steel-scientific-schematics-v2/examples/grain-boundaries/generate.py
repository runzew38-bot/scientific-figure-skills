"""Generate M3.3.3 records and diagnostic figures into a new directory."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
LEGACY = HERE.parent / "interface-adapter"
CASES = {
    "fcc-sigma3-twin": ("sigma3", "twin_boundary"),
    "fcc-sigma5-tilt": ("sigma5", "symmetric_tilt_grain_boundary"),
    "fcc-additional-tilt": ("extra-tilt", "symmetric_tilt_grain_boundary"),
    "fcc-twist": ("twist", "twist_grain_boundary"),
    "boundary-local-zoom": ("sigma5", "grain_boundary_local_zoom"),
    "boundary-dislocation": ("sigma3", "grain_boundary_defect_overlay"),
}


def save(path, record):
    path.write_text(json.dumps(record, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
                    + "\n", encoding="utf-8", newline="\n")


def record_controls(output):
    from grain_boundary_adapter import generate_controls
    controls = generate_controls(LEGACY / "inputs")
    out = output / "records"
    out.mkdir()
    index = {}
    for name, (spec, candidate) in controls.items():
        # Reference the preserved M3.3.1 candidate only after comparing its full content.
        prior = LEGACY / "records" / (name + ".json")
        if prior.is_file() and json.loads(prior.read_text("utf-8")) == candidate:
            record = {"base": "interface-adapter", "file": name + ".json"}
            path = prior
        else:
            path = out / (name + ".candidate.json")
            save(path, candidate)
            record = {"base": "generated", "file": path.name}
        save(out / (name + ".boundary.json"), spec)
        index[name] = dict(candidate=record, candidate_file_sha256=sha256(path.read_bytes()).hexdigest(),
                           boundary=name + ".boundary.json", candidate_id=candidate["candidate_id"])
    save(out / "index.json", index)


def load_control(output, entry):
    out = output / "records"
    ref = entry["candidate"]
    directory = LEGACY / "records" if ref["base"] == "interface-adapter" else out
    raw = (directory / ref["file"]).read_bytes()
    if sha256(raw).hexdigest() != entry["candidate_file_sha256"]:
        raise ValueError("Candidate record changed after indexing")
    return json.loads((out / entry["boundary"]).read_text("utf-8")), json.loads(raw)


def write_zoom_pdf(svg, destination):
    from backend_adapters import chrome_session
    from pdf_inspection import inspect_pdf
    root = ET.fromstring(svg)
    width, height = root.attrib["width"], root.attrib["height"]
    with chrome_session() as (page, versions):
        page.set_content(f"<style>@page{{size:{width} {height};margin:0}}html,body{{margin:0}}"
                         "svg{display:block}</style>" + svg.decode("utf-8").split("?>", 1)[-1])
        page.evaluate("document.fonts.ready")
        raw = page.pdf(prefer_css_page_size=True, print_background=True)
    inspection = inspect_pdf(raw)
    expected = [float(size.removesuffix("mm")) for size in (width, height)]
    if (inspection["status"] != "measured" or len(inspection["pages_mm"]) != 1 or
            max(abs(a-b) for a, b in zip(inspection["pages_mm"][0], expected, strict=True)) > 0.35 or
            inspection["images"] or not inspection["vector_paints"] or not inspection["text_runs"]):
        raise ValueError(f"Zoom PDF geometry or vector/text inspection failed: {inspection}")
    destination.write_bytes(raw)
    return dict(backend=versions, sha256=sha256(raw).hexdigest(), inspection=inspection,
                expected_page_mm=expected, print_rounding_tolerance_mm=0.35)


def render_controls(output):
    from backend_adapters import node_call, render_pngs
    from controls import twin_screw_definition
    from grain_boundary_scene import boundary_bundle
    from grain_boundary_overlay import bind_boundary_defect
    from publication_export import png_info, raster_plan, sized_svg, stamp_density
    from scene_renderer import render_svg

    index = json.loads((output / "records/index.json").read_text("utf-8"))
    diagnostics = output / "diagnostics"
    diagnostics.mkdir()
    report = dict(scientific_review="pending", arrow_mode="explicit", tools={}, views={})
    for name, (control, kind) in CASES.items():
        spec, candidate = load_control(output, index[control])
        options = {}
        if kind == "grain_boundary_defect_overlay":
            point = spec["qa"]["geometry"]["plane_point_lab_angstrom"]
            definition = twin_screw_definition(candidate, point)
            overlay = bind_boundary_defect(candidate, definition, plane_point_angstrom=point)
            options["overlay"] = overlay
            save(output / "records/overlay.json", overlay)
        bundle = boundary_bundle(spec, candidate, kind, **options)
        svg = render_svg(bundle, mode="diagnostic", arrow_mode="explicit")
        (diagnostics / (name + ".svg")).write_bytes(svg)
        xml = ET.fromstring(svg)
        ids = [n.attrib["id"] for n in xml.iter() if "id" in n.attrib]
        if (len(ids) != len(set(ids)) or xml.get("data-mode") != "diagnostic" or
                any(n.tag.endswith(("}image", "}marker")) for n in xml.iter())):
            raise ValueError(f"{name}: vector identity or explicit geometry validation failed")
        plan = raster_plan(bundle["scene"]["figure_canvas"], dpi=152.4)
        sized = sized_svg(svg, plan["pixels"])
        raw_pngs = []
        hashes = {"svg": sha256(svg).hexdigest()}
        for engine in ("sharp", "chrome"):
            versions, (raw,) = render_pngs(engine, [sized], plan["pixels"])
            png = stamp_density(raw, plan["ppm"])
            if png_info(png)["pixels"] != plan["pixels"]:
                raise ValueError(f"{name}: {engine} PNG dimensions differ")
            (diagnostics / f"{name}-{engine}.png").write_bytes(png)
            hashes[engine] = sha256(png).hexdigest()
            report["tools"].update(versions)
            raw_pngs.append(base64.b64encode(raw).decode("ascii"))
        metric, = node_call("compare", pairs=[raw_pngs])
        if not metric["ink_pixels"] or metric["iou"] < 0.80 or metric["ink_mae"] > 0.15:
            raise ValueError(f"{name}: cross-engine ink comparison outside M3.3.1 tolerances: {metric}")
        report["views"][name] = dict(source_record=index[control]["boundary"], candidate_id=candidate["candidate_id"],
            component=kind, unique_xml_ids=len(ids), raster=plan, cross_engine=metric, sha256=hashes)
        if kind == "grain_boundary_local_zoom":
            report["zoom_pdf"] = write_zoom_pdf(svg, diagnostics / (name + ".pdf"))
    save(diagnostics / "render-qa.json", report)


def generate(output):
    from backend_adapters import run_materials
    if output.exists():
        raise FileExistsError("Select a new output directory")
    with TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "stage"
        stage.mkdir()
        run_materials("-X", "utf8", str(Path(__file__).resolve()), str(stage), "--records-only")
        render_controls(stage)
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--records-only", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.records_only:
        record_controls(args.output.resolve())
    else:
        generate(args.output.resolve())
