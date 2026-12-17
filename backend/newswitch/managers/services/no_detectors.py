"""The detector manager of a microscope with no detectors (a stage on its own, say): every part of a
microscope is there all the same, empty, and asking it for a detector is asking for none there is."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, NoReturn, Optional

import numpy as np

from newswitch.managers.protocols.detector import DetectorFrame, DetectorSessionInfo
from newswitch.models.devices import AxisWindow, Detector
from newswitch.states.detector import DetectorState

if TYPE_CHECKING:
    from newswitch.managers.protocols.frame_sink import FrameSink


class NoDetectors:
    """A detector manager of none."""

    def __init__(self, detector_state: DetectorState) -> None:
        """No detector, in `detector_state`."""
        self.state = detector_state
        self.state.detectors = []
        self.state.names = []
        self.on_change: Callable[[], None] = lambda: None
        self._closed = False

    @staticmethod
    def _none(name: str) -> NoReturn:
        raise ValueError(f"There is no detector {name!r}: this microscope has none")

    def capture_channels(self, name: str) -> np.ndarray:
        """There is nothing to capture."""
        self._none(name)

    def capture_stack(self, name: str, planes: int) -> Iterator[np.ndarray]:
        """There is nothing to capture."""
        self._none(name)

    def start_stream(self, name: str) -> None:
        """There is nothing to stream."""
        self._none(name)

    def read_stream(self, name: str) -> list[np.ndarray]:
        """There is nothing to read."""
        self._none(name)

    def stop_stream(self, name: str) -> None:
        """There is nothing to stop."""
        self._none(name)

    def capture_image(self, name: str) -> DetectorFrame:
        """There is nothing to capture."""
        self._none(name)

    def activate_detector(self, name: str) -> Detector:
        """There is nothing to activate."""
        self._none(name)

    def deactivate_detector(self, name: str) -> None:
        """There is nothing to deactivate."""
        self._none(name)

    def update_detector(
        self,
        name: str,
        exposure_ms: Optional[float] = None,
        gain: Optional[float] = None,
        frame_rate: Optional[float] = None,
        binning: Optional[int] = None,
        windows: Optional[list[AxisWindow]] = None,
    ) -> Detector:
        """There is nothing to update."""
        self._none(name)

    def plane_under(self, name: str, binning: float | None = None) -> tuple[int, int]:
        """There is no plane."""
        self._none(name)

    def get_detector_state(self, name: str) -> Optional[Detector]:
        """None: there is none."""
        return None

    def get_image_info(self, name: str) -> Optional[DetectorSessionInfo]:
        """None: there is none."""
        return None

    def list_available_detectors(self) -> list[Detector]:
        """None."""
        return []

    def list_active_detectors(self) -> list[Detector]:
        """None."""
        return []

    def acquire_live(self, sink: FrameSink) -> None:
        """Nothing streams: it returns at once."""

    def stop_acquire_live(self) -> None:
        """Nothing streams."""

    def close(self) -> None:
        """Nothing is open."""
        self._closed = True
