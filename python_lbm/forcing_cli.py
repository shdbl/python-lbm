"""Command line entry point for the steady-forcing conversion API."""
import argparse
import json
import sys

from . import forcing_v1 as forcing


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
        if "--json" in sys.argv:
            print(json.dumps({"valid": False, "errors": [
                {"code": "E_USAGE", "message": message}], "warnings": []}), file=sys.stderr)
            self.exit(2)
        super().error(message)


def main(argv=None):
    parser = _Parser(prog="python -m python_lbm sigma-forcing")
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation in ("inspect", "validate", "convert"):
        cmd = commands.add_parser(operation)
        cmd.add_argument("input")
        cmd.add_argument("--format", "--from", dest="source_format",
                         choices=("auto", "netcdf", "grd"))
        cmd.add_argument("--layout", choices=tuple(forcing.LAYOUTS), default="classic")
        cmd.add_argument("--case", type=int, default=1)
        cmd.add_argument("--units", type=_json_mapping)
        cmd.add_argument("--metadata", type=_json_mapping)
        cmd.add_argument("--sigma-convention", choices=("model_formula", "classic_sig20"),
                         default="model_formula")
        cmd.add_argument("--unit-policy", choices=("strict", "convert"), default="strict")
        cmd.add_argument("--convert-units", action="store_const", dest="unit_policy", const="convert")
        cmd.add_argument("--broadcast-q-2d", action="store_true")
        cmd.add_argument("--regrid", action="store_true")
        cmd.add_argument("--method", default="bilinear")
        cmd.add_argument("--json", action="store_true", dest="as_json")
        if operation == "convert":
            cmd.add_argument("output")
            cmd.add_argument("--to", choices=("grd", "nc", "netcdf"), default="grd")
            cmd.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    opts = {key: getattr(args, key) for key in (
        "layout", "case", "sigma_convention", "unit_policy", "regrid", "method")}
    for key in ("source_format", "units", "metadata"):
        if getattr(args, key) is not None:
            opts[key] = getattr(args, key)
    if args.broadcast_q_2d:
        opts["broadcast_2d"] = {"q": "constant"}
    try:
        if args.operation == "convert":
            report = forcing.convert_forcing(args.input, args.output,
                                             output_format=args.to, dry_run=args.dry_run, **opts)
        elif args.operation == "inspect":
            report = forcing.inspect_forcing(args.input, **opts)
        else:
            report = forcing.validate_forcing(args.input, **opts)
    except forcing.ForcingError as exc:
        if args.as_json:
            print(json.dumps({"valid": False, "errors": [exc.to_dict()],
                              "warnings": exc.warnings}, ensure_ascii=False), file=sys.stderr)
        else:
            print(str(exc), file=sys.stderr)
        if exc.code == "E_USAGE":
            return 2
        return 4 if exc.code in ("E_IO", "E_OUTPUT_EXISTS") else 3
    print(json.dumps(report, indent=None if args.as_json else 2, ensure_ascii=False,
                     allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
