"""Independent PDF observations. Objects and glyph runs do not prove SVG editability."""
from io import BytesIO
from math import hypot


def inspect_pdf(data):
    try:
        from pypdf import PdfReader, Transformation, __version__
        from pypdf.generic import ContentStream
    except ImportError:
        return {"status": "requires_measurement", "reason": "pypdf unavailable"}
    reader = PdfReader(BytesIO(data), strict=True)
    report = {"status": "measured", "inspector": {"pypdf": __version__}, "pages_mm": [], "media_mm": [], "fonts": [],
              "images": [], "vector_paints": 0, "text_runs": 0, "limitations": [],
              "editability": "requires_measurement"}
    for page in reader.pages:
        unit = float(page.user_unit)
        for field, box in (("pages_mm", page.cropbox), ("media_mm", page.mediabox)):
            dims = [float(n) * unit * 25.4 / 72 for n in (box.width, box.height)]
            report[field].append(dims[::-1] if page.rotation % 180 else dims)

        def walk(stream, resources, ctm, ancestors):
            if stream is None:
                return
            fonts = resources.get("/Font", {})
            for font_ref in fonts.get_object().values() if fonts else ():
                font = font_ref.get_object()
                for entry in font.get("/DescendantFonts", [font]):
                    face = entry.get_object()
                    desc = face.get("/FontDescriptor")
                    embedded = bool(desc and any(k in desc.get_object() for k in ("/FontFile","/FontFile2","/FontFile3")))
                    record = {"name": str(face.get("/BaseFont", "")), "embedded": embedded}
                    if record not in report["fonts"]:
                        report["fonts"].append(record)
            stack = []
            for args, op in ContentStream(stream, reader).operations:
                if op == b"q":
                    stack.append(ctm)
                elif op == b"Q":
                    ctm = stack.pop()
                elif op == b"cm":
                    ctm = Transformation(tuple(map(float,args))).transform(ctm)
                elif op in (b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"):
                    report["vector_paints"] += 1
                elif op in (b"Tj", b"TJ", b"'", b'"'):
                    report["text_runs"] += 1
                elif op == b"INLINE IMAGE":
                    report["limitations"].append("inline_image_dpi_requires_measurement")
                elif op == b"Do":
                    obj = resources["/XObject"][args[0]]
                    if obj.get("/Subtype") == "/Image":
                        a,b,c,d,_,_ = ctm.ctm
                        widths = [hypot(a,b)*unit, hypot(c,d)*unit]
                        dims = [int(obj["/Width"]), int(obj["/Height"])]
                        dpi = [72*n/size for n,size in zip(dims,widths)] if min(widths)>0 else None
                        report["images"].append({"pixels":dims, "dpi_xy":dpi})
                    elif obj.get("/Subtype") == "/Form":
                        if id(obj) in ancestors:
                            raise ValueError("cyclic PDF form")
                        local = Transformation(tuple(map(float,obj.get("/Matrix", (1,0,0,1,0,0)))))
                        walk(obj, obj.get("/Resources", resources).get_object(), local.transform(ctm), ancestors | {id(obj)})
                    else:
                        report["limitations"].append("external_object_requires_measurement")
        resources = page.get("/Resources", {})
        walk(page.get_contents(), resources.get_object() if resources else {}, Transformation(), set())
    return report
