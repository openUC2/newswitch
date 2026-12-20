"""What is calibrated of this copy of the microscope: kept in its store, read by the runtime.

The runtime asks it through `newswitch.managers.protocols.calibration.CalibrationManager` (a light path's
measured matrix, a holder's measured mount, where a motor counts from, where a light path is in
focus); the calibration routines tell it what they measured, and it keeps that in the store, as the
deviation of this copy from its design where there is a design value to deviate from (a holder's
mount).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from newswitch.calibration.models import CalibratedAxis, CalibratedFocus, CalibratedMount
from newswitch.calibration.states import CalibrationState
from newswitch.calibration.store import CalibrationStore, Stored
from newswitch.instrument.spec import Instrument, Mount
from newswitch.models.light_path import CalibratedLightPath

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class CalibrationManager:
    """Keeps what was measured of each light path and holder, in its store when it has one."""

    #: Called once a value of this part has changed.
    on_change: Callable[[], None] = staticmethod(lambda: None)

    def __init__(
        self,
        calibration_state: CalibrationState,
        instrument: Instrument | None = None,
        store: CalibrationStore | None = None,
    ) -> None:
        """What `store` keeps of `instrument`, applied when it is of its design; nothing kept
        without a store (what is calibrated lives as long as the run)."""
        self.state = calibration_state
        self.instrument = instrument
        self.store = store
        self.state.design = "" if instrument is None else instrument.design_hash()
        self.state.store = None if store is None else str(store.path)
        self._load()

    def _load(self) -> None:
        if self.store is None:
            return
        stored = self.store.load()
        if stored is None:
            return
        self.state.stored_design = stored.design
        self.state.saved = stored.saved
        if stored.design != self.state.design:
            self.state.stale = True
            logger.warning(
                "%s: its calibrations are of another design (%s, now %s): none is applied until "
                "they are measured again",
                self.store.path,
                stored.design[:12],
                self.state.design[:12],
            )
            return
        self.state.calibrated_light_paths = list(stored.light_paths)
        self.state.mounts = list(stored.mounts)
        self.state.axes = list(stored.axes)
        self.state.focus = list(stored.focus)
        logger.info(
            "%s: %d light path(s), %d mount(s), %d axis zero(s) and %d focus(es) calibrated, saved %s",
            self.store.path,
            len(stored.light_paths),
            len(stored.mounts),
            len(stored.axes),
            len(stored.focus),
            stored.saved,
        )

    def _persist(self) -> None:
        """Keep what is calibrated now; what was of another design is gone with it."""
        if self.store is None or self.instrument is None:
            return
        saved = _now()
        self.store.save(
            Stored(
                microscope=self.instrument.name,
                design=self.state.design,
                saved=saved,
                light_paths=list(self.state.calibrated_light_paths),
                mounts=list(self.state.mounts),
                axes=list(self.state.axes),
                focus=list(self.state.focus),
            )
        )
        self.state.saved = saved
        self.state.stored_design = self.state.design
        self.state.stale = False

    # --- light paths

    def light_path(self, key: str) -> CalibratedLightPath | None:
        """What was measured of the light path `key`, if it was."""
        return next(
            (known for known in self.state.calibrated_light_paths if known.key == key), None
        )

    def set_calibrated_state(self, calibrated_light_path: CalibratedLightPath) -> None:
        """Set the calibrated state for a light path configuration, replacing an earlier one, and
        keep it."""
        key = calibrated_light_path.key
        self.state.calibrated_light_paths = [
            known for known in self.state.calibrated_light_paths if known.key != key
        ] + [calibrated_light_path]
        self._persist()
        self.on_change()

    # --- mounts

    def _nominal(self, sample: str, holder: str) -> Mount:
        assert self.instrument is not None
        return self.instrument.sample_holder(sample).holders[holder].mount

    def mount(self, sample: str, holder: str) -> Mount | None:
        """Where `holder` of `sample` was measured to sit: its design's mount, off by what was
        measured; None where it was not."""
        found = next(
            (m for m in self.state.mounts if (m.sample, m.holder) == (sample, holder)), None
        )
        if found is None or self.instrument is None:
            return None
        nominal = self._nominal(sample, holder)
        return Mount.of(
            nominal.x + found.offset_x_um / 1000.0,
            nominal.y + found.offset_y_um / 1000.0,
            nominal.rotation + found.rotation_deg,
        )

    def set_mount(self, sample: str, holder: str, mount: Mount) -> str | None:
        """`holder` of `sample` was measured at `mount`: keep how far that is from its design's.
        Where it was kept; None: nowhere."""
        nominal = self._nominal(sample, holder)
        kept = CalibratedMount(
            sample=sample,
            holder=holder,
            offset_x_um=round((mount.x - nominal.x) * 1000.0, 3),
            offset_y_um=round((mount.y - nominal.y) * 1000.0, 3),
            rotation_deg=mount.rotation - nominal.rotation,
            measured=_now(),
        )
        self.state.mounts = [
            m for m in self.state.mounts if (m.sample, m.holder) != (sample, holder)
        ] + [kept]
        self._persist()
        return None if self.store is None else str(self.store.path)

    # --- axes

    def zeros(self) -> dict[str, float]:
        """Where on its axis the motor of each move was measured to count from."""
        return {one.move: one.zero_um for one in self.state.axes}

    def set_axes(self, measured: Mapping[str, tuple[float, float]]) -> None:
        """The motor of each move was measured to count from the first, and its design takes it to
        be the second. Where a move was in focus has another number from now on, as every place."""
        now, before = _now(), self.zeros()
        further = {
            move: zero - before.get(move, stated) for move, (zero, stated) in measured.items()
        }
        self.state.axes = [one for one in self.state.axes if one.move not in measured] + [
            CalibratedAxis(
                move=move,
                zero_um=round(zero, 3),
                shift_um=round(zero - stated, 3),
                measured=now,
            )
            for move, (zero, stated) in measured.items()
        ]
        self.state.focus = [
            CalibratedFocus(
                detector=one.detector,
                light=one.light,
                swaps=dict(one.swaps),
                at_um={
                    move: round(at + further.get(move, 0.0), 3) for move, at in one.at_um.items()
                },
                measured=one.measured,
            )
            for one in self.state.focus
        ]
        self._persist()

    # --- focus

    def focus(
        self, detector: str, light: str | None, swaps: Mapping[str, int]
    ) -> Mapping[str, float] | None:
        """Where what focuses `detector` was when it was last in focus in `light`, the swaps as
        `swaps`; None: it was not."""
        path = (detector, light, dict(swaps))
        return next(
            (
                dict(one.at_um)
                for one in self.state.focus
                if (one.detector, one.light, dict(one.swaps)) == path
            ),
            None,
        )

    def set_focus(
        self, detector: str, light: str | None, swaps: Mapping[str, int], at_um: Mapping[str, float]
    ) -> None:
        """`detector` was found in focus in `light`, the swaps as `swaps`, with what focuses it
        there: keep it, replacing what was found of that light path."""
        path = (detector, light, dict(swaps))
        self.state.focus = [
            one for one in self.state.focus if (one.detector, one.light, dict(one.swaps)) != path
        ] + [
            CalibratedFocus(
                detector=detector,
                light=light,
                swaps=dict(swaps),
                at_um={move: round(at, 3) for move, at in at_um.items()},
                measured=_now(),
            )
        ]
        self._persist()
