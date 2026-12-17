"""The microscope newswitch runs: everything its description says it has, built once.

Data and functions, no object with behaviour. `build_microscope` builds the states and managers of an
instrument (a `Microscope` record), from what its ``hardware`` section wires and what its
predictions say the optics do (``predictions.yml``). What a variable is reached through is what its
actuator's driver is; what has none is held where it is set, as a part turned by hand.

newswitch simulates nothing. A digital twin (optismall, ``just simulate``) hands in what it
pretends to be instead (`Parts`): its drivers, its detectors, its UC2 bus, its predictions.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Optional

import newswitch.drivers.uc2.actuators  # noqa: F401 - makes the uc2.* drivers available
from newswitch import models, protocols, states
from newswitch.calibration.manager import CalibrationManager
from newswitch.calibration.states import CalibrationState
from newswitch.calibration.store import CalibrationStore
from newswitch.drivers.base import Driver, Report, Unwired, build_driver
from newswitch.drivers.held import held
from newswitch.drivers.uc2.boards import UC2Boards
from newswitch.drivers.uc2.canopen_bus import UC2CanBus, UC2CanBusConfig
from newswitch.drivers.uc2.rest_bus import UC2RestBus, UC2RestBusConfig
from newswitch.instrument import parts as instrument_parts
from newswitch.instrument.errors import SpecError
from newswitch.instrument.hardware import Hardware
from newswitch.instrument.predictions import Predictions, load_predictions
from newswitch.instrument.roles import Roles
from newswitch.instrument.spec import Drive, Instrument
from newswitch.models.devices import Detector
from newswitch.protocols import DetectorManager
from newswitch.protocols.io import IOManager
from newswitch.protocols.uc2 import UC2BusManager
from newswitch.services.acquisition import AcquisitionManager
from newswitch.services.cache.local_cache import LocalCacheConfig, LocalCacheManager
from newswitch.services.expanse import ExpanseManager
from newswitch.services.hooks.manager import PythonHookManager
from newswitch.services.hooks.software_autofocus import software_autofocus_hook
from newswitch.services.io import LocalFileConfig, LocalFileIOManager
from newswitch.services.metadata import MetadataManager
from newswitch.services.no_detectors import NoDetectors
from newswitch.services.optics import OpticsManager
from newswitch.services.space import SpaceManager
from newswitch.services.values import Values
from newswitch.settings import Settings
from newswitch.states.autofocus import AutofocusState
from newswitch.states.detector import DetectorState
from newswitch.states.io import IOState
from newswitch.states.optics import OpticsState
from newswitch.states.space import SpaceState
from newswitch.states.uc2 import UC2State
from newswitch.states.values import MoveState, SourceState, SwapState, TuneState
from newswitch.sys_config import load_sys_config

logger = logging.getLogger(__name__)

#: What a variable of this name on a detector is, to its detector's manager: what to set, and where
#: the detector says what it applied.
_DETECTOR_TUNES: dict[str, tuple[str, Callable[[Detector], Any]]] = {
    "exposure": ("exposure_ms", lambda detector: detector.current_exposure_ms),
    "gain": ("gain", lambda detector: detector.current_gain),
    "binning": ("binning", lambda detector: detector.binning()),
    "frame_rate": ("frame_rate", lambda detector: detector.current_frame_rate),
}


class DetectorTune:
    """A variable a detector's own manager applies, and says what it became."""

    def __init__(self, manager: DetectorManager, detector: str, tune: str) -> None:
        """The variable `tune` of `detector`, through `manager`."""
        self.manager = manager
        self.detector = detector
        self.argument, self.applied = _DETECTOR_TUNES[tune]

    def start(self, initial: Any) -> Any:  # noqa: ANN401 - whatever the variable holds
        """What the detector made of what it was described to start at."""
        detector = self.manager.get_detector_state(self.detector)
        applied = None if detector is None else self.applied(detector)
        return initial if applied is None else applied

    def set(self, value: Any, report: Any, task: Any = None) -> None:  # noqa: ANN401
        """Apply it, and report what the detector made of it."""
        detector = self.manager.update_detector(self.detector, **{self.argument: value})
        report(self.applied(detector))

    @classmethod
    def set_together(
        cls,
        targets: Iterable[tuple[Driver, Any, Report]],
        task: Any = None,  # noqa: ANN401
    ) -> None:
        """One after the other: a detector applies each at once."""
        for driver, value, report in targets:
            driver.set(value, report, task)


