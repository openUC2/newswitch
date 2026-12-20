"""A microscope optikit designed, as it stands on a table: ``setup.yaml`` beside its report.

The report (`newswitch.instrument.report`) is generated and never edited. What running the
microscope needs beyond it is here, apart by why it is needed::

    spec: newswitch/setup/v0
    report: my-frame.report.yml
    additions:                  # what the report does not say, by its devices
      frame-hat: {nodes: {a: 10, laser: 20, led: 30, galvo: 40}}
      camera: {serial_number: "00F1"}
      frame-xyz/x: {node: 11, homing: {direction: 1}}
      led-488: {node: 20, channel: 0, pwm_max: 1023, max_power: 50 mW}
    overrides:                  # what the report says wrong: only keys it has
      camera: {manufacturer: HikRobot}
    allow_motion: false         # true once steps, directions and limits are checked on the rig
    ui: {catalog: newswitch@10, bloks: {view-camera: {file: view.bsx, default: true}}}

So what belongs back into the design (or optikit's library) can be read off the file. An override is
logged at every start, and one the report has caught up with is said to be needless.

`read_setup` reads both files; `Setup.problems` says what keeps the microscope from being run, and
`load_setup` refuses it then.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Self, TypeVar

import yaml
from pydantic import Field, JsonValue, StrictBool, StrictInt, StrictStr, model_validator

from newswitch.instrument.errors import SpecError
from newswitch.instrument.hardware import Firmware
from newswitch.instrument.options import AxisHoming, Count, NodeId, PositiveInt
from newswitch.instrument.records import Record, read
from newswitch.instrument.report import (
    CameraConnection,
    CanopenConnection,
    Report,
    Travel,
    report_of,
)
from newswitch.instrument.spec import Milliwatts, with_view_files
from newswitch.instrument.ui import UiConfig

logger = logging.getLogger(__name__)

#: The file's name in a microscope's folder.
SETUP_FILE = "setup.yaml"
#: What it states it is, followed by its version.
SPEC = "newswitch/setup/"


# --- what a report lacks, by the kind of device


class CameraAdditions(Record):
    """Which camera it is, and how it is run."""

    serial_number: Annotated[StrictStr, Field(min_length=1)] | None = None
    index: Count | None = None
    """Of those its library finds. It can change when another camera is plugged in."""
    buffer_size: Annotated[StrictInt, Field(ge=2)] | None = None
    store_image_data: StrictBool | None = None
    vendor_options: dict[str, JsonValue] = Field(default_factory=dict)
    """Passed to uc2_cam_py as they are."""

    @model_validator(mode="after")
    def _one_selector(self) -> Self:
        if self.serial_number is not None and self.index is not None:
            raise ValueError("serial_number and index both select the camera, give only one")
        return self


class AxisAdditions(Record):
    """Where a motor is on the CAN bus, and how it homes."""

    node: NodeId | None = None
    sub: Count = 0
    """Which motor of its node, for a board that drives several."""
    homing: AxisHoming = AxisHoming()


class LightSourceAdditions(Record):
    """Where a light source is on the board, and how bright it gets."""

    node: NodeId | None = None
    channel: Count | None = None
    pwm_max: PositiveInt | None = None
    """The PWM value of full power."""
    max_power: Milliwatts | None = None
    """What it gives at `pwm_max`."""


class BoardNodes(Record):
    """The nodes of a board's CAN bus that no device of the report is on, or that an action
    addresses by what they are. One left out is uc2canopen's default, which may be another's here."""

    a: NodeId | None = None
    """The motor of axis A."""
    laser: NodeId | None = None
    led: NodeId | None = None
    """The LED array's."""
    galvo: NodeId | None = None


class BoardAdditions(Record):
    """What is behind a board, and what it and the nodes behind it run."""

    nodes: BoardNodes = BoardNodes()
    firmware: Firmware | None = None


class SetupFile(Record):
    """``setup.yaml``, as it is written."""

    spec: Annotated[str, Field(pattern=f"^{SPEC}v0$")]
    report: StrictStr
    additions: dict[str, dict[str, Any]] = Field(default_factory=dict)
    overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    allow_motion: StrictBool
    """False: every motion command is refused before it reaches the board. Stated, never assumed."""
    ui: UiConfig | None = None


# --- the two, put together


@dataclass(frozen=True)
class Override:
    """A value of the report the setup replaces."""

    key: str
    reported: Any
    stated: Any


