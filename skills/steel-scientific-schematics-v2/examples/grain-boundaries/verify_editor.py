"""Check SVG import and native .ai reopen on disposable copies in Adobe Illustrator."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import shutil
from urllib.parse import unquote
import xml.etree.ElementTree as ET

from generate import CASES, save


# Keep existing documents and the user's interaction preference intact. Report
# names up the ancestor chain because AI can put an SVG id on its wrapper group.
PROBE = r"""
(function(src, dest) {
    var previous = app.userInteractionLevel, doc = null, rows = [];
    function inspect(phase) {
        rows.push([phase, "inventory", doc.pathItems.length, doc.textFrames.length,
                   doc.layers.length, doc.rasterItems.length].join("|"));
        for (var i = 0; i < doc.pathItems.length; ++i) {
            var p = doc.pathItems[i], owner = p, names = [];
            while (owner && owner.typename != "Document" && owner.typename != "Application") {
                if (owner.name) names.push(encodeURIComponent(owner.name));
                owner = owner.parent;
            }
            var n = p.pathPoints.length, moved = false;
            if (names.length && p.editable && !p.hidden && !p.locked && !p.clipping && n) {
                var x = p.pathPoints[0].anchor;
                p.translate(0.25, 0);
                var y = p.pathPoints[0].anchor;
                p.translate(-0.25, 0);
                var z = p.pathPoints[0].anchor;
                moved = Math.abs(y[0]-x[0]-0.25)<0.002 && Math.abs(y[1]-x[1])<0.002 &&
                        Math.abs(z[0]-x[0])<0.002 && Math.abs(z[1]-x[1])<0.002;
            }
            rows.push([phase, "path", names.join(","), n, p.closed, p.filled, p.stroked,
                       p.clipping, p.editable, moved].join("|"));
        }
        for (var j = 0; j < doc.textFrames.length; ++j) {
            var t = doc.textFrames[j];
            rows.push([phase, "text", encodeURIComponent(t.contents), t.editable].join("|"));
        }
    }
    try {
        app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;
        doc = app.open(new File(src));
        inspect("import");
        var options = new IllustratorSaveOptions();
        options.pdfCompatible = true;
        doc.saveAs(new File(dest), options);
        doc.close(SaveOptions.DONOTSAVECHANGES);
        doc = null;
        doc = app.open(new File(dest));
        inspect("reopen");
    } finally {
        try { if (doc) doc.close(SaveOptions.DONOTSAVECHANGES); }
        finally { app.userInteractionLevel = previous; }
    }
    return rows.join("\n");
})(SRC_FILE, AI_FILE)
"""


def verify_case(app, path, work):
    source = path.read_bytes()
    copy = work / path.name
    ai = copy.with_suffix(".ai")
    if copy.exists() or ai.exists():
        raise FileExistsError(copy)
    shutil.copyfile(path, copy)
    xml = ET.fromstring(source)
    if xml.get("data-mode") != "diagnostic" or any(n.tag.endswith("}marker") for n in xml.iter()):
        raise ValueError("Expected diagnostic SVG with explicit vector arrowheads")
    atoms, arrows, zoom_parts = set(), set(), set()
    for node in xml.iter():
        name = node.get("id")
        if not name:
            continue
        if node.get("data-atom-id") or node.get("data-derived-atom-id"):
            atoms.add(name)
        part = node.get("data-part", "") or node.get("data-role", "")
        if ".leader." in part or part.endswith((".roi-frame", ".viewport-frame")):
            zoom_parts.add(name)
        if (node.get("data-arrow-for") or "arrow-shaft" in part or "arrow-head" in part or
                "shaft" in part or part.endswith("-head") or part in ("boundary-normal", "burgers-vector", "direction-A", "direction-B")):
            arrows.add(name)
    raw = str(app.DoJavaScript(PROBE.replace("SRC_FILE", json.dumps(copy.as_posix()))
                               .replace("AI_FILE", json.dumps(ai.as_posix()))))
    (work / (copy.stem + ".editor.log")).write_text(raw + "\n", encoding="utf-8")
    stages = {}
    for phase in ("import", "reopen"):
        by_name = defaultdict(list)
        text = []
        for line in raw.splitlines():
            stage, kind, *fields = line.split("|")
            if stage != phase:
                continue
            if kind == "inventory":
                paths, frames, layers, rasters = map(int, fields)
            elif kind == "text":
                text.append((unquote(fields[0]), fields[1] == "true"))
            else:
                names = [unquote(n) for n in fields[0].split(",") if n]
                pts = int(fields[1])
                closed, filled, stroked, clip, editable, moved = [s == "true" for s in fields[2:]]
                if not clip:
                    for name in names:
                        by_name[name].append((pts, closed, filled, stroked, editable, moved))
        editable = {name for name, values in by_name.items()
                    if any(pts and (filled or stroked) and edit and move
                           for pts, _, filled, stroked, edit, move in values)}
        distinct_atoms = {name for name in atoms if len(by_name[name]) == 1 and
                          any(pts >= 4 and closed and filled and edit and move
                              for pts, closed, filled, _, edit, move in by_name[name])}
        stages[phase] = dict(path_items=paths, text_frames=frames, layers=layers, raster_items=rasters,
            editable_native_atom_paths=len(distinct_atoms), source_atom_views=len(atoms),
            missing_atom_views=sorted(atoms-distinct_atoms), missing_arrow_parts=sorted(arrows-editable),
            source_zoom_parts=len(zoom_parts), missing_zoom_parts=sorted(zoom_parts-editable),
            explicit_arrow_parts=len(arrows), text=sorted(Counter(t for t, _ in text).items()),
            editable_text_frames=sum(ok for _, ok in text))
    # Zoom leaders carry no physical direction. Require two leaders and two frames in this fixture.
    expected_vectors = len(zoom_parts) == 4 if path.stem == "boundary-local-zoom" else bool(arrows)
    stages["passed"] = bool(atoms and expected_vectors and ai.is_file() and stages["import"] == stages["reopen"] and all(
        not s["missing_atom_views"] and not s["missing_arrow_parts"] and not s["missing_zoom_parts"] and s["raster_items"] == 0 and
        s["text_frames"] > 0 and s["text_frames"] == s["editable_text_frames"]
        for s in (stages["import"], stages["reopen"])))
    if copy.read_bytes() != source or path.read_bytes() != source:
        raise RuntimeError("An original SVG changed during native editor verification")
    stages.update(svg_sha256=sha256(source).hexdigest(), disposable_ai_sha256=sha256(ai.read_bytes()).hexdigest())
    return stages


def run(diagnostics, work):
    from win32com.client import dynamic

    work.mkdir(parents=True, exist_ok=False)
    app = dynamic.Dispatch("Illustrator.Application")
    receipt = dict(application="Adobe Illustrator", version=str(app.Version),
                   driver="Windows COM / ExtendScript", saved_with_pdf_compatibility=True, views={})
    for name in CASES:
        receipt["views"][name] = verify_case(app, diagnostics / (name + ".svg"), work)
    # Leave the user's application session available; the probe closes all test documents.
    receipt["passed"] = all(view["passed"] for view in receipt["views"].values())
    return receipt


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("diagnostics", type=Path)
    cli.add_argument("new_work_dir", type=Path)
    cli.add_argument("new_report", type=Path)
    args = cli.parse_args()
    if args.new_report.exists():
        raise FileExistsError(args.new_report)
    receipt = run(args.diagnostics.resolve(), args.new_work_dir.resolve())
    save(args.new_report, receipt)
    print("Illustrator", receipt["version"], {k:v["passed"] for k,v in receipt["views"].items()})
    raise SystemExit(0 if receipt["passed"] else 1)
