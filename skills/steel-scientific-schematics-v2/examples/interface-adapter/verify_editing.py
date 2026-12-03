"""Verify local copies of the three synthetic diagnostic SVGs in Illustrator and Chrome.

Run on Windows with pywin32, Illustrator, Chrome, Playwright and pypdf. Supply
the frozen V1 nature_qa directory and a Python with its PyMuPDF dependency.
Keep the verification directory outside the skill; only editor-qa.json ships.
"""
import argparse
from collections import Counter
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from urllib.parse import unquote
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
SKILL = HERE.parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from backend_adapters import chrome_session
from pdf_inspection import inspect_pdf

EXPECTED = {"sigma3": 48, "sigma5": 80, "coherent": 8}
LEGACY = {
    "audit_figure_collisions.py": "df28894024a7f0edd493508f0f79882e2c7a09267c4fadce413a2d58f28d1a6a",
    "audit_panel_alignment.py": "914bcc0d3dc8af7802a14d15ef37323603a1d9ec7d113ba1fd15188e08496a71",
    "audit_pdf_text.py": "536c316a1af71731aeb0690563b20706fc9e4012985d128ab6bbffc4f476ba8a",
}
LICENSE_SHA = "1eb85fc97224598dad1852b5d6483bbcf0aa8608790dcc657a5a2a761ae9c8c6"
SHAFT = "node.a.normal-arrow"
HEAD = "arrow.end." + SHAFT
NS = "{http://www.w3.org/2000/svg}"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def legacy_provenance(qa_dir):
    license_file = qa_dir.parents[1] / "licenses" / "Nature-Skills-Apache-2.0.txt"
    hashes = {name: digest(qa_dir / name) for name in LEGACY}
    if hashes != LEGACY or digest(license_file) != LICENSE_SHA:
        raise ValueError("V1 script or license bytes differ from the M3.2.1 audited source snapshot")
    return dict(v1_commit="68f9355f3f0481f71cd97bd5722243f39086e5ab", scripts_sha256=hashes,
                community_upstream_commit="c6ae86c742705fd968b13c79db1a8518a84089d4",
                scripts_license="Apache-2.0", scripts_license_file=license_file.name,
                scripts_license_sha256=LICENSE_SHA, pymupdf_runtime_license="AGPL or commercial")


def source_objects(path, n_atoms):
    root = ET.fromstring(path.read_bytes())
    atoms = [node.get("id") for node in root.iter() if node.get("data-node", "").startswith("atom-")]
    ids = {node.get("id"): node for node in root.iter() if node.get("id")}
    if len(atoms) != n_atoms or len(set(atoms)) != n_atoms or not all(atoms):
        raise ValueError(f"{path.name}: wrong number of individually identified SVG atoms")
    if (root.get("data-mode") != "diagnostic" or any(key not in ids for key in (HEAD, SHAFT)) or
            any(node.tag == NS + "marker" for node in root.iter())):
        raise ValueError(f"{path.name}: expected an explicit-arrow diagnostic SVG")
    return atoms, ["".join(node.itertext()) for node in root.iter(NS + "text")]


# ES3 ExtendScript. Each test edit affects one native PathItem in an external
# copy; restore the point and close the imported document without saving.
PROBE = r"""
(function(file) {
    var old = app.userInteractionLevel, doc = null, lines = [];
    try {
        app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;
        doc = app.open(new File(file));
        lines.push(["document",doc.pathItems.length,doc.textFrames.length].join("|"));
        for (var i=0; i<doc.pathItems.length; ++i) {
            var path = doc.pathItems[i], id = "", item=path;
            while (item && item.typename!="Document" && item.typename!="Application") {
                var name = item.name || "";
                if (/^node\.a\.atom-/.test(name) || name=="node.a.normal-arrow" ||
                        name=="arrow.end.node.a.normal-arrow") { id = name; break; }
                item = item.parent;
            }
            if (!id) continue;
            var moved = false, count=path.pathPoints.length;
            if (count && path.editable && !path.locked && !path.hidden) {
                var before = path.pathPoints[0].anchor;
                path.translate(0.25,0);
                var after = path.pathPoints[0].anchor;
                path.translate(-0.25,0);
                var restored = path.pathPoints[0].anchor;
                moved = Math.abs(after[0]-before[0]-0.25)<0.002 &&
                        Math.abs(after[1]-before[1])<0.002 &&
                        Math.abs(restored[0]-before[0])<0.002 && Math.abs(restored[1]-before[1])<0.002;
            }
            lines.push(["path",encodeURIComponent(id),count,path.closed,path.stroked,path.filled,
                        path.editable,moved].join("|"));
        }
        for (var j=0; j<doc.textFrames.length; ++j) {
            var frame=doc.textFrames[j];
            lines.push(["text",encodeURIComponent(frame.contents),frame.editable].join("|"));
        }
    } finally {
        try { if (doc) doc.close(SaveOptions.DONOTSAVECHANGES); }
        finally { app.userInteractionLevel=old; }
    }
    return lines.join("\n");
})(FILE_ARGUMENT)
"""


