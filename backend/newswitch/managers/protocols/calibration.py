"""What is calibrated of this copy of the microscope, as the runtime reads it.

Implemented by `newswitch.calibration.manager.CalibrationManager`; the runtime never imports
`newswitch.calibration`, only this.
"""

from collections.abc import Callable, Mapping
from typing import Protocol, runtime_checkable

from newswitch.instrument.spec import Mount
from newswitch.managers.protocols.base import Manager
from newswitch.models.light_path import CalibratedLightPath


@runtime_checkable
class CalibrationManager(Manager, Protocol):
    """What was measured of the light paths, the holders and the axes, and keeping it."""

    on_change: Callable[[], None]

    def light_path(self, key: str) -> CalibratedLightPath | None:
        """What was measured of the light path `key` (`LightPathSnapshot.key`), if it was."""
        ...

    def set_calibrated_state(self, calibrated_light_path: CalibratedLightPath) -> None:
        """Keep what was measured of a light path, replacing what was of it."""
        ...

    def mount(self, sample: str, holder: str) -> Mount | None:
        """Where `holder` of `sample` was measured to sit, if it was."""
        ...

    def set_mount(self, sample: str, holder: str, mount: Mount) -> str | None:
        """Keep where `holder` of `sample` was measured to sit; where it was kept, if anywhere."""
        ...

    def zeros(self) -> Mapping[str, float]:
        """Where on its axis the motor of each move was measured to count from."""
        ...

    def set_axes(self, measured: Mapping[str, tuple[float, float]]) -> None:
        """Keep where the motor of each move was measured to count from, against where its design
        takes it to: the first and the second."""
        ...

    def focus(
        self, detector: str, light: str | None, swaps: Mapping[str, int]
    ) -> Mapping[str, float] | None:
        """Where what focuses `detector` was when it was last in focus in `light`, the swaps as
        `swaps`; None: it was not."""
        ...

    def set_focus(
        self, detector: str, light: str | None, swaps: Mapping[str, int], at_um: Mapping[str, float]
    ) -> None:
        """Keep where what focuses `detector` is in focus in `light`, the swaps as `swaps`."""
        ...
