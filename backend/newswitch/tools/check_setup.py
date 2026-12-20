"""What newswitch makes of a setup: its optikit report, with what ``setup.yaml`` adds and corrects.

    just check-setup frame-fluorescence-hik     # a folder of configs/setups, or a path

It lists the devices and the light paths, what the setup adds because the report lacks it, what it
overrides because the report has it wrong (both belong back into the design, or optikit's library),
how each camera sees the sample, where the stage's motors are taken to count from and what to
calibrate that with (`calibrate_axes`), what newswitch calls each device, and what is missing or
contradicts itself. Nothing is opened and nothing moves. It fails if the setup could not be run.
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Iterator
from pathlib import Path

from newswitch.instrument.errors import SpecError
from newswitch.instrument.from_report import microscope_of, names_in
from newswitch.instrument.options import StepperConfig
from newswitch.instrument.predictions import Predictions
from newswitch.instrument.report import DirectConnection, LightPath
from newswitch.instrument.setup import Setup, read_setup
from newswitch.instrument.spec import Instrument
from newswitch.logging_setup import console, setup_logging
from newswitch.settings import description_path

#: What this tool reports: to stdout, and into the log file.
report = console("check_setup")


def _wired(setup: Setup, device: str, node: int | None) -> str:
    """Where `device` is: its board's output, and the CAN node behind it."""
    found = setup.report.connection_of(device)
    if found is None:
        return "not wired"
    board, connection = found
    if not isinstance(connection, DirectConnection):
        return f"on {board}"
    return f"on {board}, output {connection.selectors.id}, node {'?' if node is None else node}"


def _devices(setup: Setup) -> Iterator[str]:
    for name, camera in setup.report.cameras().items():
        across, down = camera.pixelcount
        added = setup.cameras[name]
        which = (
            f"serial number {added.serial_number}"
            if added.serial_number is not None
            else (
                f"index {added.index}" if added.index is not None else "by its name in the report"
            )
        )
        yield (
            f"{name}: camera, {camera.manufacturer} {camera.name}, {across} x {down} pixels of "
            f"{camera.pixelpitch_um:g} um, {which}, {_wired(setup, name, None)}"
        )
    for name, light in setup.report.light_sources().items():
        source = setup.light_sources[name]
        power = "?" if source.max_power is None else f"{source.max_power:g} mW"
        yield (
            f"{name}: light source, {light.wavelength_nm:g} nm, at most {power} "
            f"(PWM {source.pwm_max or '?'}), {_wired(setup, name, source.node)}"
        )
    for name, axis in setup.report.axes().items():
        motor = setup.axes[name]
        direction = {1: "+", -1: "-", None: "?"}[motor.homing.direction]
        yield (
            f"{name}: axis, {axis.steps_per_um:g} steps/um, {axis.pos.min:g} to {axis.pos.max:g} um "
            f"at {axis.vel.value:g} um/s, homes towards {direction}, "
            f"{_wired(setup, name, motor.node)}"
        )
    for name, board in setup.report.boards().items():
        yield f"{name}: board, {board.manufacturer} {board.name}, {_wired(setup, name, None)}"


def _light_path(path: LightPath) -> str:
    said = (
        f"{path.source.device or path.source.part} ({path.wavelength_um * 1000:g} nm) -> "
        f"{path.ends_on.device or path.ends_on.part}"
    )
    if path.coordinates is None:
        return said
    moved = ", ".join(path.coordinates.jacobian.columns)
    return f"{said}, with how what it sees moves with {moved}"


def _unknown_vendors(setup: Setup) -> Iterator[str]:
    """Cameras of a vendor the installed uc2_cam_py does not open; none, where it is not."""
    try:
        import uc2_cam_py
    except ImportError:
        return
    known = uc2_cam_py.vendors()
    for name, camera in setup.report.cameras().items():
        if camera.manufacturer not in known:
            yield (
                f"{name}: uc2_cam_py knows no vendor {camera.manufacturer!r}, only "
                f"{', '.join(known)}; the camera would be left out"
            )