#: What a twin builds a detector manager from: the instrument, the detectors' state, and the values
#: and how to step one (asked only once it runs).
DetectorFactory = Callable[
    [Instrument, DetectorState, Callable[[], Mapping[str, Any]], Callable[[str, Any], None]],
    DetectorManager,
]


@dataclass(frozen=True)
class Parts:
    """What a run is handed instead of what its description wires: a digital twin's (optismall).

    Whatever is not handed is built from the description: real drivers, cameras and boards, and
    the predictions beside it.
    """

    predictions: Predictions | None = None
    """What the optics do; None: the description's ``predictions.yml``."""
    detector: DetectorFactory | None = None
    """The detectors and probes; None: the cameras ``hardware.cameras`` wires."""
    bus: Callable[[Instrument, UC2State], UC2BusManager] | None = None
    """The UC2 bus of the board; None: the REST or CANopen link the board states."""
    wired: bool = True
    """Whether the variables are driven by what ``hardware.actuators`` wires; False: none is, and
    each is driven by `unwired`."""
    unwired: Unwired | None = None
    """What drives a variable nothing wires; None: it is held where it is set."""
    built: Callable[[Microscope], None] | None = field(default=None, compare=False)
    """Told the microscope once it is built (a twin's detectors follow its mounts)."""


def _driver_config(cls: type, options: Mapping[str, Any], where: str) -> Any:  # noqa: ANN401
    """The driver's config from what the description states.

    Raises:
        SpecError: An option is not one the driver has.
    """
    try:
        return cls(**options)
    except TypeError as exc:
        raise SpecError(f"hardware: {where}: {exc}") from exc


def bus_options(hardware: Hardware) -> dict[str, Any]:
    """What the bus of the board is built with: its options, and what its actuators say of it."""
    board = hardware.board
    assert board is not None
    options = dict(board.options)
    for actuator in hardware.actuators.values():
        if actuator.driver == "uc2.stepper" and {"axis", "steps_per_um"} <= set(actuator.options):
            axis = str(actuator.options["axis"]).lower()
            options[f"steps_per_um_{axis}"] = actuator.options["steps_per_um"]
        if actuator.driver == "uc2.turret" and "positions" in actuator.options:
            positions = actuator.options["positions"]
            if board.transport == "canopen":
                options["objective_slot_positions_steps"] = [
                    positions[s] for s in sorted(positions)
                ]
    return options


def build_uc2_bus(
    instrument: Instrument, uc2_state: UC2State, parts: Parts | None = None
) -> UC2BusManager:
    """The bus of the board: the one `parts` hand in, else REST or CANopen, as it says. Each is
    told the firmware the description names, which is no option of its link."""
    if parts is not None and parts.bus is not None:
        return parts.bus(instrument, uc2_state)
    board = instrument.hardware.board
    assert board is not None
    logger.info("UC2 transport: %s", board.transport)
    options = bus_options(instrument.hardware)
    where = f"boards.{board.name}"
    if board.transport == "rest":
        options["serialport"] = board.resolved_port()
        config = _driver_config(UC2RestBusConfig, options, where)
        return UC2RestBus(state=uc2_state, config=config, firmware=board.firmware)
    options["port"] = board.resolved_port()
    config = _driver_config(UC2CanBusConfig, options, where)
    return UC2CanBus(state=uc2_state, config=config, firmware=board.firmware)


def build_uc2_boards(
    instrument: Instrument, uc2_state: UC2State, parts: Parts | None = None
) -> UC2Boards:
    """The board the description has, by its name (`build_uc2_bus`); none, when it has none."""
    board = instrument.hardware.board
    buses = {} if board is None else {board.name: build_uc2_bus(instrument, uc2_state, parts)}
    return UC2Boards(buses, uc2_state)


