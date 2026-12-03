"""Check SVG import and native .ai reopen on disposable copies in Adobe Illustrator."""
import argparse
from pathlib import Path

from generate import CASES, save
from illustrator_diagnostic import verify_case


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
