"""Engineering observations in physical figure coordinates. Never writes review decisions."""
from itertools import combinations, pairwise
import math
from pathlib import Path

from backend_adapters import BackendError, chrome_session, invoke, open_svg
from geometry_engine import viewport_transform
from panel_state import component_registry, route_points
from publication_export import canonical_source, digest, raster_plan
from text_bounds import preflight_text_bounds
from validate_bundle import validate_bundle


def overlaps(a, b):
    return min(a[2],b[2]) > max(a[0],b[0]) and min(a[3],b[3]) > max(a[1],b[1])


def crossing(a,b,c,d):
    def turn(p,q,r):
        return (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])
    return turn(a,b,c)*turn(a,b,d)<0 and turn(c,d,a)*turn(c,d,b)<0


def outside(bounds, window, tol=.001):
    left,top,right,bottom = bounds
    return left < window[0]-tol or top < window[1]-tol or right > window[2]+tol or bottom > window[3]+tol


def fonts_used(page, items):
    """Chromium platform font usage. Empty glyph reports are explicitly inconclusive."""
    from playwright.sync_api import Error
    session = page.context.new_cdp_session(page)
    try:
        session.send("DOM.enable")
        session.send("CSS.enable")
        root = session.send("DOM.getDocument")["root"]["nodeId"]
        nodes = session.send("DOM.querySelectorAll", {"nodeId": root, "selector": "text"})["nodeIds"]
        for item in items:
            if "font" not in item:
                continue
            index = item["index"]
            fonts = session.send("CSS.getPlatformFontsForNode", {"nodeId": nodes[index]})["fonts"]
            family = item["font"]["family"]
            requested = family.split(",")[0].strip(" '\"").casefold()
            used = [f["familyName"] for f in fonts if f["glyphCount"]]
            status = "requires_measurement"
            if used:
                if requested in ("serif", "sans-serif", "monospace", "system-ui"):
                    status = "generic_resolved"
                else:
                    status = "fallback" if any(s.casefold()!=requested for s in used) else "pass"
            item["font_usage"] = {"status":status, "requested":family, "actual":used}
    except Error as exc:
        for item in items:
            if "font" in item:
                item.setdefault("font_usage", {"status":"requires_measurement", "reason":str(exc)})
    finally:
        session.detach()


def geometry_report(bundle, items):
    scene, visual = bundle["scene"], bundle["visual"]
    states = validate_bundle(bundle, return_states=True)
    registry = component_registry(scene)
    page = [0,0,scene["figure_canvas"]["width_mm"],scene["figure_canvas"]["height_mm"]]
    findings, edges = [], {}
    def note(check, status, objects, **detail):
        findings.append(dict(check=check, status=status, objects=objects, **detail))

    for item in items:
        panel, key = item["panel"], item["node"]
        node = states[panel][key]
        viewport = visual["composition"]["placement"][panel]["viewport"]
        window = [viewport["x_mm"], viewport["y_mm"], viewport["x_mm"]+viewport["width_mm"],
                  viewport["y_mm"]+viewport["height_mm"]]
        bounds = item["bounds_mm"]
        for label, area in (("page_geometry",page), ("panel_geometry",window)):
            if outside(bounds, area):
                note(label, "overflow", [item["id"]], bounds_mm=bounds)
            elif item.get("paint_envelope_mm") and outside(item["paint_envelope_mm"], area):
                note(label + "_ink", "requires_measurement", [item["id"]], reason="Stroke or marker near boundary")
        widths = item["stroke_mm"]
        if widths is not None:
            line = node["style"]["line"]
            if line is None:
                note("stroke_width", "requires_measurement", [item["id"]], reason="No physical line token")
            else:
                target = visual["lines"][line]["width_pt"]*25.4/72
                if any(abs(w-target)>.005 for w in widths):
                    note("stroke_width", "review_required", [item["id"]], measured_mm=widths, token_mm=target)
        if item["kind"] != "connector":
            continue
        edge = node["connector"]
        mapping = viewport_transform(scene, viewport)
        points = [mapping.apply(p) for p in route_points(edge, states[panel], registry)]
        error = max(math.dist(a,b) for a,b in zip(item["endpoints_mm"], [points[0],points[-1]]))
        note("endpoint_offset", "pass" if error <= .01 else "fail", [item["id"]], max_mm=error)
        edges[item["id"]] = (edge["routing"]["type"], points)
    for a,b in combinations(items, 2):
        if a["panel"] != b["panel"]:
            continue
        box_a,box_b = a["bounds_mm"],b["bounds_mm"]
        if a["kind"]==b["kind"]=="connector":
            # Inclusive bounds also admit perfectly horizontal and vertical segments.
            if any(box_a[i] > box_b[i+2]+.001 or box_b[i] > box_a[i+2]+.001 for i in (0,1)):
                continue
            (ta,pa),(tb,pb) = edges[a["id"]],edges[b["id"]]
            if "cubic_bezier" in (ta,tb):
                status = "requires_measurement"
            elif any(crossing(p,q,r,s) for p,q in pairwise(pa) for r,s in pairwise(pb)):
                status = "crossing"
            else:
                status = "requires_measurement"  # touching or collinear bounds can be ambiguous
            note("arrow_crossing", status, [a["id"],b["id"]])
        if overlaps(box_a, box_b):
            ids = [a["id"],b["id"]]
            note("collision_candidate", "review_required", ids)
            if "text" in (a["kind"], b["kind"]):
                note("label_overlap", "requires_measurement", ids, topmost=b["id"])
    return findings


def measure_svg(svg, pixels):
    with chrome_session() as (page, versions):
        open_svg(page, svg, pixels)
        text = preflight_text_bounds(page)
        script = Path(__file__).with_name("browser_geometry.js").read_text(encoding="utf-8")
        items = page.evaluate(script)
        fonts_used(page, text["items"])
        usage = {(t["panel"],t["node"]):t["font_usage"] for t in text["items"] if "font_usage" in t}
        for item in items:
            if "font" in item:
                item["font_usage"] = usage.get((item["panel"],item["node"]), {"status":"requires_measurement"})
    return versions, (text,items)


def measure(bundle, source, **options):
    svg = canonical_source(bundle, source, **options)
    size = raster_plan(bundle["scene"]["figure_canvas"])["pixels"]
    try:
        rendered = invoke("chrome", "measure_svg", svg=svg, pixels=size)
        versions, (text,items) = rendered["versions"], rendered["output"]
    except BackendError as exc:
        return {"source_sha256":digest(svg), "backend":"chrome", "status":"requires_measurement",
                "reason":str(exc), "text_bounds":preflight_text_bounds(), "geometry":[], "findings":[]}
    return {"source_sha256":digest(svg), "status":"measured", "backend":"chrome", "versions":versions, "geometry":items,
            "text_bounds":text, "findings":geometry_report(bundle, items),
            "scope":"Unclipped geometry boxes; ink/marker extents and overlapping boxes need raster or human inspection."}
