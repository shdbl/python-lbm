"""Command line entry point for inspecting and verifying bundled sample data."""
from __future__ import annotations

import argparse
import json
import sys

from .data import data_dir, data_file, data_provenance, verify_data


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m python_lbm data")
    sub = parser.add_subparsers(dest="action", required=True)

    p_path = sub.add_parser("path", help="print bundled data directory or one file path")
    p_path.add_argument("name", nargs="?", default=None, help="optional bundled filename")
    p_path.add_argument("--verify", action="store_true", help="verify SHA-256 when selecting a file")

    p_verify = sub.add_parser("verify", help="verify bundled data file sizes and SHA-256 digests")
    p_verify.add_argument("--json", action="store_true", dest="as_json", help="emit JSON report")

    p_info = sub.add_parser("info", help="print bundled data directory and provenance metadata")
    p_info.add_argument("--json", action="store_true", dest="as_json", help="emit JSON report")

    args = parser.parse_args(argv)
    try:
        if args.action == "path":
            target = data_dir() if args.name is None else data_file(args.name, verify_hash=args.verify)
            print(target)
            return 0
        if args.action == "verify":
            files = verify_data()
            if args.as_json:
                print(json.dumps({
                    "data_dir": str(data_dir()),
                    "files": {name: str(path) for name, path in files.items()},
                    "valid": True,
                }, indent=2, ensure_ascii=False))
            else:
                print(f"Verified bundled data in {data_dir()}:")
                for name, path in files.items():
                    print(f"  OK  {name} -> {path}")
            return 0
        if args.action == "info":
            prov = data_provenance()
            payload = {
                "data_dir": str(data_dir()),
                "dataset": prov.get("dataset"),
                "period": prov.get("period"),
                "outputs": prov.get("outputs", []),
            }
            if args.as_json:
                print(json.dumps(payload, indent=2, ensure_ascii=False))
            else:
                print(f"Data directory: {payload['data_dir']}")
                print(f"Dataset:        {payload['dataset']}")
                print(f"Period:         {payload['period']}")
                for item in payload["outputs"]:
                    print(f"  {item['file']} ({item['bytes']} bytes, sha256={item['sha256']})")
            return 0
    except (FileNotFoundError, ValueError, OSError) as exc:
        if getattr(args, "as_json", False):
            print(json.dumps({"valid": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