def inspect_editor(app, copy, atom_ids, svg_text, work):
    raw = str(app.DoJavaScript(PROBE.replace("FILE_ARGUMENT", json.dumps(copy.as_posix()))))
    (work / f"{copy.stem}-illustrator.log").write_text(raw + "\n", encoding="utf-8")
    paths, texts = {}, []
    all_paths, all_frames = None, None
    for line in raw.splitlines():
        kind, *fields = line.split("|")
        if kind == "document":
            all_paths, all_frames = map(int, fields)
        elif kind == "path":
            name, points, closed, stroked, filled, editable, moved = fields
            paths.setdefault(unquote(name), []).append(dict(points=int(points), closed=closed == "true",
                             stroked=stroked == "true", filled=filled == "true",
                             editable=editable == "true", edit_and_restore=moved == "true"))
        elif kind == "text":
            texts.append(dict(text=unquote(fields[0]), editable=fields[1] == "true"))
    def is_native_closed(records):
        return len(records) == 1 and all(records[0][k] for k in ("closed", "filled", "editable", "edit_and_restore")) and records[0]["points"] >= 3
    good = [key for key in atom_ids if is_native_closed(paths.get(key, []))]
    shaft, head = paths.get(SHAFT, []), paths.get(HEAD, [])
    normal = (len(shaft) == 1 and shaft[0]["points"] >= 2 and shaft[0]["stroked"] and
              shaft[0]["editable"] and shaft[0]["edit_and_restore"] and is_native_closed(head))
    normalize = lambda value: " ".join(value.split())
    expected = Counter(normalize(x) for x in svg_text)
    actual = Counter(normalize(row["text"]) for row in texts if row["editable"])
    missing = list((expected - actual).elements())
    passed = len(good) == len(atom_ids) and normal and bool(expected) and not missing
    return dict(passed=passed, total_path_items=all_paths, total_text_frames=all_frames,
                source_atoms=len(atom_ids), editable_atom_paths=len(good), atom_ids_failed=sorted(set(atom_ids)-set(good)),
                normal_shaft=shaft, explicit_arrowhead=head, editable_text_frames=sum(row["editable"] for row in texts),
                missing_source_text=missing, text_frames=texts)


# The V2 diagnostic contains a full-panel painted page and a diagnostic
# outline. Both are real rendered objects in the same Chrome frame.
PANEL = r"""() => {
  const root=document.querySelector('svg'), panels=[...root.querySelectorAll('g[data-panel]')];
  if(panels.length!==1) throw Error('Expected one diagnostic panel');
  const g=panels[0], panelId=g.getAttribute('data-panel'), page=g.querySelector('[data-node="page"]'),
      outline=document.getElementById('diagnostic.'+panelId).querySelector('rect');
  const box=page.getBoundingClientRect(), other=outline.getBoundingClientRect(), frame=root.getBoundingClientRect();
  if(['x','y','width','height'].some(k=>Math.abs(box[k]-other[k])>0.02)) throw Error('Panel boundaries disagree');
  return {id:g.getAttribute('data-panel'), frame_css_px:[frame.width,frame.height],
      measured_objects:[page.id,outline.parentNode.id+'/rect'],
      panel_css_px:[box.left-frame.left,box.top-frame.top,box.right-frame.left,box.bottom-frame.top]};
}"""


def print_and_measure(page, path, work):
    svg = path.read_bytes().decode("utf-8")
    root = ET.fromstring(svg)
    w, h = root.get("width"), root.get("height")
    if not all(re.fullmatch(r"[\d.]+mm", v or "") for v in (w, h)):
        raise ValueError("Expected physical SVG dimensions in millimetres")
    page.set_content(f"<style>@page{{size:{w} {h};margin:0}}html,body{{margin:0}}svg{{display:block}}</style>"
                     + svg.split("?>", 1)[-1])
    page.evaluate("document.fonts.ready")
    measurement = page.evaluate(PANEL)
    pdf = work / f"{path.stem}.pdf"
    pdf.write_bytes(page.pdf(prefer_css_page_size=True, print_background=True))
    inspected = inspect_pdf(pdf.read_bytes())
    if inspected["status"] != "measured" or len(inspected["pages_mm"]) != 1:
        raise ValueError("PDF page dimensions could not be measured")
    # CSS absolute units use 96 px/in; PDF and V1 use points with origin at
    # lower left. Chrome rounds media box dimensions to its print grid.
    fwidth, fheight = (v * .75 for v in measurement["frame_css_px"])
    left, top, right, bottom = (v * .75 for v in measurement["panel_css_px"])
    manifest = dict(schema_version=1, backend="V2 Chrome rendered full-panel page and diagnostic border",
                    figure=dict(width_pt=fwidth, height_pt=fheight), panels=[
                        dict(id=measurement["id"], bbox_pt=[left, fheight-bottom, right, fheight-top],
                             grid_id="g", row_start=0, row_stop=1, col_start=0, col_stop=1)])
    layout = work / f"{path.stem}-panel.json"
    save(layout, manifest)
    return pdf, layout, dict(measurement=measurement, manifest=manifest, pdf_cropbox_mm=inspected["pages_mm"][0],
                             pdf_text_runs=inspected["text_runs"], pdf_sha256=digest(pdf))


