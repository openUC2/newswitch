"""optismall's commands, run in ``backend/`` (the just recipes at the repository root do):

    python -m optismall predict [instrument ...] [--check]   # write predictions.yml (or check them)
    python -m optismall check <instrument>                   # the whole loop, with images
    python -m optismall simulate <instrument> [--mode virtual] [--test-pattern] [--fastapi] [...]

With no instrument, ``predict`` takes every instrument of ``backend/instruments`` and the reference
microscope.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from newswitch.logging_setup import console, setup_logging
from newswitch.reference import REFERENCE_INSTRUMENT
from newswitch.settings import BACKEND_DIR

report = console("optismall")


def _every_instrument() -> list[Path]:
    """Every instrument of ``backend/instruments`` (a folder with a description), and the
    reference."""
    found = sorted(path.parent for path in (BACKEND_DIR / "instruments").glob("*/microscope.yml"))
    return [*found, REFERENCE_INSTRUMENT]


def _resolved(named: str) -> Path:
    """An instrument named by its folder's name, or by a path."""
    path = Path(named)
    if not path.exists() and (BACKEND_DIR / "instruments" / named).exists():
        return BACKEND_DIR / "instruments" / named
    return path


def predict(argv: list[str]) -> int:
    """Write (or with ``--check``, check) the predictions of the instruments named."""
    from optismall.predictions import instruments, stale, write

    parser = argparse.ArgumentParser(prog="optismall predict")
    parser.add_argument("instrument", nargs="*", help="folders or descriptions (default: all)")
    parser.add_argument("--check", action="store_true", help="fail if one is missing or stale")
    args = parser.parse_args(argv)
    found = instruments([_resolved(n) for n in args.instrument] or _every_instrument())
    if args.check:
        problems = stale(found)
        for name, lines in problems.items():
            report.error("%s: predictions.yml is stale (just predict %s):", name, name)
            for line in lines[:10]:
                report.error("  %s", line)
        if not problems:
            report.info("%d predictions match their descriptions", len(found))
        return 1 if problems else 0
    for instrument in found:
        report.info("%s -> %s", instrument.name, write(instrument))
    return 0


def simulate(argv: list[str]) -> int:
    """newswitch on a twin (`optismall.simulate`)."""
    from optismall.simulate import Twin, run_agent
    from optismall.twin.parts import MODES

    parser = argparse.ArgumentParser(prog="optismall simulate")
    parser.add_argument("instrument", help="a folder of backend/instruments, or a path")
    parser.add_argument("--mode", choices=MODES, default="everything")
    parser.add_argument(
        "--test-pattern", action="store_true", help="streams send the time, not frames"
    )
    args, rest = parser.parse_known_args(argv)
    named = str(_resolved(args.instrument))
    run_agent(Twin(named, args.mode, args.test_pattern), rest)
    return 0


def main(argv: list[str] | None = None) -> None:
    """Run the command `argv` names."""
    argv = sys.argv[1:] if argv is None else argv
    commands = {"predict": predict, "simulate": simulate}
    if not argv or argv[0] not in (*commands, "check"):
        sys.stderr.write(__doc__ or "")
        sys.exit(2)
    if argv[0] == "check":
        from optismall import check

        check.main(argv[1:])
        return
    if argv[0] == "predict":
        setup_logging(terminal="info")
    sys.exit(commands[argv[0]](argv[1:]))


if __name__ == "__main__":
    main()
