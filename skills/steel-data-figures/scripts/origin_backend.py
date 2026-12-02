"""Read-only diagnostics for the pinned optional Origin backend.

No Origin connection is made here. The current pilot has demo-watermarked
exports, so production rendering is deliberately unavailable in this version.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

PINNED_COMMIT = "d93cd319c789d078da55acd75d120209b9288c83"
REQUIRED_DISTRIBUTIONS = {"originpro": "1.1.15", "OriginExt": "1.2.5", "numpy": "1.26.4"}


def find_config(explicit: str | Path | None = None) -> Path:
    """Explicit config, environment override, then installed global shared config."""
    chosen = explicit or os.environ.get("HSS_ORIGIN_BACKEND_CONFIG")
    if chosen:
        path = Path(chosen).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Origin backend config is missing: {path}")
        return path
    for root in (Path.home()/".agents/skills/hss-shared", Path.home()/".codex/skills/hss-shared"):
        path = root/"origin-backend.json"
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError("No optional Origin backend config was found; use --config.")


def verify_runtime(config: dict) -> dict:
    """Verify every frozen source file and required notices without importing it."""
    if config.get("pinned_commit") != PINNED_COMMIT:
        raise ValueError("Unsupported Origin runtime commit; independent revalidation required.")
    root = Path(config["runtime_root"]).resolve()
    manifest_path = Path(config["runtime_manifest"]).resolve()
    expected = config.get("runtime_manifest_sha256")
    if not expected or hashlib.sha256(manifest_path.read_bytes()).hexdigest() != expected:
        raise ValueError("Runtime manifest hash mismatch.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if manifest.get("commit") != PINNED_COMMIT or not manifest.get("files"):
        raise ValueError("Runtime manifest is empty or from another commit.")
    errors = []
    for relative, digest in manifest["files"].items():
        path = (root/relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Runtime manifest contains a path outside the pinned root.")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            errors.append(relative)
    for required in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "runtime/src/origin_sciplot/origin_backend/session.py"):
        if required not in manifest["files"]:
            errors.append(required)
    if errors:
        raise ValueError("Pinned runtime drift/missing files: " + ", ".join(errors[:10]))
    return {"runtime_files_verified": len(manifest["files"]), "pinned_commit": PINNED_COMMIT}


def probe(config_path: str | Path | None = None, *, timeout: float = 15) -> dict:
    """Check paths, hashes and package metadata. Never import/connect Origin COM."""
    result = {"backend": "Origin/EditaPlot", "production_ready": False, "com_connection_attempted": False}
    try:
        path = find_config(config_path)
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        result["config"] = str(path)
        result.update(verify_runtime(config))
        python = Path(config["python"]).resolve()
        if not python.is_file():
            raise FileNotFoundError(f"Dedicated Python is missing: {python}")
        code = "import json,sys,importlib.metadata as m; print(json.dumps({'python':sys.executable,'versions':{n:m.version(n) for n in ['originpro','OriginExt','numpy']}}))"
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        completed = subprocess.run([str(python), "-I", "-c", code], capture_output=True, text=True,
                                   timeout=timeout, env=env,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if completed.returncode:
            raise RuntimeError("Dedicated package probe failed: " + completed.stderr[-1200:])
        packages = json.loads(completed.stdout)
        result.update(packages)
        if packages["versions"] != REQUIRED_DISTRIBUTIONS:
            raise ValueError("Dedicated package versions differ from the validated pins.")
        result.update(runtime_ready=True, status="disabled", enabled=bool(config.get("enabled")),
                      license_status=config.get("license_status", "unverified"),
                      last_smoke=config.get("last_smoke", {}),
                      blockers=["Current local Origin export has visible demo watermarks.",
                                "This adapter version provides diagnostics only; production render is unavailable."])
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        result.update(runtime_ready=False, status="unavailable", error_type=type(exc).__name__, error=str(exc))
    return result


def render(*args, **kwargs):
    """Fail clearly before reading input or starting COM; no silent fallback."""
    raise RuntimeError("Origin production rendering is disabled: the verified local pilot has demo-watermarked exports. Use the existing Matplotlib backend. Recheck an independently valid Origin license and revalidate this adapter before enabling a future render implementation.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["probe", "render"])
    parser.add_argument("--config", type=Path)
    args = parser.parse_args(argv)
    if args.action == "render":
        try:
            render()
        except RuntimeError as exc:
            print(json.dumps({"status": "disabled", "production_ready": False, "error": str(exc)}, ensure_ascii=False))
            return 2
    report = probe(args.config)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("runtime_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
