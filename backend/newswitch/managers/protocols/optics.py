"""
Optics Manager Protocol

Defines the protocol for what the optics find, and the light paths they make.
"""

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

from newswitch.managers.protocols.base import Manager
from newswitch.models.light_path import CalibratedLightPath, LightPath, LightPathSnapshot


@runtime_checkable
class OpticsManager(Manager, Protocol):
    """Protocol defining the interface for the manager of what the optics find."""

    def refresh(self) -> None:
        """Publish what the optics find under the current values."""
        ...

    def get_light_path_for_detector(self, detector: str) -> LightPath:
        """The light path of `detector`, as things are now."""
        ...

    def snapshot(self, path: LightPath) -> LightPathSnapshot:
        """`path` as things are now, keyed by what a calibration of it depends on."""
        ...

    def scale_under(
        self, detector: str, values: Mapping[str, Any]
    ) -> tuple[CalibratedLightPath, bool]:
        """Where `detector`'s pixels would be under `values`, and whether that was measured."""
        ...

    def found_focus(self, detector: str, keep: bool = False) -> None:
        """What focuses `detector` is in focus where it is now: defocus counts from there; and after
        the next start too, if told to `keep` it."""
        ...

    def off_design(self, detector: str) -> list[str]:
        """How what was measured of `detector`'s light path differs from its design, in words."""
        ...

    def reference(self, detector: str) -> dict[str, float]:
        """Where its design has each move with the sample's reference point in the middle of what
        `detector` sees, and in focus; nothing, where the design does not say."""
        ...

    def zero_moved(self, name: str, by_um: float) -> None:
        """Where the move `name` is, is `by_um` further than thought, so where it was in focus too."""
        ...

    def depth_of_field_um(self, detector: str) -> float:
        """How deep what `detector` sees sharply is, from its objective's NA."""
        ...
