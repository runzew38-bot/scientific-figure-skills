"""Trusted local renderer table. A scene registration supplies data only."""
from dataclasses import dataclass
from functools import partial
from xml.etree import ElementTree as ET

from panel_state import component_key
from crystal_components import VERSION, render_lattice
from crystal_structure import PROTOTYPES
from dislocation_components import render as render_dislocation
from dislocation_model import IMPLEMENTED
from grain_boundary_components import COMPONENTS as BOUNDARIES, descriptor as boundary_descriptor, render as render_boundary
from phase_components import COMPONENTS as PHASES, descriptor as phase_descriptor, render as render_phase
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


def crystal_geometry(name, parameters, anchors, *, require_confirmed=False):
    element = render_lattice(name, parameters, anchors, require_confirmed=require_confirmed)
    return LocalGeometry(element, ("atoms", "cell_edges", "basis", "style"))


for prototype in PROTOTYPES:
    RENDERERS[prototype, VERSION] = partial(crystal_geometry, prototype)


def dislocation_geometry(name, parameters, anchors, *, require_confirmed=False):
    element = render_dislocation(name, parameters, anchors, require_confirmed=require_confirmed)
    return LocalGeometry(element, ("atoms", "line", "slip_plane", "burgers", "core", "annotation"))


for component in IMPLEMENTED:
    RENDERERS[component, VERSION] = partial(dislocation_geometry, component)


def boundary_geometry(name, parameters, anchors, *, require_confirmed=False):
    element = render_boundary(name, parameters, anchors, require_confirmed=require_confirmed)
    if element.get("data-evidence") == "conceptual":
        return LocalGeometry(element, ("regions", "conceptual_boundary", "annotations"))
    if element.get("data-geometry-scope") == "indexed_only":
        return LocalGeometry(element, ("parent_A_basis", "parent_B_basis", "boundary_plane", "normal", "annotations"))
    return LocalGeometry(element, tuple(boundary_descriptor(name)["editable_fields"]))


for component in BOUNDARIES:
    RENDERERS[component, VERSION] = partial(boundary_geometry, component)


def phase_geometry(name, parameters, anchors, *, require_confirmed=False):
    element = render_phase(name, parameters, anchors, require_confirmed=require_confirmed)
    return LocalGeometry(element, tuple(phase_descriptor(name)["editable_fields"]))


for component in PHASES:
    RENDERERS[component, VERSION] = partial(phase_geometry, component)


def lookup_renderer(key, mode):
    renderer = RENDERERS.get(key)
    if renderer is None:
        raise RenderError(f"unregistered component renderer {key}")
    if key[0] == "symbol" and mode != "diagnostic":
        raise RenderError("symbol placeholder requires diagnostic mode")
    if (key[0] in PROTOTYPES or key[0] in IMPLEMENTED or key[0] in BOUNDARIES or key[0] in PHASES) and mode == "publication":
        return partial(renderer, require_confirmed=True)
    return renderer


def render_component(node, registrations, mode):
    key = component_key(node)
    renderer = lookup_renderer(key, mode)
    entry = registrations[key]
    anchors = {**entry["default_anchors"], **node["anchors"]}
    return renderer(node["geometry"]["parameters"], anchors)
