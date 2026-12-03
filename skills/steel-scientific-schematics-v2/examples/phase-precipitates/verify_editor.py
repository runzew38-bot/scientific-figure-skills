"""Measure the six archived diagnostics in Illustrator, including a native AI save/reopen."""
import argparse
from pathlib import Path

from generate import save
from illustrator_diagnostic import verify_case


REQUIRED = {
    "sphere": {"envelope", "matrix-context-leader"}, "plate": {"envelope", "matrix-context-leader"},
    "coherent": {"atomic-site", "interface-normal"},
    "semicoherent": {"registry-matrix", "registry-precipitate", "interface-normal"},
    "incoherent": {"registry-matrix", "registry-precipitate", "interface-normal"},
    "misfit-overlay": {"envelope", "dislocation-line", "burgers-vector", "burgers-vector-head"},
}


def verify(diagnostics, work):
    from win32com.client import dynamic
    work.mkdir(parents=True, exist_ok=False)
    app = dynamic.Dispatch("Illustrator.Application")
    views = {key: verify_case(app, diagnostics / (key + ".svg"), work, required_roles=roles)
             for key, roles in REQUIRED.items()}
    return dict(application="Adobe Illustrator", version=str(app.Version), driver="Windows COM / ExtendScript",
                saved_with_pdf_compatibility=True, scientific_review="pending",
                passed=all(r["passed"] for r in views.values()), views=views)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("diagnostics", type=Path)
    parser.add_argument("new_work_dir", type=Path)
    parser.add_argument("new_report", type=Path)
    args = parser.parse_args()
    if args.new_report.exists():
        raise FileExistsError(args.new_report)
    report = verify(args.diagnostics.resolve(), args.new_work_dir.resolve())
    save(args.new_report, report)
    print("Illustrator", report["version"], {k:v["passed"] for k,v in report["views"].items()})
    raise SystemExit(0 if report["passed"] else 1)
