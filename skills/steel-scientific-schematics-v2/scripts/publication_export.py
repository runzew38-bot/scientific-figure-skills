"""Export canonical editable SVG, with separate, hash-bound technical receipts."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import math
from pathlib import Path
import struct
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET
import zlib

from backend_adapters import BackendError, invoke
from pdf_inspection import inspect_pdf
from scene_renderer import render_svg
from svg_document import SVG


ET.register_namespace("", SVG)
PNG = b"\x89PNG\r\n\x1a\n"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical_source(bundle, source, **options):
    data = Path(source).read_bytes()
    if data != render_svg(bundle, **options):
        raise ValueError("SVG differs from the validated rendering of this bundle and mode")
    return data


def positive(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("expected positive finite dimension") from exc
    if not number.is_finite() or number <= 0:
        raise ValueError("expected positive finite dimension")
    return number


def nearest(number):
    return int(number.to_integral_value(rounding=ROUND_HALF_UP))


def raster_plan(canvas, dpi=None, pixels=None):
    """Nearest integer, positive ties up. Pixel targets imply isotropic density."""
    w, h = (positive(canvas[key]) for key in ("width_mm", "height_mm"))
    inch = Decimal("25.4")
    if pixels is not None:
        if len(pixels) != 2 or any(type(x) is not int or x < 1 for x in pixels):
            raise ValueError("pixel target must be two positive integers")
        # Intersect both rounding intervals before choosing a common density.
        limits = [((Decimal(n)-Decimal(".5"))*inch/mm, (Decimal(n)+Decimal(".5"))*inch/mm)
                  for n, mm in zip(pixels, (w, h))]
        lo, hi = max(t[0] for t in limits), min(t[1] for t in limits)
        if lo >= hi:
            raise ValueError("target aspect ratio conflicts with the figure canvas")
        if dpi is None:
            dpi = (lo + hi) / 2
    density = positive(96 if dpi is None else dpi)
    size = [nearest(mm*density/inch) for mm in (w, h)]
    ppm = nearest(density / Decimal(".0254"))
    if min(size) < 1 or max(size) > 32767 or math.prod(size) > 64_000_000 or not 1 <= ppm <= 0xffffffff:
        raise ValueError("unsupported raster dimensions or PNG density")
    if pixels is not None and list(pixels) != size:
        raise ValueError("explicit DPI conflicts with pixel target")
    return dict(pixels=size, dpi=float(density), ppm=ppm, rounding="nearest_half_up",
                width_mm=float(w), height_mm=float(h))


def sized_svg(data, size):
    root = ET.fromstring(data)
    for key, value in zip(("width", "height"), size):
        root.set(key, str(value) + "px")
    return ET.tostring(root, encoding="utf-8")


def png_chunks(data):
    if not data.startswith(PNG):
        raise ValueError("invalid PNG signature")
    pos = len(PNG)
    while pos+12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + length + 12
        if end > len(data):
            raise ValueError("truncated PNG")
        payload = data[pos+8:end-4]
        if zlib.crc32(kind + payload) != struct.unpack_from(">I", data, end-4)[0]:
            raise ValueError("PNG chunk checksum mismatch")
        yield kind, payload, data[pos:end]
        pos = end
        if kind == b"IEND":
            if length or pos != len(data):
                raise ValueError("invalid PNG end")
            return
    raise ValueError("missing PNG end")


def png_info(data):
    chunks = list(png_chunks(data))
    if chunks[0][0] != b"IHDR" or len(chunks[0][1]) != 13 or not any(k == b"IDAT" for k, _, _ in chunks):
        raise ValueError("missing PNG header or pixels")
    density = [p for k, p, _ in chunks if k == b"pHYs"]
    if any(len(p) != 9 for p in density):
        raise ValueError("invalid PNG density record")
    phys = [struct.unpack(">IIB", p) for p in density]
    pixels = list(struct.unpack(">II", chunks[0][1][:8]))
    return {"pixels": pixels, "density_ppm": list(phys[0][:2]) if len(phys)==1 and phys[0][2]==1 else None}


def stamp_density(data, ppm):
    payload = struct.pack(">IIB", ppm, ppm, 1)
    chunk = b"pHYs" + payload
    record = struct.pack(">I", 9) + chunk + struct.pack(">I", zlib.crc32(chunk))
    return PNG + b"".join(raw + (record if k == b"IHDR" else b"")
                         for k, _, raw in png_chunks(data) if k != b"pHYs")


def editable_nodes(svg):
    root = ET.fromstring(svg)
    return [dict(panel_id=panel.get("data-panel"), node_id=n.get("data-node"),
                 fields=n.get("data-editable").split())
            for panel in root.findall(".//*[@data-panel]")
            for n in panel.findall(".//*[@data-editable]") if n.get("data-editable").strip()]


def write_atomic(destination, data):
    with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        staged = Path(handle.name)
        try:
            handle.write(data)
        except BaseException:
            handle.close()
            staged.unlink(missing_ok=True)
            raise
    try:
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)


def export(bundle, source, destination, *, backend, dpi=None, pixels=None, **options):
    """Export one artifact. Existing files survive backend and verification errors."""
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve() or (destination.exists() and destination.samefile(source)):
        raise ValueError("export would overwrite the editable SVG")
    svg = canonical_source(bundle, source, **options)
    canvas = bundle["scene"]["figure_canvas"]
    fmt = destination.suffix.lower().lstrip(".")
    receipt = {"figure_id": bundle["scene"]["figure_id"], "revision": bundle["scene"]["revision"],
               "mode": options.get("mode", "diagnostic"), "path": destination.name,
               "source_sha256": digest(svg), "format": fmt, "backend": backend, **canvas}
    if fmt == "png":
        plan = raster_plan(canvas, dpi, pixels)
        rendered = invoke(backend, "render_pngs", svgs=[sized_svg(svg, plan["pixels"])], pixels=plan["pixels"])
        versions, (png,) = rendered["versions"], rendered["output"]
        data = stamp_density(png, plan["ppm"])
        info = png_info(data)
        if info["pixels"] != plan["pixels"] or info["density_ppm"] != [plan["ppm"]]*2:
            raise BackendError("PNG size or density mismatch")
        receipt.update(plan=plan, inspection=info, editable_objects=[])
    elif fmt == "pdf" and backend == "inkscape":
        if dpi is not None or pixels is not None:
            raise ValueError("PNG sizing options do not apply to PDF")
        rendered = invoke(backend, "render_pdf", svg=svg)
        versions, data = rendered["versions"], rendered["output"]
        info = inspect_pdf(data)
        if info["status"] != "measured" or not page_matches(info, canvas):
            raise BackendError("PDF page size unverified or inconsistent with Figure Canvas")
        receipt.update(inspection=info, editability="requires_measurement")
    else:
        raise BackendError(f"Unsupported export {fmt!r} with {backend!r}")
    receipt.update(versions=versions, sha256=digest(data))
    write_atomic(destination, data)
    return receipt


def page_matches(info, canvas):
    expected = [canvas["width_mm"], canvas["height_mm"]]
    return all(len(info[key]) == 1 and len(info[key][0]) == 2
               and all(abs(a-b) <= .05 for a,b in zip(info[key][0], expected))
               for key in ("pages_mm", "media_mm"))
