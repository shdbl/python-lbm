"""Command line entry point for the basic-state NetCDF/xarray I/O API."""
import argparse
import json
import sys

_JSON_MODE = False


def _invalid_json_constant(token):
    raise ValueError(f"non-finite JSON constant {token}")


def _json_mapping(value):
    try:
        result = json.loads(value, parse_constant=_invalid_json_constant)
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError(f"expected a JSON object: {exc}") from exc
    if not isinstance(result, dict):
        raise argparse.ArgumentTypeError("expected a JSON object")
    return result


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        if _JSON_MODE or "--json" in sys.argv:
            print(json.dumps({"valid": False, "errors": [
                {"code": "E_USAGE", "message": message}], "warnings": []}),
                file=sys.stderr)
            self.exit(2)
        super().error(message)


def _parser():
    parser = _Parser(prog="python -m python_lbm basic-state")
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("inspect", "validate", "convert"):
        cmd = commands.add_parser(operation)
        cmd.add_argument("input")
        cmd.add_argument("--source-format", "--format", "--from",
                         dest="source_format", choices=("auto", "netcdf", "gtool"))
        cmd.add_argument("--unit-policy", choices=("strict", "convert"),
                         default="strict")
        cmd.add_argument("--units", type=_json_mapping)
        cmd.add_argument("--metadata", type=_json_mapping)
        cmd.add_argument("--json", action="store_true", dest="as_json")
        if operation in ("inspect", "validate"):
            cmd.add_argument("--sidecar", nargs="?", const=True, default=None)
        if operation == "convert":
            cmd.add_argument("output")
            cmd.add_argument("--to", default="netcdf")
            cmd.add_argument("--dry-run", action="store_true")
            cmd.add_argument("--sidecar", nargs="?", const=True, default=None)
    return parser


def main(argv=None):
    global _JSON_MODE
    arguments = list(sys.argv[1:] if argv is None else argv)
    _JSON_MODE = "--json" in arguments
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        from . import basic_io
        opts = {"unit_policy": args.unit_policy}
        if args.source_format is not None:
            opts["source_format"] = args.source_format
        if args.units is not None:
            opts["units"] = args.units
        if args.metadata is not None:
            opts["metadata"] = args.metadata
        if args.operation == "convert":
            if args.sidecar is not None:
                opts["sidecar"] = args.sidecar
            report = basic_io.convert_basic(
                args.input, args.output, output_format=args.to,
                dry_run=args.dry_run, **opts)
            if report.get("format") == "gtool" and not args.json:
                # Keep the report shape identical to the other operations.
                pass
        elif args.operation == "inspect":
            if args.sidecar is not None:
                opts["sidecar"] = args.sidecar
            report = basic_io.inspect_basic(args.input, **opts)
            if not report.get("valid", True):
                errors = report.get("errors", [])
                if args.as_json:
                    print(json.dumps(report, ensure_ascii=False), file=sys.stderr)
                else:
                    for error in errors:
                        print(f"{error.get('code', 'E_BASIC')}: "
                              f"{error.get('message', '')}", file=sys.stderr)
                return 3
        else:
            if args.sidecar is not None:
                opts["sidecar"] = args.sidecar
            report = basic_io.validate_basic(args.input, **opts)
    except basic_io.BasicStateError as exc:
        if args.as_json:
            print(json.dumps({"valid": False, "errors": [exc.to_dict()],
                              "warnings": exc.warnings}, ensure_ascii=False),
                  file=sys.stderr)
        else:
            print(str(exc), file=sys.stderr)
        if exc.code == "E_USAGE":
            return 2
        return 4 if exc.code in ("E_IO", "E_OUTPUT_EXISTS") else 3
    except TypeError as exc:
        if args.as_json:
            print(json.dumps({"valid": False, "errors": [
                {"code": "E_USAGE", "message": str(exc)}], "warnings": []},
                ensure_ascii=False), file=sys.stderr)
        else:
            print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=None if args.as_json else 2,
                     ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