def build_detector_manager(
    settings: Settings,
    instrument: Instrument,
    detector_state: DetectorState,
    values: Any,  # noqa: ANN401 - what is built after it, and asked only once it runs
    step: Any,  # noqa: ANN401 - likewise
    parts: Parts | None = None,
) -> DetectorManager:
    """The detectors `parts` hand in, else real cameras through uc2_cam_py, as the description wires
    them; with no detector, a manager of none.

    A wired camera without uc2_cam_py (the extra "camera"), or one that cannot be opened, is an
    error: startup fails. ``camera_debug_window`` of ``sys_config.yaml`` opens uc2_cam_py's debug
    window per camera; it is read only when cameras are opened.
    """
    if parts is not None and parts.detector is not None:
        return parts.detector(instrument, detector_state, values, step)
    found = instrument_parts.cameras(instrument)
    if not found:
        return NoDetectors(detector_state)
    cameras, vendor_options = found
    try:
        from newswitch.drivers.uc2.uc2_detector import UC2DetectorManager
    except ImportError as exc:
        raise SpecError(
            f"{len(cameras)} camera(s) are wired, but uc2_cam_py cannot be imported ({exc}). "
            "Install the extra: uv sync --extra camera; or run its twin: just simulate"
        ) from exc
    return UC2DetectorManager(
        detector_state=detector_state,
        cameras=cameras,
        vendor_options=vendor_options,
        recording_dir=settings.camera_recording_dir,
        debug_window=load_sys_config().camera_debug_window,
    )


def build_drivers(
    instrument: Instrument,
    bus: Optional[UC2BusManager],
    detector: Optional[DetectorManager],
    parts: Parts | None = None,
) -> dict[str, Driver]:
    """Which driver reaches each variable; what is in none of them is held, or driven by what
    `parts` hand in for it."""
    wired = parts is None or parts.wired
    drivers: dict[str, Driver] = {}
    for name, variable in instrument.variables.items():
        short = name.split(".", 1)[1]
        if detector is not None and variable.cube in instrument.detectors():
            if short in _DETECTOR_TUNES:
                drivers[name] = DetectorTune(detector, variable.cube, short)
            continue
        actuator = instrument.hardware.actuators.get(variable.actuator or "")
        if not wired or actuator is None:
            continue
        drivers[name] = build_driver(actuator.driver, variable, actuator.options, {"bus": bus})
    return drivers


@dataclass
class Microscope:
    """Everything one microscope built. What it lacks is there all the same, empty: a microscope
    without a board has no `UC2Boards`, one without detectors a manager of none."""

    move_state: MoveState
    swap_state: SwapState
    tune_state: TuneState
    source_state: SourceState
    detector_state: DetectorState
    uc2_state: UC2State
    io_state: IOState
    io: IOManager
    hook_state: states.HookState
    hooks: protocols.HookManager
    expanse_state: states.ExpanseState
    expanse: protocols.ExpanseManager
    calibration_state: CalibrationState
    calibration: protocols.CalibrationManager
    optics_state: OpticsState
    optics: protocols.OpticsManager
    metadata: protocols.MetadataManager
    space_state: SpaceState
    space: SpaceManager
    cache: protocols.CacheManager
    autofocus_state: AutofocusState
    uc2: UC2Boards
    values: Values
    detector: DetectorManager
    acquisition: protocols.AcquisitionManager


