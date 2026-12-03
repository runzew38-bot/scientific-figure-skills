"""Optional backends. All rendering inputs are standalone SVG from the scientific core."""
import base64
from contextlib import contextmanager
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from render_errors import RenderError


class BackendError(RenderError):
    pass


ROLES = {
    "scientific-svg": ["svg_renderer"],
    "chrome": ["svg_renderer", "browser_measurement", "raster_export"],
    "sharp": ["svg_renderer", "raster_export"],
    "graphviz-wasm": ["layout_engine"],
    "inkscape": ["vector_editor", "pdf_export"],
    "structure-provider": ["scientific_structure_provider"],
    "ase": ["scientific_structure_provider"],
    "pymatgen": ["scientific_structure_provider"],
}
OPERATIONS = {
    "scientific-svg": ("render_svg",),
    "chrome": ("render_pngs", "measure_svg"),
    "sharp": ("render_pngs",),
    "graphviz-wasm": ("layout_dot",),
    "inkscape": ("render_pdf",),
    "structure-provider": (),
    "ase": ("read_structure",),
    "pymatgen": ("read_structure",),
}
CORE_VERSION = "2.0.0-m3.1.1"


def materials_python():
    return executable("Materials Python", "SFD_STRUCTURE_PYTHON", [sys.executable])


def executable(name, env, candidates):
    override = os.environ.get(env)
    for value in ([override] if override else candidates):
        if not value:
            continue
        path = shutil.which(str(value))
        if path:
            return path
        if Path(value).is_file():
            return str(value)
    raise BackendError(f"{name} executable unavailable (set {env})")


def installed_paths(relative):
    return [Path(os.environ[key]) / relative for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
            if key in os.environ]


def inkscape():
    return executable("Inkscape", "SFD_INKSCAPE", ["inkscape.com", "inkscape", *installed_paths("Inkscape/bin/inkscape.com")])


def run(command, *, data=None, env=None):
    try:
        result = subprocess.run(command, input=data, env=env, capture_output=True, check=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", b"") or b""
        raise BackendError(f"{Path(command[0]).name}: {exc}; {detail.decode('utf-8', 'replace')[-800:]}") from exc
    return result.stdout


def run_materials(*arguments):
    """Supply native library search paths only to the selected Windows conda child."""
    binary = materials_python()
    env = os.environ.copy()
    library = Path(binary).parent / "Library" / "bin"
    if os.name == "nt" and library.is_dir():
        env["PATH"] = str(library) + os.pathsep + env.get("PATH", "")
    return run([binary, "-B", *arguments], env=env)


def node_call(action, **inputs):
    node = executable("Node", "SFD_NODE", ["node"])
    worker = Path(__file__).with_name("render_backend.cjs")
    reply = run([node, str(worker)], data=json.dumps(dict(action=action, **inputs)).encode())
    return json.loads(reply)


@contextmanager
def chrome_session():
    try:
        from playwright.sync_api import sync_playwright, Error
    except ImportError as exc:
        raise BackendError("Chrome measurement requires Playwright") from exc
    binary = executable("Chrome", "SFD_CHROME", ["google-chrome", "chrome",
                        *installed_paths("Google/Chrome/Application/chrome.exe"),
                        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"])
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=binary, headless=True)
        except Error as exc:
            raise BackendError(f"Cannot start selected Chrome: {exc}") from exc
        try:
            page = browser.new_page(device_scale_factor=1, service_workers="block")
            page.route("**/*", lambda route: route.abort())
            yield page, {"chrome": browser.version, "playwright": importlib.metadata.version("playwright")}
        finally:
            browser.close()


def open_svg(page, svg, pixels):
    page.set_viewport_size(dict(zip(("width", "height"), pixels)))
    page.goto("data:image/svg+xml;base64," + base64.b64encode(svg).decode("ascii"))
    page.evaluate("document.fonts.ready")
    if page.locator("svg").count() != 1:
        raise BackendError("Chrome did not open a standalone SVG")


def capability(name):
    if name not in ROLES:
        raise BackendError(f"No backend registered as {name!r}")
    roles = ROLES[name]
    descriptor = dict(name=name, roles=roles, operations=list(OPERATIONS[name]))
    versions = {}
    try:
        if name == "scientific-svg":
            versions = {"scene_renderer": CORE_VERSION}
        elif name == "chrome":
            with chrome_session() as (_, versions):
                pass
        elif name in ("sharp", "graphviz-wasm"):
            versions = node_call("probe", backend=name)
        elif name == "inkscape":
            versions = {"inkscape": run([inkscape(), "--version"]).decode().strip()}
        elif name in ("ase", "pymatgen"):
            imports = "import ase.io" if name=="ase" else "from pymatgen.io.vasp import Poscar; from pymatgen.symmetry.analyzer import SpacegroupAnalyzer"
            command = imports + "; from importlib.metadata import version; print(version(" + repr(name) + "))"
            versions = {name:run_materials("-c", command).decode().strip()}
        else:
            raise BackendError("Select the ase or pymatgen provider explicitly")
        if not all(versions.values()):
            raise BackendError("Backend did not report its version")
        return dict(descriptor, status="available", versions=versions)
    except BackendError as exc:
        return dict(descriptor, status="unavailable", versions={}, reason=str(exc))


def invoke(name, operation, **inputs):
    """Invoke an advertised operation. Every successful call identifies the actual runtime."""
    if operation not in OPERATIONS.get(name, ()):
        raise BackendError(f"{name!r} does not provide {operation!r}")
    if operation == "render_svg":
        from scene_renderer import render_svg
        versions, output = {"scene_renderer": CORE_VERSION}, render_svg(**inputs)
    elif operation == "render_pngs":
        versions, output = render_pngs(name, **inputs)
    elif operation == "render_pdf":
        versions, output = render_pdf(**inputs)
    elif operation == "measure_svg":
        from render_qa import measure_svg
        versions, output = measure_svg(**inputs)
    elif operation == "read_structure":
        command = [str(Path(__file__).with_name("structure_adapter.py")),
                   str(inputs.pop("path")), "--backend", name]
        for key, value in inputs.items():
            command.extend(["--"+key.replace("_","-"), str(value)])
        output = json.loads(run_materials(*command))
        versions = {name:output["source"]["adapter_version"]}
    else:
        result = layout_dot(**inputs)
        versions, output = result["versions"], result["layout"]
    return {"backend":name, "operation":operation, "versions":versions, "output":output}


def layout_dot(dot):
    """Return Graphviz's proposed layout in its native JSON coordinate system."""
    return node_call("layout", dot=dot)


def render_pngs(name, svgs, pixels):
    """Render one batch with the explicitly selected backend and report runtime versions."""
    if name == "chrome":
        with chrome_session() as (page, versions):
            rendered = []
            for svg in svgs:
                open_svg(page, svg, pixels)
                rendered.append(page.screenshot(omit_background=True))
            return versions, rendered
    if name == "sharp":
        reply = node_call("png", svgs=[s.decode() for s in svgs])
        return reply["versions"], [base64.b64decode(item, validate=True) for item in reply["pngs"]]
    raise BackendError(f"{name!r} is not a configured PNG backend")


def render_pdf(svg):
    path = inkscape()
    version = run([path, "--version"]).decode().strip()
    with TemporaryDirectory() as tmp:
        source, pdf = Path(tmp) / "input.svg", Path(tmp) / "output.pdf"
        source.write_bytes(svg)
        run([path, str(source), "--export-type=pdf", "--export-filename=" + str(pdf)])
        if not pdf.is_file():
            raise BackendError("Inkscape produced no PDF")
        return {"inkscape": version}, pdf.read_bytes()
