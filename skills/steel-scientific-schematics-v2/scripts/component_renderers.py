"""Trusted local renderer table. A scene registration supplies data only."""
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from panel_state import component_key
from render_errors import RenderError
from style_resolver import number
from svg_document import child


@dataclass(frozen=True)
class LocalGeometry:
    element: ET.Element
    editable: tuple


def symbol_preview(parameters, anchors):
    if "origin" not in anchors:
        raise RenderError("diagnostic symbol needs an origin anchor")
    if not isinstance(parameters.get("state"), str) or not parameters["state"].strip():
        raise RenderError("symbol-1 requires a nonempty string state")
    x, y = map(number, anchors["origin"])
    group = ET.Element("g", transform=f"translate({x} {y})")
    # A crossed box is a placeholder, never a model of a scientific structure.
    child(group, "path", d="M0 0 H3 V3 H0 Z M0 0 L3 3 M0 3 L3 0", fill="none")
    child(group, "title").text = "Diagnostic placeholder: " + parameters["state"]
    return LocalGeometry(group, ("geometry", "style"))


# Backends are added by reviewed Python code and must implement sfd.component.v1.
RENDERERS = {("symbol", "symbol-1"): symbol_preview}


def lookup_renderer(key, mode):
    renderer = RENDERERS.get(key)
    if renderer is None:
        raise RenderError(f"unregistered component renderer {key}")
    if key[0] == "symbol" and mode != "diagnostic":
        raise RenderError("symbol placeholder requires diagnostic mode")
    return renderer


def render_component(node, registrations, mode):
    key = component_key(node)
    renderer = lookup_renderer(key, mode)
    entry = registrations[key]
    anchors = {**entry["default_anchors"], **node["anchors"]}
    return renderer(node["geometry"]["parameters"], anchors)