def legacy_check(python, tool, source, logdir):
    proc = subprocess.run([str(python), "-B", "-X", "utf8", str(tool), str(source), "--json"],
                          capture_output=True, encoding="utf-8", errors="strict")
    stem = source.stem + "-" + tool.stem
    (logdir / (stem + ".stderr")).write_text(proc.stderr, encoding="utf-8")
    (logdir / (stem + ".json")).write_text(proc.stdout, encoding="utf-8")
    if not proc.stdout.strip():
        raise RuntimeError(f"{tool.name} produced no report (exit {proc.returncode}); inspect {stem}.stderr")
    report = json.loads(proc.stdout)
    return dict(returncode=proc.returncode, **{key: report[key] for key in (
        "auditable", "minimum_required_pt", "minimum_found_pt", "text_run_count", "below_minimum_count",
        "warnings", "verdict", "summary", "findings", "errors") if key in report})


def run(args):
    import pythoncom
    from win32com.client import dynamic

    qa, work, inputs = (path.resolve() for path in (args.nature_qa, args.verification_dir, args.diagnostics))
    if work == SKILL or SKILL in work.parents:
        raise ValueError("Keep working PDFs and logs outside the skill")
    provenance = legacy_provenance(qa)
    deps = json.loads(subprocess.check_output([str(args.qa_python), "-B", "-c",
        "import platform,importlib.metadata as m,json; d=m.distribution('PyMuPDF'); "
        "print(json.dumps([platform.python_version(),d.version,d.metadata['License']]))"], text=True))
    sources = {name: source_objects(inputs / (name + ".svg"), count) for name, count in EXPECTED.items()}
    work.mkdir(parents=True, exist_ok=True)
    copies = {name: Path(shutil.copyfile(inputs / f"{name}.svg", work / f"{name}.svg")) for name in sources}
    results = {}
    processes = subprocess.check_output(["tasklist", "/FO", "CSV", "/NH", "/FI",
                                         "IMAGENAME eq Illustrator.exe"])
    app_was_running = b'"illustrator.exe"' in processes.lower()
    try:
        active = pythoncom.GetActiveObject("Illustrator.Application")
    except pythoncom.com_error as exc:
        if exc.hresult != -2147221021:  # MK_E_UNAVAILABLE (not running in ROT)
            raise
        active = None
    app = dynamic.Dispatch(active.QueryInterface(pythoncom.IID_IDispatch) if active else "Illustrator.Application")
    ai_version = str(app.Version)
    try:
        for name, copy in copies.items():
            results[name] = dict(svg_sha256=digest(copy), illustrator=inspect_editor(app, copy, *sources[name], work))
    finally:
        # This harness closes only the documents it opened. A newly launched app
        # can exit if it still has no documents; preserve pre-existing sessions.
        if not active and not app_was_running and app.Documents.Count == 0:
            app.Quit()
    with chrome_session() as (page, chrome):
        for name, copy in copies.items():
            pdf, layout, measured = print_and_measure(page, copy, work)
            checks = {tool: legacy_check(args.qa_python, qa / tool,
                      layout if tool == "audit_panel_alignment.py" else pdf, work) for tool in LEGACY}
            results[name].update(printed=measured, legacy_qa=checks)
    for name, copy in copies.items():
        if digest(copy) != results[name]["svg_sha256"] or digest(inputs / copy.name) != digest(copy):
            raise ValueError("Source or disposable Illustrator copy changed during verification")
    return dict(scope="Three synthetic, single-panel diagnostic SVGs, explicit paths, native text. "
                "Panel alignment has zero cross-panel comparisons.", tools=dict(illustrator=ai_version,
                chrome=chrome, pywin32=version("pywin32"), pypdf=version("pypdf"),
                driver_python=platform.python_version(), legacy_python=deps[0],
                pymupdf=deps[1], pymupdf_declared_license=deps[2]), legacy=provenance,
                evidence_note="The raw PDF hashes identify this execution. Browser PDF metadata can vary on rerun.",
                results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnostics", type=Path, default=HERE / "diagnostics")
    parser.add_argument("--nature-qa", type=Path, required=True)
    parser.add_argument("--qa-python", type=Path, required=True)
    parser.add_argument("--verification-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, default=HERE / "diagnostics" / "editor-qa.json")
    args = parser.parse_args()
    report = run(args)
    save(args.report, report)
    for name, record in report["results"].items():
        print(name, "editable atoms", record["illustrator"]["editable_atom_paths"], "editor",
              record["illustrator"]["passed"], "V1 exit codes",
              {k:v["returncode"] for k,v in record["legacy_qa"].items()})
    sys.exit(int(any(not rec["illustrator"]["passed"] or any(c["returncode"] for c in rec["legacy_qa"].values())
                     for rec in report["results"].values())))
