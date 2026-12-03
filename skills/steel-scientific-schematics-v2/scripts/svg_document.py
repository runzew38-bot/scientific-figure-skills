"""Build a standalone, deterministic XML tree with millimetre viewports."""
import json
from xml.etree import ElementTree as ET

from geometry_engine import viewport_transform
from render_errors import RenderError
from style_resolver import number

SVG = "http://www.w3.org/2000/svg"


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
        self.scene = scene

    def panel(self, panel, viewport):
        panel_id = panel["id"]
        canvas = self.scene["panel_canvas"]
        clip_id = "clip." + panel_id
        clip = child(self.defs, "clipPath", id=clip_id, clipPathUnits="userSpaceOnUse")
        child(clip, "rect", width=number(canvas["width_mm"]), height=number(canvas["height_mm"]))
        mapping = viewport_transform(self.scene, viewport)
        group = child(self.root, "g", id="panel." + panel_id, transform=matrix(mapping),
                      **{"data-panel": panel_id, "clip-path": f"url(#{clip_id})"})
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
