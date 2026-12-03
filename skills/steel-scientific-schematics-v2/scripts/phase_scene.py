"""Compose a frozen five-record diagnostic scene around a versioned phase resource."""
from hashlib import sha256
import json
from pathlib import Path

from grain_boundary_components import pack_resource, scientific_key
from phase_components import COMPONENTS, PRECIPITATES, TITLES, VERSION, scene_registration


def phase_bundle(component_id, spec, resources, *, precipitate=None, precipitate_resources=None,
                 overlay=None, view=None, title=None):
    """Embed complete, hash-addressed inputs. An optional envelope is an independent inset."""
    if component_id not in COMPONENTS:
        raise ValueError(f"Unknown phase component {component_id}")
    if (precipitate is None) != (precipitate_resources is None):
        raise ValueError("The precipitate inset requires both its spec and its resources")
    if (overlay is not None or precipitate is not None) and component_id != "interface_misfit_overlay":
        raise ValueError("Only the misfit component accepts a bound overlay or a precipitate inset")
    particle = component_id in PRECIPITATES or (component_id == "orientation_relationship" and "precipitate_id" in spec)
    science_id = spec["precipitate_id" if particle else "interface_id"]
    key = scientific_key(science_id)
    scene_id = "view-" + component_id + "-" + sha256(science_id.encode("utf-8")).hexdigest()[:10]
    source = spec["source"]
    params = dict(science_id=science_id, source_scene_id=scene_id, spec=pack_resource(spec),
                  resources=pack_resource(resources), title=title or TITLES[component_id],
                  view={"projection":"orthographic", **(view or {})})
    if overlay is not None:
        params["overlay"] = pack_resource(overlay)
    if precipitate is not None:
        params.update(precipitate=pack_resource(precipitate), precipitate_resources=pack_resource(precipitate_resources))
    stamp = json.dumps(params, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")).encode("utf-8")
    rev = spec["revision"] + "." + sha256(stamp).hexdigest()[:12]
    params["source_revision"] = rev
    fixture = Path(__file__).resolve().parents[1] / "examples/synthetic-renderer-test/fixture.json"
    bundle = json.loads(fixture.read_text(encoding="utf-8"))
    for record in bundle.values():
        record.update(figure_id=scene_id, revision=rev)
    evidence = dict(status="reported", source_ids=["definition"])
    mechanism = bundle["mechanism"]
    src = mechanism["sources"]["design"]
    src.update(locator=source["locator"])
    src["metadata"].update(title=params["title"], identifier=params["spec"]["sha256"],
                           location={"section": "geometry.parameters"})
    claim = ("A versioned morphology definition sets the particle shape and dimensions." if particle else
             "The bound phase definition supplies the interface geometry and the scope of its evidence.")
    if component_id == "orientation_relationship":
        claim = "Versioned parent frames and any specified indexed correspondence define the displayed orientation geometry."
    mechanism.update(question="Which geometry is supported by the supplied phase definition?",
                     claim=dict(text=claim, evidence=evidence), sources={"definition": src},
                     objects={key:dict(label=params["title"], object_type="structure", evidence=evidence),
                              "sites":dict(label="Source geometry", object_type="structure", evidence=evidence)},
                     relations={"defines":dict(subject=key, object="sites", predicate="has_geometry",
                                               relation_type="spatial", evidence=evidence)},
                     constraints={"scope":dict(kind="geometry_provenance", object_ids=[key,"sites"],
                          value="Use coordinates, indices and identifications with bound provenance.", evidence=evidence)},
                     forbidden_additions=["Unspecified atomic registry, defect sites or phase identifications"],
                     context={"material":{"value":"Named matrix and precipitate", "evidence":evidence},
                              "experimental_conditions":{"origin":{"value":source["origin"], "evidence":evidence}}})
    width, height = 180, 100
    visual = bundle["visual"]
    visual.update(archetype=params["title"], focus=dict(relation_ids=["defines"], message=params["title"]),
                  shape_language="Orthographic geometry with independently editable sites, vectors and outlines")
    visual["colors"]["figure_background"]="#FFFFFF"
    visual["hierarchy"].update(primary=[key],secondary=["sites"])
    visual["composition"].update(panel_aspect_ratio=width/height, placement={"a":dict(row=1,column=1,
                                viewport=dict(x_mm=4,y_mm=4,width_mm=width,height_mm=height))})
    node = dict(id="phase",scientific_ids=[key,"sites"],node_type="component",semantic_role="scientific",
                layer="shapes",transform=dict(translate=[0,0],rotate_deg=0,scale=[1,1],pivot=[0,0]),anchors={},
                style=dict(fill="ink",stroke=None,line=None),editable=["geometry","transform","anchors","style"],
                geometry=dict(component=component_id,component_version=VERSION,parameters=params))
    bundle["scene"].update(scene_id=scene_id,layers=["shapes"],objects=[node],component_registry=[scene_registration(component_id)],
                           panel_canvas=dict(width_mm=width,height_mm=height),figure_canvas=dict(width_mm=width+8,height_mm=height+8))
    bundle["panels"]["mother_scene"]=scene_id
    bundle["panels"]["panels"][0].update(inherit=["phase"],event=dict(relation_ids=["defines"],reason=claim))
    bundle["qa"]["unresolved_issues"]=["Scientific and visual review of this versioned geometry remain pending."]
    return bundle
