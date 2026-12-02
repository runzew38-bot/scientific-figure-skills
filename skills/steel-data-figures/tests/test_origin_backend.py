import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1]/"scripts/origin_backend.py"
spec = importlib.util.spec_from_file_location("origin_backend_under_test", SCRIPT)
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


class OriginBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root/"runtime"
        self.runtime.mkdir()
        files = {}
        for relative in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "runtime/src/origin_sciplot/origin_backend/session.py"):
            file = self.runtime/relative
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(relative, encoding="utf-8")
            files[relative] = hashlib.sha256(file.read_bytes()).hexdigest()
        self.manifest = self.root/"manifest.json"
        self.manifest.write_text(json.dumps({"commit": backend.PINNED_COMMIT, "files": files}), encoding="utf-8")
        self.config = {"pinned_commit": backend.PINNED_COMMIT, "runtime_root": str(self.runtime), "runtime_manifest": str(self.manifest), "runtime_manifest_sha256": hashlib.sha256(self.manifest.read_bytes()).hexdigest(), "python": str(self.root/"python.exe"), "enabled": False, "license_status": "demo_watermark_observed"}
        Path(self.config["python"]).write_bytes(b"fake interpreter; never executed")
        self.path = self.root/"config.json"
        self.path.write_text(json.dumps(self.config), encoding="utf-8")

    def test_frozen_runtime(self):
        self.assertEqual(backend.verify_runtime(self.config)["runtime_files_verified"], 4)

    def test_drift_is_rejected(self):
        (self.runtime/"NOTICE").write_text("changed")
        with self.assertRaisesRegex(ValueError, "drift"):
            backend.verify_runtime(self.config)

    def test_manifest_tampering_is_rejected(self):
        self.manifest.write_text("{}")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            backend.verify_runtime(self.config)

    def test_other_commit_is_rejected(self):
        self.config["pinned_commit"] = "other"
        with self.assertRaisesRegex(ValueError, "commit"):
            backend.verify_runtime(self.config)

    def test_path_escape_is_rejected(self):
        self.manifest.write_text(json.dumps({"commit": backend.PINNED_COMMIT, "files": {"../escape": "abc"}}))
        self.config["runtime_manifest_sha256"] = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "outside"):
            backend.verify_runtime(self.config)

    def test_explicit_config_precedes_environment(self):
        with patch.dict(os.environ, {"HSS_ORIGIN_BACKEND_CONFIG": str(self.root/"missing.json")}):
            self.assertEqual(backend.find_config(self.path), self.path)

    def test_missing_config_diagnostic(self):
        result = backend.probe(self.root/"missing.json")
        self.assertFalse(result["production_ready"])
        self.assertFalse(result["com_connection_attempted"])
        self.assertEqual(result["status"], "unavailable")

    def test_package_probe_never_enables_demo(self):
        import subprocess
        reply = subprocess.CompletedProcess([], 0, json.dumps({"python": self.config["python"], "versions": backend.REQUIRED_DISTRIBUTIONS}), "")
        with patch.object(backend.subprocess, "run", return_value=reply) as mocked:
            result = backend.probe(self.path)
        self.assertTrue(result["runtime_ready"])
        self.assertFalse(result["production_ready"])
        self.assertEqual(result["license_status"], "demo_watermark_observed")
        command = mocked.call_args.args[0]
        self.assertEqual(command[0], self.config["python"])
        self.assertIn("-I", command)
        self.assertNotIn("import originpro", command[-1])
        self.assertLessEqual(mocked.call_args.kwargs["timeout"], 15)

    def test_package_drift_rejected(self):
        import subprocess
        reply = subprocess.CompletedProcess([], 0, json.dumps({"python": self.config["python"], "versions": {"originpro": "other"}}), "")
        with patch.object(backend.subprocess, "run", return_value=reply):
            self.assertEqual(backend.probe(self.path)["status"], "unavailable")

    def test_timeout_is_reported(self):
        import subprocess
        with patch.object(backend.subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 15)):
            self.assertEqual(backend.probe(self.path)["status"], "unavailable")

    def test_render_refuses_before_io_or_com(self):
        with self.assertRaisesRegex(RuntimeError, "demo-watermarked"):
            backend.render(source="does-not-exist.opju")

    def test_enabled_flag_cannot_bypass_disabled_adapter(self):
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            backend.render(enabled=True)


if __name__ == "__main__":
    unittest.main()
