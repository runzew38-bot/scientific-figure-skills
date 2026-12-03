"""Verify actual files against export receipts and the frozen, independently signed QAReport."""
from pathlib import Path

from backend_adapters import CORE_VERSION
from pdf_inspection import inspect_pdf
from publication_export import canonical_source, digest, editable_nodes, page_matches, png_info, raster_plan


def renderer_stamp(backend, versions):
    return {"name":backend, "version":", ".join(f"{key}={versions[key]}" for key in sorted(versions))}


def preflight(bundle, source, directory, receipts, *, measurement=None, comparison=None, **options):
    svg = canonical_source(bundle, source, **options)
    source_hash = digest(svg)
    scene, qa = bundle["scene"], bundle["qa"]
    canvas = scene["figure_canvas"]
    mode = options.get("mode", "diagnostic")
    reasons, checked = [], []
    if mode != "publication":
        reasons.append("diagnostic_only")
    if qa["checked_revision"] != scene["revision"] or qa["decision"] != "pass":
        reasons.append("revision_or_review_incomplete")
    for review in ("scientific","visual","publication"):
        if qa[review]["status"] != "pass":
            reasons.append(review + "_review")
    if qa["human_review"] != "approved" or not qa["human_signoff"]:
        reasons.append("human_signoff")
    if qa["hard_failures"] or qa["unresolved_issues"]:
        reasons.append("open_review_findings")
    editable = editable_nodes(svg)
    if (not measurement or measurement.get("source_sha256") != source_hash
            or measurement.get("status") != "measured" or not measurement.get("versions", {}).get("chrome")
            or not {(x["panel_id"],x["node_id"]) for x in editable}.issubset(
                {(x["panel"],x["node"]) for x in measurement.get("geometry",[])})):
        reasons.append("browser_requires_measurement")
        measurement = {}
    else:
        if measurement["text_bounds"]["status"] not in ("inside","not_applicable"):
            reasons.append("text_bounds")
        if any(x["status"]!="pass" for x in measurement["findings"]):
            reasons.append("geometry_review")
        if any(n.get("font_usage", {}).get("status") not in ("pass", "generic_resolved")
               for n in measurement["geometry"] if "font" in n):
            reasons.append("font_review")
        if any(n.get("bitmap", {}).get("status")!="measured" for n in measurement["geometry"] if n["kind"]=="image"):
            reasons.append("bitmap_requires_measurement")
    root = Path(directory).resolve()
    approved = {row["path"]:row for row in qa["outputs"]}
    seen = set()
    source = Path(source).resolve()
    def check_record(location, expected):
        if location in seen:
            reasons.append("duplicate_receipt:" + location)
        seen.add(location)
        record = approved.get(location)
        if not record or any(record.get(k)!=v for k,v in expected.items()):
            reasons.append("output_not_signed_as_measured:" + location)

    if source.is_relative_to(root):
        location = source.relative_to(root).as_posix()
        if location in approved:
            check_record(location, dict(sha256=source_hash, revision=scene["revision"], format="svg",
                         renderer=renderer_stamp("scientific-svg", {"scene_renderer":CORE_VERSION}),
                         editable_objects=editable, **canvas))
    for receipt in receipts:
        location = receipt["path"]
        file = (root/location).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            reasons.append("missing_or_external_output:" + location)
            continue
        data = file.read_bytes()
        sha = digest(data)
        fmt, backend, versions = receipt["format"], receipt["backend"], receipt["versions"]
        info = {"path":location, "sha256":sha, "format":fmt, "backend":backend, "versions":versions}
        checked.append(info)
        if (sha != receipt["sha256"] or receipt["source_sha256"] != source_hash or receipt["mode"] != mode
                or (receipt["figure_id"],receipt["revision"]) != (scene["figure_id"],scene["revision"])
                or any(receipt[k]!=v for k,v in canvas.items()) or not versions or not all(versions.values())
                or fmt != file.suffix.lower()[1:]):
            reasons.append("receipt_mismatch:" + location)
        expected = dict(sha256=sha, revision=scene["revision"], format=fmt,
                        renderer=renderer_stamp(backend,versions), **canvas)
        if fmt == "png":
            plan = raster_plan(canvas, receipt["plan"]["dpi"], receipt["plan"]["pixels"])
            try:
                readback = png_info(data)
            except (ValueError, OverflowError) as exc:
                reasons.append("unreadable_png:" + location)
                info["error"] = str(exc)
                continue
            density = readback["density_ppm"]
            physical = [1000*n/d for n,d in zip(readback["pixels"],density)] if density and min(density)>0 else None
            info.update(readback, physical_mm=physical, editable_objects=0)
            if (readback != receipt["inspection"] or readback["pixels"] != plan["pixels"]
                    or readback["density_ppm"] != [plan["ppm"]]*2):
                reasons.append("png_dimensions_or_density:" + location)
            expected["editable_objects"] = []
            if (not comparison or not comparison.get("results") or comparison.get("source_sha256") != source_hash
                    or comparison.get("png_sha256",{}).get(backend)!=sha
                    or comparison.get("versions",{}).get(backend)!=versions):
                reasons.append("cross_engine_requires_measurement:" + location)
            elif any(r["status"] not in ("within_tolerance","no_detectable_loss") for r in comparison["results"]):
                reasons.append("cross_engine_review")
            if comparison and any(r["feature"]=="clip_loss" and r["ink_pixels"] for r in comparison["results"]):
                reasons.append("clipped_scene_ink_review")
            if backend=="sharp" and any("font" in n for n in measurement.get("geometry",[])):
                # Raster agreement cannot identify the font file chosen by librsvg.
                reasons.append("sharp_font_identity_requires_measurement")
        elif fmt == "pdf":
            readback = inspect_pdf(data)
            info["pdf"] = readback
            if (readback != receipt["inspection"] or readback["status"]!="measured" or not page_matches(readback,canvas)):
                reasons.append("pdf_page_or_inspection:" + location)
            reasons.append("pdf_object_editability_requires_measurement")
            if readback.get("limitations") or any(not f["embedded"] for f in readback.get("fonts",[])):
                reasons.append("pdf_font_or_resource_review")
            kinds = {node["kind"] for node in measurement.get("geometry", [])}
            if kinds.intersection({"path","connector","component"}) and not readback.get("vector_paints"):
                reasons.append("pdf_vector_geometry_requires_measurement")
            if "text" in kinds and not readback.get("text_runs"):
                reasons.append("pdf_native_text_requires_measurement")
            if (any(not i["dpi_xy"] for i in readback.get("images",[]))
                    or (readback.get("images") and "image" not in kinds)):
                reasons.append("pdf_bitmap_review")
        else:
            reasons.append("unsupported_format:" + location)
        check_record(location, expected)
    if not seen or set(approved)-seen:
        reasons.append("output_inventory_incomplete")
    return {"status":"blocked" if reasons else "pass", "reasons":list(dict.fromkeys(reasons)),
            "mode":mode, "revision":scene["revision"], "source_sha256":source_hash, "source_canvas_mm":canvas,
            "svg_editable_nodes":len(editable), "artifacts":checked, "human_review":qa["human_review"],
            "review_status":{k:qa[k]["status"] for k in ("scientific","visual","publication")},
            "source_bitmaps":[n["bitmap"] for n in measurement.get("geometry",[]) if "bitmap" in n]}
