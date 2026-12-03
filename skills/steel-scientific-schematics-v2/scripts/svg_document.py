"""Build a standalone, deterministic XML tree with millimetre viewports."""
import json
import math
from xml.etree import ElementTree as ET

from geometry_engine import viewport_transform
from render_errors import RenderError
from style_resolver import number

SVG = "http://www.w3.org/2000/svg"


def explicit_heads(layer, attrs, points, arrow):
    """Bake the existing 8-unit marker viewport into ordinary panel-local paths."""
    if arrow == "none":
        return
    width = float(attrs.get("stroke-width", 1))
    unit = 6 * width / 8
    ends = ("start", "end") if arrow == "both" else ("end",)
    for end in ends:
        route = points if end == "start" else points[::-1]
        x, y = route[0]
        # The first distinct handle/waypoint gives the outward endpoint tangent.
        previous = next((p for p in route[1:] if tuple(p) != (x, y)), None)
        if previous is None:
            raise RenderError("Cannot orient arrow on a zero-length route")
        dx, dy = x - previous[0], y - previous[1]
        length = math.hypot(dx, dy)
        ux, uy = dx / length, dy / length
        def wing(side):
            return (x - 6*unit*ux - side*3*unit*uy, y - 6*unit*uy + side*3*unit*ux)
        vertices = (wing(-1), (x, y), wing(1))
        data = "M" + " L".join(" ".join(map(number, p)) for p in vertices)
        style = {"fill": attrs["stroke"], "stroke": "none"}
        if arrow == "open":
            style.update(fill="none", stroke=attrs["stroke"])
            style["stroke-width"] = number(unit)
        else:
            data += " Z"
        child(layer, "path", id="arrow." + end + "." + attrs["id"], d=data,
              **{"data-arrow-for": attrs["id"], "data-relation": attrs["data-relation"]}, **style)


def matrix(m):
    return "matrix(" + " ".join(number(x) for x in (m.a, m.b, m.c, m.d, m.e, m.f)) + ")"


def child(parent, tag, **attrs):
    return ET.SubElement(parent, tag, attrs)


class SVGDocument:
    def __init__(self, scene, visual, mode):
        w, h = (number(scene["figure_canvas"][k]) for k in ("width_mm", "height_mm"))
        self.root = ET.Element("svg", xmlns=SVG, width=w + "mm", height=h + "mm",
                               viewBox=f"0 0 {w} {h}", id="figure." + scene["figure_id"])
        self.root.set("data-mode", mode)
        self.root.set("data-revision", scene["revision"])
        child(self.root, "title").text = scene["figure_id"]
        child(self.root, "desc").text = visual["shape_language"]
        self.defs = child(self.root, "defs")
        if "figure_background" in visual["colors"]:
            child(self.root, "rect", id="background.figure", x="0", y="0", width=w, height=h,
                  fill=visual["colors"]["figure_background"])
        self.scene = scene

    def panel(self, panel, viewport, *, figure_clip=False):
        panel_id = panel["id"]
        canvas = self.scene["panel_canvas"]
        clip_id = "clip." + panel_id
        clip = child(self.defs, "clipPath", id=clip_id, clipPathUnits="userSpaceOnUse")
        mapping = viewport_transform(self.scene, viewport)
        clip_attr = {"clip-path": f"url(#{clip_id})"}
        parent = self.root
        if figure_clip:
            # Illustrator bakes clip coordinates into the artboard on export.
            # Keep the clip owner in figure space so it cannot apply the panel matrix twice.
            child(clip, "rect", x=number(viewport["x_mm"]), y=number(viewport["y_mm"]),
                  width=number(viewport["width_mm"]), height=number(viewport["height_mm"]))
            parent = child(parent, "g", id="window." + panel_id, **clip_attr)
            clip_attr = {}
        else:
            child(clip, "rect", width=number(canvas["width_mm"]), height=number(canvas["height_mm"]))
        group = child(parent, "g", id="panel." + panel_id, transform=matrix(mapping),
                      **{"data-panel": panel_id}, **clip_attr)
        lineage = {k: panel[k] for k in ("parent", "event", "evolution") if k in panel}
        child(group, "metadata").text = json.dumps(lineage, ensure_ascii=False, sort_keys=True,
                                                  separators=(",", ":"))
        return group, mapping.a

    def arrowheads(self, attrs, prefix, arrow):
        if arrow == "none":
            return
        marker_id = "marker." + prefix
        marker = child(self.defs, "marker", id=marker_id, viewBox="0 0 8 8", refX="7", refY="4",
                       markerWidth="6", markerHeight="6", markerUnits="strokeWidth",
                       orient="auto-start-reverse")
        color = attrs["stroke"]
        if arrow == "open":
            child(marker, "path", d="M1 1 L7 4 L1 7", fill="none", stroke=color)
        else:
            child(marker, "path", d="M1 1 L7 4 L1 7 Z", fill=color)
        attrs["marker-end"] = f"url(#{marker_id})"
        if arrow == "both":
            attrs["marker-start"] = attrs["marker-end"]

    def serialize(self):
        data = ET.tostring(self.root, encoding="utf-8", xml_declaration=True).replace(b"\r", b"&#13;") + b"\n"
        try:
            ET.fromstring(data)  # XML 1.0 forbids certain characters even as character references.
        except ET.ParseError as exc:
            raise RenderError(f"invalid XML character in SVG content: {exc}") from exc
        return data
