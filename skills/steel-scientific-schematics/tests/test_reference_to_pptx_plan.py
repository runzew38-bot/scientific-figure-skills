"""Windows PowerShell CLI checks using a synthetic flat-color reference, without Office."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reference_to_pptx.ps1"
POWERSHELL = (
    Path(os.environ.get("WINDIR", r"C:\Windows"))
    / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
)


def write_png(path, width, height):
    def chunk(name, payload):
        return struct.pack(">I", len(payload)) + name + payload + struct.pack(">I", zlib.crc32(name + payload))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + b"\xff\xff\xff" * width
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b"")
    )


@unittest.skipUnless(sys.platform == "win32" and POWERSHELL.is_file(), "Windows PowerShell is required")
class ReferencePptxPlanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="schematic test ")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        write_png(self.folder / "placeholder.png", 800, 450)
        self.plan = {
            "schema_version": 1,
            "reference": "placeholder.png",
            "canvas": {"width_px": 800, "height_px": 450},
            "objects": [
                {
                    "id": "source-node", "type": "rect", "x": 20, "y": 100,
                    "width": 120, "height": 55, "text": "候选 pathway",
                    "style": {"font_family_east_asia": "Microsoft YaHei"},
                    "source": "Synthetic reference, text", "status": "hypothesis",
                },
                {
                    "id": "detail", "type": "raster", "x": 150, "y": 100,
                    "width": 100, "height": 50,
                    "crop_px": {"x": 150, "y": 100, "width": 100, "height": 50},
                    "scale_bar_px": {"x": 190, "y": 122, "width": 32, "height": 14},
                    "source": "Synthetic reference, detail", "status": "uncertain",
                },
            ],
            "connectors": [
                {
                    "id": "association",
                    "from": {"id": "source-node", "side": "right"},
                    "to": {"id": "detail", "side": "left"},
                    "meaning": "Synthetic association", "source": "Synthetic reference, arrow",
                    "status": "hypothesis", "style": {"stroke_width_pt": 1.6, "line_style": "dash"},
                }
            ],
        }

    def validate(self):
        path = self.folder / "candidate plan.json"
        path.write_text(json.dumps(self.plan, ensure_ascii=False), encoding="utf-8")
        # Use the selected executable's built-in modules for this subprocess.
        env = os.environ.copy()
        env["PSModulePath"] = str(POWERSHELL.parent / "Modules")
        return subprocess.run(
            [
                str(POWERSHELL), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                "RemoteSigned", "-File", str(SCRIPT), "-PlanPath", str(path), "-ValidateOnly",
            ],
            capture_output=True, cwd=self.folder, env=env, text=True, errors="replace", timeout=20,
        )

    def assert_rejected(self, message):
        result = self.validate()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(message, result.stderr)

    def test_fractional_line_width_and_relative_image_validate_without_office(self):
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plan_validated", result.stdout)

    def test_numeric_string_line_width_is_rejected(self):
        self.plan["connectors"][0]["style"]["stroke_width_pt"] = "1.6"
        self.assert_rejected("association.stroke_width_pt must be a number")

    def test_scale_bar_outside_crop_is_rejected(self):
        self.plan["objects"][1]["scale_bar_px"]["x"] = 230
        self.assert_rejected("crop does not fully contain the original scale bar")

    def test_distorting_raster_placement_is_rejected(self):
        self.plan["objects"][1]["height"] = 44
        self.assert_rejected("raster placement must preserve the crop aspect ratio")

    def test_connector_with_inexact_target_id_is_rejected(self):
        self.plan["connectors"][0]["to"]["id"] = "Detail"
        self.assert_rejected("needs two valid side anchors")


if __name__ == "__main__":
    unittest.main()