def build_microscope(
    settings: Settings, instrument: Instrument, parts: Parts | None = None
) -> Microscope:  # TODO: shis should be actually inside the startup hook and not called by a method of the run, lets class based patterns
    """Build everything `instrument` has.

    Args:
        settings: The app context: folders.
        instrument: What to run.
        parts: What a twin hands in instead of what the description wires; None: all of it real.

    Raises:
        SpecError: The description does not say how to reach something it has to, or its
            predictions are missing or of another design.
    """
    check_wired(instrument, parts)
    predictions = (
        parts.predictions
        if parts is not None and parts.predictions is not None
        else load_predictions(instrument)
    )
    logger.info(
        "Initializing a microscope%s: %s",
        "" if parts is None else " with parts handed in",
        instrument.name,
    )

    move_state, swap_state, tune_state = MoveState(), SwapState(), TuneState()
    source_state = SourceState()
    detector_state = DetectorState()
    uc2_state = UC2State()

    uc2 = build_uc2_boards(instrument, uc2_state, parts)
    # The detectors read the values, which are built after them: asked only once it runs.
    values: Values
    detector = build_detector_manager(
        settings,
        instrument,
        detector_state,
        lambda: values.snapshot(),
        lambda name, value: values.stepped(name, value),
        parts,
    )
    values = Values(
        instrument,
        move_state,
        swap_state,
        tune_state,
        source_state,
        build_drivers(instrument, next(iter(uc2), None), detector, parts),
        unwired=(parts.unwired if parts is not None and parts.unwired is not None else held),
        roles=Roles(instrument, predictions.roles, predictions.table(instrument)),
    )

    io_state = IOState()
    io = LocalFileIOManager(
        state=io_state, config=LocalFileConfig(base_path=str(settings.image_dir))
    )
    calibration_state = CalibrationState()
    calibration = CalibrationManager(
        calibration_state=calibration_state,
        instrument=instrument,
        store=CalibrationStore(settings.calibration_dir, instrument.name),
    )

    optics_state = OpticsState()
    optics = OpticsManager(
        state=optics_state,
        detector_state=detector_state,
        calibration=calibration,
        instrument=instrument,
        values=values.snapshot,
        roles=values.roles,
        predictions=predictions,
    )
    space_state = SpaceState()
    space = SpaceManager(
        state=space_state,
        values=values,
        optics=optics,
        detector_state=detector_state,
        calibration=calibration,
    )

    def refresh() -> None:
        """What the optics find, then where that puts every pixel."""
        optics.refresh()
        space.refresh()

    calibration.on_change = refresh
    values.on_change = refresh
    detector.on_change = refresh
    refresh()

    hook_state = states.HookState()
    hooks = PythonHookManager(
        protocols.HookContext(
            values=values,
            detector_manager=detector,
            io_manager=io,
            optics_manager=optics,
        )
    )
    if (instrument.detectors() or instrument.probes()) and instrument_moves(instrument):
        # The software autofocus sweeps what focuses and reads the detector.
        hooks.register_hook(models.SoftwareAutofocusHook, software_autofocus_hook)

    expanse_state = states.ExpanseState()
    expanse = ExpanseManager(expanse=expanse_state)
    metadata = MetadataManager(space=space, optics=optics, detector_state=detector_state)
    cache = LocalCacheManager(LocalCacheConfig(base_path=str(settings.cache_dir)))

    acquisition = AcquisitionManager(
        expanse_manager=expanse,
        detector_manager=detector,
        metadata_manager=metadata,
        optics_manager=optics,
        cache_manager=cache,
        space=space,
    )

    built = Microscope(
        move_state=move_state,
        swap_state=swap_state,
        tune_state=tune_state,
        source_state=source_state,
        detector_state=detector_state,
        uc2_state=uc2_state,
        io_state=io_state,
        io=io,
        hook_state=hook_state,
        hooks=hooks,
        expanse_state=expanse_state,
        expanse=expanse,
        calibration_state=calibration_state,
        calibration=calibration,
        optics_state=optics_state,
        optics=optics,
        metadata=metadata,
        space_state=space_state,
        space=space,
        cache=cache,
        autofocus_state=AutofocusState(),
        uc2=uc2,
        values=values,
        detector=detector,
        acquisition=acquisition,
    )
    if parts is not None and parts.built is not None:
        parts.built(built)
    return built


def check_wired(instrument: Instrument, parts: Parts | None = None) -> None:
    """Check that what `parts` do not hand in can be reached.

    A detector with no camera has nothing to deliver its images, and no driver reads a probe yet;
    a wire with a real end cannot be armed. A variable no actuator drives is no problem: it is held
    where it is set, as a part turned by hand.

    Raises:
        SpecError: Something is not wired; every one is listed.
    """
    problems: list[str] = []
    detectors = parts is not None and parts.detector is not None
    if not detectors:
        problems += [
            f"the probe {name}: no driver reads a probe yet (its twin does: just simulate)"
            for name in instrument.probes()
        ]
        problems += [
            f"the detector {name} has no camera (hardware.cameras)"
            for name in instrument.detectors()
            if name not in instrument.hardware.cameras
        ]
    if parts is None or (parts.wired and parts.bus is None):
        # A rig really wired this way while the software steps too would move twice per plane.
        problems += [
            f"{drive.source} -> {drive.target}: no driver can arm this wire yet"
            for drive in instrument.drives
            if parts is None or _is_real(instrument, drive)
        ]
    if problems:
        raise SpecError(f"{instrument.name}: {'; '.join(problems)}")


def _is_real(instrument: Instrument, drive: Drive) -> bool:
    """Whether either end of a wire is hardware."""
    target = instrument.variables.get(drive.target)
    return drive.sender[0] in instrument.hardware.cameras or (
        target is not None and target.actuator in instrument.hardware.actuators
    )


def instrument_moves(instrument: Instrument) -> bool:
    """Whether anything on `instrument` moves."""
    return any(variable.verb == "moves" for variable in instrument.variables.values())
