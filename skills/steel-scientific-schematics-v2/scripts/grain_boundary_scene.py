"""Build a complete five-record SceneSpec bundle from bound crystal data."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from grain_boundary_components import (COMPONENTS, TITLES, VERSION, default_zoom, pack_resource,
                                       scene_registration, scientific_key)


def boundary_bundle(spec, candidate, kind, *, zoom=None, overlay=None, view=None, title=None):
    """Use render_svg(bundle, mode="diagnostic", arrow_mode="explicit") for editable delivery.

    All scientific records and view settings travel inside the registered component
    parameters. No disk-backed resource resolver or optional materials package is
    needed to re-render archived, checked JSON records.
    """
    if kind not in COMPONENTS:
        raise ValueError(f"Unknown grain-boundary component {kind}")
    if zoom is not None and kind != "grain_boundary_local_zoom":
        raise ValueError("ROI settings belong to the grain_boundary_local_zoom component")
    if (overlay is not None) != (kind == "grain_boundary_defect_overlay"):
        raise ValueError("The defect overlay component requires its bound overlay record")
    schematic = candidate is None and spec["source"]["kind"] == "schematic"
    indexed = candidate is None and spec["source"]["kind"] in ("ideal_model","file_supported")
    if candidate is None and not (schematic and kind == "bicrystal" or
                                  indexed and kind in ("bicrystal","grain_boundary_plane")):
        raise ValueError(f"{kind} requires an atomistic candidate for the supplied source mode")
    source_id = spec["grain_boundary_id"]
    boundary_key = scientific_key(source_id)
    default_mode = "spatial" if kind in ("grain_boundary_plane", "twist_grain_boundary",
                                         "grain_boundary_defect_overlay") else "section"
    view = view if view is not None else {"mode": default_mode}
    if isinstance(view, str):
        view = {"mode": view}
    appearance = dict(view=deepcopy(view), title=title or TITLES[kind])
    if kind == "grain_boundary_local_zoom":
        items = default_zoom() if zoom is None else zoom
        appearance["zooms"] = deepcopy([items] if isinstance(items, dict) else items)
    if overlay is not None:
        appearance["overlay"] = pack_resource(overlay)
    scene_id = "view-" + kind + "-" + hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:10]
    stamp = json.dumps([spec["qa"]["record_binding_sha256"], appearance],
                       allow_nan=False, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    revision = spec["revision"] + "." + hashlib.sha256(stamp).hexdigest()[:12]
    params = dict(spec=pack_resource(spec), candidate=pack_resource(candidate), grain_boundary_id=source_id,
                  source_scene_id=scene_id,
                  source_revision=revision, **appearance)
    fixture = Path(__file__).resolve().parents[1] / "examples/synthetic-renderer-test/fixture.json"
    bundle = json.loads(fixture.read_text(encoding="utf-8"))
    for record in bundle.values():
        record.update(figure_id=scene_id, revision=revision)
    evidence = {"status": "reported", "source_ids": ["candidate"]}
    mechanism = bundle["mechanism"]
    source = mechanism["sources"]["design"]
    source.update(locator=spec["source"]["locator"])
    source["metadata"].update(title="Schematic region definition" if schematic else "Bound grain-boundary geometry",
                              identifier=spec["qa"]["record_binding_sha256"], location={"section": "geometry.parameters"})
    mechanism.update(sources={"candidate": source},
                     question="How do the two indexed crystals meet in this generated candidate?",
                     claim={"text":"Two conceptual regions share a boundary." if schematic else
                                   "Indexed planes, projected sites and orientation data describe this candidate.",
                            "evidence":evidence},
                     objects={boundary_key:{"label":"Boundary", "object_type":"structure", "evidence":evidence},
                              "sites":{"label":"Grain regions" if schematic else "Candidate sites",
                                       "object_type":"structure", "evidence":evidence}},
                     relations={"joins":{"subject":boundary_key, "object":"sites", "predicate":"separates",
                                        "relation_type":"spatial", "evidence":evidence}},
                     constraints={"source":{"kind":"atom_provenance","object_ids":[boundary_key,"sites"],
                         "value":"Conceptual regions only." if schematic else
                                 "Each displayed site must refer to a candidate atom and its periodic image.",
                         "evidence":evidence}},
                     forbidden_additions=["Atomic relaxation, interfacial stability or experimental confirmation"],
                     context={"material":{"value":"Boundary and named parent crystals", "evidence":evidence},
                              "experimental_conditions":{"origin":{"value":spec["source"]["kind"], "evidence":evidence}}})
    visual = bundle["visual"]
    visual.update(archetype="Conceptual regions" if schematic else "Indexed bicrystal",
                  focus={"relation_ids":["joins"], "message":appearance["title"]},
                  shape_language="Two named grain regions with an editable boundary" if schematic else
                                 "Independent atomic sites, indexed directions and boundary geometry")
    if indexed:
        mechanism["question"] = "How do the parent bases and signed indexed planes align in the common frame?"
        mechanism["claim"]["text"] = "Two oriented parent bases share the indexed plane normal."
        mechanism["objects"]["sites"]["label"] = "Oriented parent bases"
        mechanism["constraints"]["source"].update(kind="basis_provenance",
                 value="The parent bases determine plane orientation; its display origin is arbitrary.")
        visual["shape_language"] = "Two oriented basis frames and an indexed plane through a display origin"
    visual["colors"]["figure_background"] = "#FFFFFF"
    visual["hierarchy"].update(primary=[boundary_key], secondary=["sites"])
    width, height = 180, 100
    visual["composition"].update(panel_aspect_ratio=width / height, placement={"a":dict(row=1, column=1,
                                  viewport=dict(x_mm=4, y_mm=4, width_mm=width, height_mm=height))})
    node = dict(id="boundary", scientific_ids=[boundary_key, "sites"], node_type="component", semantic_role="scientific",
                layer="shapes", transform=dict(translate=[0,0],rotate_deg=0,scale=[1,1],pivot=[0,0]), anchors={},
                style=dict(fill="ink",stroke=None,line=None), editable=["geometry","transform","anchors","style"],
                geometry=dict(component=kind,component_version=VERSION,parameters=params))
    scene = bundle["scene"]
    scene.update(scene_id=scene_id, layers=["shapes"], objects=[node], component_registry=[scene_registration(kind)],
                 panel_canvas=dict(width_mm=width,height_mm=height), figure_canvas=dict(width_mm=width+8,height_mm=height+8))
    panel, = bundle["panels"]["panels"]
    bundle["panels"]["mother_scene"] = scene_id
    reason = "Locate the shared conceptual boundary." if schematic else "Project the checked candidate."
    if indexed:
        reason = "Project the oriented parent bases and the common plane direction."
    panel.update(inherit=["boundary"], event=dict(relation_ids=["joins"], reason=reason))
    scope = "schematic definition" if schematic else "generated candidate"
    if indexed:
        scope = "indexed parent geometry"
    bundle["qa"]["unresolved_issues"] = [f"Scientific review of the {scope} is pending."]
    return bundle
