"""M2.2 physical output, independent PDF inspection, and failure isolation."""
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_scene_renderer import PNG, SYNTHETIC
from test_schema_contracts import CASES, FULL, ROOT, fixture
from backend_adapters import BackendError, capability, invoke, render_pngs
from pdf_inspection import inspect_pdf
from publication_export import digest, export, page_matches, png_info, raster_plan, stamp_density
from publication_preflight import preflight
from render_delivery import audit
from render_qa import measure


CANVAS = {"width_mm":93, "height_mm":68}


class RasterTests(unittest.TestCase):
    def test_physical_units_and_rounding(self):
        self.assertEqual(raster_plan(CANVAS,150)["pixels"],[549,402])
        self.assertEqual(raster_plan(dict(width_mm=25.4,height_mm=50.8),10.5)["pixels"],[11,21])
        self.assertEqual(raster_plan(CANVAS,300)["ppm"],11811)

    def test_target_pixels_infer_density(self):
        plan = raster_plan(CANVAS,pixels=[549,402])
        self.assertEqual(raster_plan(CANVAS,plan["dpi"])["pixels"],[549,402])

    def test_aspect_and_density_conflict(self):
        for pixels,dpi in (([10,100],None),([549,402],300),([1.5,1],96),([0,2],96)):
            with self.subTest(pixels=pixels), self.assertRaises(ValueError):
                raster_plan(CANVAS,dpi,pixels)

    def test_nonfinite_or_unrepresentable_size(self):
        for dpi in (0,-1,float("nan"),float("inf"),.001,1e8):
            with self.subTest(dpi=dpi), self.assertRaises(ValueError):
                raster_plan(CANVAS,dpi)

    def test_png_density_round_trip_and_crc(self):
        data = stamp_density(stamp_density(PNG,1000),5906)
        self.assertEqual(png_info(data),{"pixels":[1,1],"density_ppm":[5906,5906]})
        for damaged in (data[:-2],data+b"x",data[:-5]+bytes([data[-5]^1])+data[-4:]):
            with self.assertRaises(ValueError):
                png_info(damaged)

    def test_unavailable_explicit_backend_no_substitution(self):
        with patch.dict(os.environ, {"SFD_INKSCAPE":"nonexistent-sfd-exe-22011"}):
            self.assertEqual(capability("inkscape")["status"],"unavailable")
        self.assertEqual(capability("structure-provider")["roles"],["scientific_structure_provider"])
        with self.assertRaises(BackendError):
            render_pngs("auto",[],[1,1])
        with self.assertRaises(BackendError):
            invoke("sharp","render_pdf",svg=b"")