def _seen(instrument: Instrument, predictions: Predictions) -> Iterator[str]:
    """How each camera sees the sample, in each light that makes it see something."""
    table, start = predictions.table(instrument), instrument.initial_state()
    for one in predictions.configurations:
        answer = table.answer(one.detector, start, light=one.light)
        (xx, xy), (yx, yy) = answer.pixel_to_stage
        wide, high = answer.field_of_view_um
        yield (
            f"{one.detector}, {one.channel}: {math.hypot(xx, yx):.4f} um per pixel, "
            f"{wide:.1f} x {high:.1f} um in view, a step of one pixel is ({xx:+.4f}, {yx:+.4f}) and "
            f"({xy:+.4f}, {yy:+.4f}) um of the stage; sharp over "
            f"{one.focus.depth_of_field_um:.1f} um around z = {one.focus.at_um:.1f} um"
        )


def _stage(setup: Setup, instrument: Instrument, predictions: Predictions) -> Iterator[str]:
    """Where the stage's motors are taken to count from, and where it is with the sample's reference
    point in the middle of the image: what `calibrate_axes` measures the first with."""
    for name, actuator in instrument.hardware.actuators.items():
        if not isinstance(actuator.options, StepperConfig):
            continue
        move = next(v for v in instrument.variables.values() if v.actuator == name)
        said = f"{move.name}: its motor counts from {actuator.options.zero_um:g} um"
        if move.name in predictions.reference:
            said += f", the reference point is in view at {predictions.reference[move.name]:g} um"
        yield said
    followed = {
        path.coordinates.follows
        for path in setup.report.sequences.values()
        if path.coordinates is not None and path.coordinates.follows is not None
    }
    for one in followed:
        x, y, z = one.point_local_mm
        yield f"The reference point is ({x:g}, {y:g}, {z:g}) mm on {one.part}, as that counts"


def _section(title: str, lines: list[str]) -> None:
    report.info("%s", title)
    for line in lines or ["(none)"]:
        report.info("  %s", line)


def check(path: Path) -> int:
    """Report what is made of the setup at `path`; 1 if it could not be run."""
    try:
        setup = read_setup(path)
    except SpecError as exc:
        report.error("%s", exc)
        return 1
    of = setup.report
    report.info("%s: %s (optikit-report %s)", setup.name, of.design.name, of.version)
    _section("Devices:", list(_devices(setup)))
    _section("Light paths:", [_light_path(path) for path in of.sequences.values()])
    added = {
        name: addition
        for name, addition in (
            *(*setup.cameras.items(), *setup.axes.items()),
            *(*setup.light_sources.items(), *setup.boards.items()),
        )
        if addition.model_fields_set
    }
    _section(
        "Added, as the report does not say it:",
        [f"{name}: {', '.join(sorted(one.model_fields_set))}" for name, one in added.items()],
    )
    _section(
        "Overridden, as the report has it wrong:",
        [f"{o.key}: {o.reported!r} -> {o.stated!r}" for o in setup.overrides],
    )
    _section("optikit warns of:", [f"{w.code}: {w.where}" for w in of.warnings])
    report.info("Motion is %s.", "allowed" if setup.allow_motion else "refused (allow_motion)")
    for warning in (*setup.warnings(), *_unknown_vendors(setup)):
        report.warning("warning: %s", warning)
    problems = setup.problems()
    if not problems:
        try:
            made = microscope_of(setup)
            _section("Seen, as the design has it:", list(_seen(*made)))
            _section("The stage, until calibrate_axes:", list(_stage(setup, *made)))
            named = names_in(setup).items()
            _section("Called in newswitch:", [f"{device}: {name}" for device, name in named])
        except SpecError as exc:
            problems = [str(exc)]
    for problem in problems:
        report.error("error: %s", problem)
    report.info("%s", "It cannot be run." if problems else "It is complete.")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> None:
    """``python -m newswitch.tools.check_setup <name>`` (see the module)."""
    parser = argparse.ArgumentParser(
        prog="check_setup", description="What newswitch makes of an optikit report and its setup."
    )
    parser.add_argument("setup", help="a folder of configs/setups, or a path")
    args = parser.parse_args(argv)
    setup_logging()
    sys.exit(check(description_path(args.setup)))


if __name__ == "__main__":
    main()
