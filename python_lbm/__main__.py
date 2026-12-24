"""Command line entry point for independently runnable workflow stages."""
import argparse
from pathlib import Path
import sys


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "studio":
        from .studio.__main__ import main as studio_main
        studio_main(sys.argv[2:], default_open=True)
        return
    if len(sys.argv) >= 2 and sys.argv[1] in ("sigma-forcing", "forcing-v1"):
        from .forcing_cli import main as forcing_main
        sys.exit(forcing_main(sys.argv[2:]))
    if len(sys.argv) >= 2 and sys.argv[1] == "basic-state":
        from .basic_cli import main as basic_main
        sys.exit(basic_main(sys.argv[2:]))
    if len(sys.argv) >= 2 and sys.argv[1] == "native":
        from .native_cli import main as native_main
        native_main(sys.argv[2:])
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "data":
        from .data_cli import main as data_main
        sys.exit(data_main(sys.argv[2:]))
    if len(sys.argv) >= 2 and sys.argv[1] in ("inspect", "validate", "status"):
        import json
        from .research import experiment_status, inspect_experiment
        command = sys.argv[1]
        parser = argparse.ArgumentParser(prog=f"python-lbm {command}")
        parser.add_argument("config", type=Path)
        if command != "status":
            parser.add_argument("--stage", default="run",
                                choices=("basic", "forcing", "integrate", "postprocess", "redistribute", "run"))
        args = parser.parse_args(sys.argv[2:])
        try:
            report = (experiment_status(args.config) if command == "status" else
                      inspect_experiment(args.config, args.stage, validate=command == "validate"))
        except (ValueError, OSError, NotImplementedError, RuntimeError) as exc:
            parser.error(str(exc))
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("basic", "forcing", "integrate", "postprocess", "redistribute", "run", "native"))
    parser.add_argument("config", type=Path)
    parser.add_argument("--resume", action="store_true",
                        help="resume an interrupted run or reuse verified completed stages")
    args = parser.parse_args()
    from .config import ConfigError
    from .experiment import run_experiment
    try:
        run_experiment(args.config, args.stage, command=sys.argv, resume=args.resume)
    except ConfigError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
