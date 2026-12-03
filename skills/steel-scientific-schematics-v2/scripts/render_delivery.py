"""Command line for explicitly selected export backends and reproducible diagnostic audits."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from backend_adapters import capability, ROLES
from engine_comparison import compare_engines
from publication_export import export
from publication_preflight import preflight
from render_qa import measure
from validate_bundle import read_json


def audit(bundle, source, destination, dpi, **options):
    """Publish the complete audit into a new directory only after all required probes finish."""
    if destination.exists():
        raise FileExistsError(f"Audit directory already exists: {destination}")
    with TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp)/"audit"
        stage.mkdir()
        receipts = [export(bundle, source, stage/(backend+".png"), backend=backend, dpi=dpi, **options)
                    for backend in ("chrome","sharp")]
        geometry = measure(bundle, source, **options)
        comparison = compare_engines(bundle, source, dpi=dpi, **options)
        pdf = capability("inkscape")
        if pdf["status"] == "available":
            receipts.append(export(bundle, source, stage/"inkscape.pdf", backend="inkscape", **options))
        result = {"receipts":receipts, "pdf_backend":pdf, "geometry":geometry, "comparison":comparison,
                  "preflight":preflight(bundle, source, stage, receipts, measurement=geometry,
                                        comparison=comparison, **options)}
        (stage/"audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n",
                                       encoding="utf-8", newline="\n")
        stage.rename(destination)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("probe")
    for cmd in ("png","pdf","audit"):
        p = subs.add_parser(cmd)
        for name in ("bundle","svg","destination"):
            p.add_argument(name,type=Path)
        p.add_argument("--mode",choices=("diagnostic","publication"),default="diagnostic")
        p.add_argument("--arrow-mode",choices=("marker","explicit"),default="marker")
        p.add_argument("--asset-root",type=Path)
        p.add_argument("--asset-grants",type=Path)
        if cmd == "png":
            p.add_argument("--backend",choices=("chrome","sharp"),required=True)
            p.add_argument("--pixels",type=int,nargs=2,metavar=("WIDTH","HEIGHT"))
        if cmd != "pdf":
            p.add_argument("--dpi",type=float,default=150 if cmd=="audit" else None)
    args = parser.parse_args()
    if args.command == "probe":
        result = [capability(name) for name in ROLES]
    else:
        bundle = read_json(args.bundle)
        opts = dict(mode=args.mode,arrow_mode=args.arrow_mode,asset_root=args.asset_root,asset_grants=read_json(args.asset_grants) if args.asset_grants else ())
        if args.command == "audit":
            result = audit(bundle,args.svg,args.destination,args.dpi,**opts)["preflight"]
        else:
            if args.destination.suffix.lower() != "." + args.command:
                parser.error("destination extension must match the selected format")
            result = export(bundle,args.svg,args.destination,backend=getattr(args,"backend","inkscape"),
                            dpi=getattr(args,"dpi",None),pixels=getattr(args,"pixels",None),**opts)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
