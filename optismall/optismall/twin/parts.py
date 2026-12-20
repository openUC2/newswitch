"""The twin as newswitch takes it: the parts its composition root is handed (`Parts`).

Three ways to run a description on its twin:

- ``everything``: nothing real at all. Its variables move as the twin moves them (`drivers`: at
  the speed each states), its detectors are rendered (`detector`), its board is a virtual bus that
  knows nothing of the board's options; the ``hardware`` section is left aside.
- ``virtual``: the digital twin of a rig. Its drivers run as wired, on a virtual bus built like the
  board (`uc2_bus.VirtualUC2BusConfig.from_board`: its node map, how its axes home), and its
  detectors are rendered: homing and wiring included, nothing real touched.
- ``unwired``: what the ``hardware`` section wires is real, the twin moves the rest; its detectors
  are its cameras, or rendered when it has none (or uc2_cam_py cannot be imported).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from functools import partial
from typing import Any, Literal, get_args

from newswitch.instrument import parts as instrument_parts
from newswitch.instrument.errors import SpecError
from newswitch.instrument.predictions import Predictions
from newswitch.instrument.spec import Instrument
from newswitch.managers.protocols import DetectorManager
from newswitch.managers.protocols.uc2 import UC2BusManager
from newswitch.microscope.parts import Microscope, Parts, bus_config
from newswitch.microscope.parts import build_microscope as build_real
from newswitch.settings import Settings
from newswitch.states.detector import DetectorState
from newswitch.states.uc2 import UC2State

from optismall.predictions import predict
from optismall.twin import drivers
from optismall.twin.detector import SimulatedDetectorManager
from optismall.twin.uc2_bus import VirtualUC2Bus, VirtualUC2BusConfig

logger = logging.getLogger(__name__)

Mode = Literal["everything", "virtual", "unwired"]
MODES: tuple[str, ...] = get_args(Mode)


def _rendered(
    instrument: Instrument,
    detector_state: DetectorState,
    values: Callable[[], Mapping[str, Any]],
    step: Callable[[str, Any], None],
    *,
    predictions: Predictions | None = None,
) -> DetectorManager:
    return SimulatedDetectorManager(
        instrument=instrument,
        detector_state=detector_state,
        detectors=instrument_parts.detectors(instrument),
        values=values,
        step=step,
        predictions=predictions,
    )


def _bare_bus(instrument: Instrument, state: UC2State) -> UC2BusManager:
    board = instrument.hardware.board
    return VirtualUC2Bus(state=state, firmware=None if board is None else board.firmware)


def _board_bus(instrument: Instrument, state: UC2State) -> UC2BusManager:
    board = instrument.hardware.board
    assert board is not None
    config = VirtualUC2BusConfig.from_board(bus_config(instrument.hardware))
    return VirtualUC2Bus(state=state, config=config, firmware=board.firmware)


def _cameras_open(instrument: Instrument) -> bool:
    """Whether `instrument`'s cameras can be opened here: it has some, and uc2_cam_py imports."""
    if not instrument.hardware.cameras:
        return False
    try:
        import newswitch.managers.drivers.uc2.uc2_detector  # noqa: F401
    except ImportError as exc:
        logger.warning(
            "%d camera(s) configured, but uc2_cam_py cannot be imported (%s); rendering from the "
            "optics. Install the extra: uv sync --extra camera",
            len(instrument.hardware.cameras),
            exc,
        )
        return False
    return True


def _follow_mounts(microscope: Microscope) -> None:
    """What the twin renders is on what each sample is mounted on now."""
    detector = microscope.detector
    if isinstance(detector, SimulatedDetectorManager):
        samples = microscope.space_state.samples
        detector.follow_mounts(lambda sample: samples[sample].holder if sample in samples else None)


def twin_parts(
    instrument: Instrument, mode: Mode = "everything", predictions: Predictions | None = None
) -> Parts:
    """What `instrument`'s twin hands newswitch, run as `mode` says.

    `predictions` are what its optics do, where the files that describe it say so (an optikit
    report): its images are rendered from them. Without, they are traced.

    Raises:
        ValueError: `mode` is no way to run a twin.
        SpecError: Run ``unwired``, some detectors have cameras and others none: one manager
            runs them all, and real and rendered ones cannot run together yet.
    """
    if mode not in MODES:
        raise ValueError(f"{mode!r} is no way to run a twin: one of {', '.join(MODES)}")
    if mode == "unwired" and instrument.hardware.cameras:
        mixed = [d for d in instrument.detectors() if d not in instrument.hardware.cameras]
        if mixed:
            raise SpecError(
                f"{instrument.name}: "
                + "; ".join(
                    f"the detector {name} has no camera beside those that do: real and "
                    "simulated detectors cannot run together yet"
                    for name in mixed
                )
            )
    rendered = mode != "unwired" or not _cameras_open(instrument)
    return Parts(
        predictions=predict(instrument) if predictions is None else predictions,
        detector=partial(_rendered, predictions=predictions) if rendered else None,
        bus={"everything": _bare_bus, "virtual": _board_bus, "unwired": None}[mode],
        wired=mode != "everything",
        unwired=drivers.unwired,
        built=_follow_mounts,
    )


def build_microscope(
    settings: Settings,
    instrument: Instrument,
    mode: Mode = "everything",
    predictions: Predictions | None = None,
) -> Microscope:
    """`instrument` built by newswitch, on its twin run as `mode` says (`twin_parts`)."""
    return build_real(settings, instrument, twin_parts(instrument, mode, predictions))