@dataclass(frozen=True)
class Setup:
    """A microscope's report as the setup corrects it, and what the setup adds to it.

    Each of `cameras`, `axes`, `light_sources` and `boards` has an entry per such device of the
    report, empty where the setup adds nothing.
    """

    name: str
    folder: Path
    report: Report
    cameras: dict[str, CameraAdditions]
    axes: dict[str, AxisAdditions]
    light_sources: dict[str, LightSourceAdditions]
    boards: dict[str, BoardAdditions]
    allow_motion: bool
    ui: UiConfig | None
    overrides: tuple[Override, ...]

    def design_hash(self) -> str:
        """What a calibration of this microscope is of: a digest of its light paths, sensors, parts
        and devices as corrected, and of what is added to them. Not of what optikit notes beside
        them, of the views, or of whether it may move: those change nothing that is measured."""
        design = {
            "report": self.report.model_dump(
                mode="json", include={"sequences", "detectors", "optics", "devices"}
            ),
            "additions": {
                name: added.model_dump(mode="json", exclude_unset=True)
                for of in (self.cameras, self.axes, self.light_sources, self.boards)
                for name, added in of.items()
            },
        }
        text = json.dumps(design, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest()

    def problems(self) -> list[str]:
        """What keeps it from being run: where the report contradicts itself, and what neither
        file says."""
        return [
            *self.report.problems(),
            *self._board_problems(),
            *self._camera_problems(),
            *self._light_source_problems(),
            *self._axis_problems(),
            *(self._out_of_reach() if self.allow_motion else ()),
        ]

    def warnings(self) -> list[str]:
        """What is worth knowing, and keeps nothing from running."""
        return [
            *(() if self.allow_motion else self._out_of_reach()),
            *self._needless_overrides(),
            *self._what_is_not_applied(),
        ]

    def _on_canopen(self, device: str) -> bool:
        """Whether `device` is an output of a board behind a CAN bus, and so on a node of it."""
        wired = self.report.connection_of(device)
        board = None if wired is None else self.report.connection_of(wired[0])
        return board is not None and isinstance(board[1], CanopenConnection)

    def _board_problems(self) -> Iterator[str]:
        if len(self.boards) > 1:
            yield f"devices: newswitch drives one board, not {', '.join(self.boards)}"

    def _camera_problems(self) -> Iterator[str]:
        for name, added in self.cameras.items():
            wired = self.report.connection_of(name)
            named = (
                wired is not None
                and isinstance(wired[1], CameraConnection)
                and wired[1].selectors.user_defined_name
            )
            if not named and added.serial_number is None and added.index is None:
                yield (
                    f"{name}: nothing says which camera it is: the report has no "
                    f"user_defined_name; state serial_number or index in additions.{name}"
                )

    def _light_source_problems(self) -> Iterator[str]:
        places: dict[tuple[int | None, int], str] = {}
        for name, added in self.light_sources.items():
            needed = {
                "channel": added.channel,
                "pwm_max": added.pwm_max,
                "max_power": added.max_power,
                **({"node": added.node} if self._on_canopen(name) else {}),
            }
            missing = [key for key, value in needed.items() if value is None]
            if missing:
                yield f"{name}: the report does not state it; add {_listed(missing)} in additions.{name}"
            if added.channel is not None:
                other = places.setdefault((added.node, added.channel), name)
                if other != name:
                    yield f"{name}: node {added.node}, channel {added.channel} is {other}'s already"

    def _axis_problems(self) -> Iterator[str]:
        places: dict[tuple[int, int], str] = {}
        for name, added in self.axes.items():
            if added.node is not None:
                other = places.setdefault((added.node, added.sub), name)
                if other != name:
                    yield f"{name}: node {added.node}, sub {added.sub} is {other}'s already"
            elif self._on_canopen(name):
                yield f"{name}: the report does not state it; add node in additions.{name}"
            if self.report.axes()[name].homing_required and added.homing.direction is None:
                yield (
                    f"{name}: it has to be homed, and a wrong direction runs it into its far end; "
                    f"add homing.direction in additions.{name}"
                )

    def _out_of_reach(self) -> Iterator[str]:
        """Each axis that cannot go where the design was exported at."""
        axes = self.report.axes()
        stood: dict[tuple[str, float], None] = {}
        for path in self.report.sequences.values():
            if path.coordinates is not None:
                jacobian = path.coordinates.jacobian
                stood |= dict.fromkeys(zip(jacobian.columns, jacobian.reference.input, strict=True))
        for name, at in stood:
            if name in axes and not _within(axes[name].pos, at):
                travel = axes[name].pos
                yield (
                    f"{name}: the design has it at {at:g} um, outside its {travel.min:g} to "
                    f"{travel.max:g} um: its limits or its zero are wrong"
                )

    def _needless_overrides(self) -> Iterator[str]:
        for override in self.overrides:
            if override.reported == override.stated:
                yield f"overrides.{override.key}: the report says {override.stated!r} itself; remove it"

    def _what_is_not_applied(self) -> Iterator[str]:
        for name, camera in self.report.cameras().items():
            if camera.trigger is not None and camera.trigger.type != "software":
                yield (
                    f"{name}: the report has it triggered by {camera.trigger.type}, which newswitch "
                    "does not set up"
                )


def _within(travel: Travel, at: float) -> bool:
    return travel.min <= at <= travel.max


def _listed(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _overridden(
    data: Mapping[str, Any], changes: Mapping[str, Any], where: str, done: list[Override]
) -> dict[str, Any]:
    """`data` with `changes` in place of what it states, each kept in `done`. Mappings are changed
    key by key, anything else as a whole.

    Raises:
        SpecError: A change is of something `data` does not state.
    """
    changed = dict(data)
    for key, value in changes.items():
        at = f"{where}.{key}" if where else str(key)
        if key not in data:
            raise SpecError(
                f"overrides.{at}: the report does not state it, so there is nothing to override"
                + ("" if where else f" (its devices: {', '.join(data)})")
            )
        if isinstance(value, Mapping) and isinstance(data[key], Mapping):
            changed[key] = _overridden(data[key], value, at, done)
        else:
            changed[key] = value
            done.append(Override(at, data[key], value))
    return changed


A = TypeVar("A", bound=Record)


def _added(devices: Iterable[str], model: type[A], stated: Mapping[str, Any]) -> dict[str, A]:
    """What is added to each of `devices`.

    Raises:
        SpecError: It is not what such a device takes.
    """
    return {name: read(model, stated.get(name, {}), f"additions.{name}") for name in devices}


def _yaml(path: Path) -> Any:  # noqa: ANN401 - whatever the file holds
    if not path.is_file():
        raise SpecError(f"{path} does not exist")
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SpecError(f"{path} is no valid YAML: {exc}") from exc


def read_setup(path: str | Path) -> Setup:
    """The setup at `path` (the file, or the folder it is in) with its report. Whether it can be
    run is not asked: `Setup.problems`.

    Raises:
        SpecError: One of the files is missing or is not what it must be.
    """
    path = Path(path)
    if path.is_dir():
        path = path / SETUP_FILE
    data = _yaml(path)
    if not isinstance(data, dict) or not str(data.get("spec", "")).startswith(SPEC):
        raise SpecError(f"{path} does not say it is a setup ({SPEC}...)")
    try:
        file = read(SetupFile, with_view_files(data, path.parent), "setup")
        reported = _yaml(path.parent / file.report)
        done: list[Override] = []
        if isinstance(reported, dict) and isinstance(reported.get("devices"), dict):
            devices = _overridden(reported["devices"], file.overrides, "", done)
            reported = {**reported, "devices": devices}
        report = report_of(reported, file.report + (" (with the overrides)" if done else ""))
        takes = (report.cameras(), report.axes(), report.light_sources(), report.boards())
        strangers = set(file.additions).difference(*takes)
        if strangers:
            raise SpecError(
                f"additions: {', '.join(sorted(strangers))}: the report has no such camera, axis, "
                f"light source or board (there are: {', '.join(n for of in takes for n in of)})"
            )
        return Setup(
            name=path.parent.resolve().name,
            folder=path.parent.resolve(),
            report=report,
            cameras=_added(report.cameras(), CameraAdditions, file.additions),
            axes=_added(report.axes(), AxisAdditions, file.additions),
            light_sources=_added(report.light_sources(), LightSourceAdditions, file.additions),
            boards=_added(report.boards(), BoardAdditions, file.additions),
            allow_motion=file.allow_motion,
            ui=file.ui,
            overrides=tuple(done),
        )
    except SpecError as exc:
        raise SpecError(f"{path}: {exc}") from exc


def load_setup(path: str | Path) -> Setup:
    """The setup at `path`, ready to be run: its overrides and warnings are logged.

    Raises:
        SpecError: It cannot be read (`read_setup`), or not be run. Every problem is listed.
    """
    setup = read_setup(path)
    problems = setup.problems()
    if problems:
        raise SpecError(f"{setup.folder / SETUP_FILE}: " + "; ".join(problems))
    for override in setup.overrides:
        logger.info(
            "%s: %s is %r, not %r as the report says",
            *(setup.name, override.key, override.stated, override.reported),
        )
    for warning in setup.warnings():
        logger.warning("%s: %s", setup.name, warning)
    return setup