@FULL
class ArtifactTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bundle = fixture(SYNTHETIC)
        self.src = ROOT/"examples"/SYNTHETIC/"diagnostic.svg"
        self.dest = self.root/"out.png"
        self.dest.write_bytes(b"previous artifact")

    def test_wrong_backend_size_preserves_destination(self):
        with patch("backend_adapters.render_pngs",return_value=({"test":"1"},[PNG])):
            with self.assertRaisesRegex(BackendError,"size"):
                export(self.bundle,self.src,self.dest,backend="sharp")
        self.assertEqual(self.dest.read_bytes(),b"previous artifact")

    def test_bad_source_and_source_alias_rejected(self):
        bad = self.root/"bad.svg"
        bad.write_bytes(self.src.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"differs"):
            export(self.bundle,bad,self.dest,backend="sharp")
        alias = self.root/"alias.png"
        os.link(bad,alias)
        with self.assertRaisesRegex(ValueError,"overwrite"):
            export(self.bundle,bad,alias,backend="sharp")

    def test_core_interface_and_foreign_bundle(self):
        result = invoke("scientific-svg","render_svg",bundle=self.bundle)
        self.assertEqual(result["output"],self.src.read_bytes())
        self.assertIn("render_svg",capability("scientific-svg")["operations"])
        with self.assertRaisesRegex(ValueError,"differs"):
            export(fixture(CASES[0]),self.src,self.dest,backend="chrome")

    def test_missing_pdf_preserves_existing_file(self):
        dest = self.dest.with_suffix(".pdf")
        dest.write_bytes(b"previous")
        with patch.dict(os.environ, {"SFD_INKSCAPE":"nonexistent-sfd-exe-22011"}), self.assertRaises(BackendError):
            export(self.bundle,self.src,dest,backend="inkscape")
        self.assertEqual(dest.read_bytes(),b"previous")

    def test_audit_directory_survives_error(self):
        with self.assertRaises(FileExistsError):
            audit(self.bundle,self.src,self.root,96)
        with patch("render_delivery.measure",side_effect=BackendError("measurement failed")), patch("render_delivery.export"):
            with self.assertRaises(BackendError):
                audit(self.bundle,self.src,self.root/"new",96)
        self.assertEqual(list(self.root.iterdir()),[self.dest])

    def test_browser_missing_returns_requires_measurement(self):
        with patch.dict(os.environ, {"SFD_CHROME":"nonexistent-sfd-exe-22011"}):
            result = measure(self.bundle,self.src)
        self.assertEqual(result["status"],"requires_measurement")
        self.assertEqual(result["text_bounds"]["status"],"requires_measurement")

    def test_archived_evidence_and_frozen_inputs(self):
        for case in (*CASES,SYNTHETIC):
            with self.subTest(case=case):
                directory = ROOT/"examples"/case
                source = directory/"diagnostic.svg"
                bundle = fixture(case)
                original = deepcopy(bundle)
                evidence = json.loads((directory/"export-qa/audit.json").read_bytes())
                receipts = evidence["receipts"]
                report = preflight(bundle,source,directory/"export-qa",receipts,measurement=evidence["geometry"],
                                   comparison=evidence["comparison"])
                self.assertEqual(report,evidence["preflight"])
                self.assertEqual(report["status"],"blocked")
                self.assertIn("human_signoff",report["reasons"])
                for receipt in receipts:
                    data = (directory/"export-qa"/receipt["path"]).read_bytes()
                    self.assertEqual(digest(data),receipt["sha256"])
                    if receipt["format"]=="png":
                        self.assertEqual(png_info(data)["pixels"],receipt["plan"]["pixels"])
                        self.assertEqual(evidence["comparison"]["png_sha256"][receipt["backend"]],digest(data))
                self.assertEqual(bundle,original)

    def test_changed_file_foreign_or_duplicate_receipt_rejected(self):
        source_dir = self.src.parent/"export-qa"
        ev = json.loads((source_dir/"audit.json").read_bytes())
        rec = deepcopy(ev["receipts"][0])
        dest = self.root/rec["path"]
        dest.write_bytes((source_dir/"sharp.png").read_bytes())
        result = preflight(self.bundle,self.src,self.root,[rec,rec,dict(rec,path="../missing.png")],
                           measurement=ev["geometry"],comparison=ev["comparison"])
        self.assertIn("receipt_mismatch:chrome.png",result["reasons"])
        self.assertIn("duplicate_receipt:chrome.png",result["reasons"])
        self.assertIn("missing_or_external_output:../missing.png",result["reasons"])
        dest.write_bytes(b"broken")
        damaged = preflight(self.bundle,self.src,self.root,[rec])
        self.assertIn("unreadable_png:chrome.png",damaged["reasons"])


class PdfTests(unittest.TestCase):
    def test_actual_pdf_content_inspection(self):
        try:
            from pypdf import PdfWriter
            from pypdf.generic import NameObject, DecodedStreamObject, DictionaryObject, NumberObject
        except ImportError:
            self.skipTest("PDF inspection requires optional pypdf")
        writer = PdfWriter()
        page = writer.add_blank_page(width=144,height=72)
        image = DecodedStreamObject()
        image.update({NameObject("/Type"):NameObject("/XObject"), NameObject("/Subtype"):NameObject("/Image"),
                      NameObject("/BitsPerComponent"):NumberObject(8), NameObject("/ColorSpace"):NameObject("/DeviceGray"),
                      NameObject("/Width"):NumberObject(100),NameObject("/Height"):NumberObject(50)})
        image.set_data(bytes(5000))
        font = DictionaryObject({NameObject("/BaseFont"):NameObject("/Helvetica"),
                                 NameObject("/Type"):NameObject("/Font"), NameObject("/Subtype"):NameObject("/Type1")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/XObject"):DictionaryObject({NameObject("/I"):writer._add_object(image)}),
            NameObject("/Font"):DictionaryObject({NameObject("/F"):writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b"0 0 m 8 8 l S q 72 0 0 36 0 0 cm /I Do Q BT /F 10 Tf (A) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        data = BytesIO()
        writer.write(data)
        info = inspect_pdf(data.getvalue())
        self.assertTrue(page_matches(info,dict(width_mm=50.8,height_mm=25.4)))
        self.assertFalse(page_matches(info,dict(width_mm=51,height_mm=25.4)))
        self.assertEqual(info["vector_paints"],1)
        self.assertEqual(info["text_runs"],1)
        self.assertEqual(info["images"][0]["dpi_xy"],[100,100])
        self.assertFalse(info["fonts"][0]["embedded"])
        self.assertEqual(info["editability"],"requires_measurement")
