"""Record a separate human-editing delivery. Hashes identify files; reviews remain pending."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from publication_export import canonical_source, digest
from validate_bundle import read_json


def refinement_manifest(bundle, source, editor_input, ai, final_svg, pdf, *, illustrator_version,
                        edited_objects, arrow_mode="explicit", scientific_authorization=None, **options):
    paths = list(map(Path, (source, editor_input, ai, final_svg, pdf)))
    for index, path in enumerate(paths):
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"Missing or empty artifact: {path}")
        if any(path.samefile(other) for other in paths[:index]):
            raise ValueError("Use separate source, editor input, master and delivery files")
    if not illustrator_version.strip():
        raise ValueError("Record the actual Illustrator version")
    original = canonical_source(bundle, source, **options)
    incoming = canonical_source(bundle, editor_input, arrow_mode=arrow_mode, **options)
    tree = ET.fromstring(incoming)
    elements = {e.get("id"): e for e in tree.iter() if e.get("id")}
    protected = []
    for key, el in elements.items():
        science = el.get("data-science", "").split()
        relation = el.get("data-relation")
        if science or relation or el.get("data-role") == "scientific":
            protected.append(dict(id=key, scientific_ids=science, relation_id=relation,
                                  start=el.get("data-start"), end=el.get("data-end"),
                                  body=el.get("data-arrow-for")))
    protected_ids = {item["id"] for item in protected}
    if not isinstance(edited_objects, list):
        raise ValueError("edited_objects must be an explicit change list")
    for change in edited_objects:
        key, field = change["id"], change["field"]
        if key not in elements or not isinstance(change["reason"], str) or not change["reason"].strip():
            raise ValueError("Unknown source ID or missing reason for edit")
        el = elements[key]
        kind, role = el.get("data-kind"), el.get("data-role")
        allowed = {"color", "line_width"} if kind or el.get("data-arrow-for") else set()
        if kind == "text":
            allowed.update(("label_position", "font"))
        if role in ("decoration", "legend") and key not in protected_ids:
            allowed.add(role)
        if el.get("data-panel"):
            allowed.add("panel_spacing")
        if (field not in allowed or change.get("changes_science")) and not (scientific_authorization or "").strip():
            raise ValueError(f"{key}.{field} requires explicit scientific change authorization")
    names = ("source_svg", "editor_input", "ai_file", "final_svg", "final_pdf")
    hashes = [digest(original), digest(incoming), *(digest(p.read_bytes()) for p in paths[2:])]
    return {"source_revision": bundle["scene"]["revision"], "figure_id": bundle["scene"]["figure_id"],
            "source_bundle_sha256": digest(json.dumps(bundle, sort_keys=True, ensure_ascii=False,
                                           separators=(",", ":")).encode()),
            "arrow_mode": arrow_mode, "illustrator_version": illustrator_version,
            "refinement_profile_version": "2.0.0-m2.3.1",
            "files": {key:path.name for key,path in zip(names, paths)},
            **{key+"_sha256":value for key,value in zip(names, hashes)},
            "edited_objects": edited_objects, "protected_objects": protected,
            "scientific_change_authorization": scientific_authorization,
            "review_status": {"scientific":"pending", "visual":"pending", "publication":"pending",
                              "human_signoff":"pending"}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("bundle", "source", "editor_input", "ai", "final_svg", "pdf", "edits", "manifest"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--illustrator-version", required=True)
    parser.add_argument("--arrow-mode", choices=("explicit","marker"), default="explicit")
    parser.add_argument("--mode", choices=("diagnostic","publication"), default="diagnostic")
    parser.add_argument("--scientific-authorization")
    parser.add_argument("--asset-root", type=Path)
    parser.add_argument("--asset-grants", type=Path)
    args = parser.parse_args()
    result = refinement_manifest(read_json(args.bundle), args.source, args.editor_input, args.ai,
                                 args.final_svg, args.pdf, illustrator_version=args.illustrator_version,
                                 edited_objects=read_json(args.edits), arrow_mode=args.arrow_mode, mode=args.mode,
                                 asset_root=args.asset_root, asset_grants=read_json(args.asset_grants) if args.asset_grants else (),
                                 scientific_authorization=args.scientific_authorization)
    with args.manifest.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
