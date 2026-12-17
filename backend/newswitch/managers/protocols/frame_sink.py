"""Where a detector sends the frames it acquires: a `FrameSink`.

A detector only produces: it starts the sink when it streams and hands it every new frame,
from its own thread. Who watches is the entrypoint's business: the websocket live view
(`FrameBroadcaster`, ``main_fastapi.py``) or lovekit streams (`newswitch.infra.streaming.lovekit`,
``app.py``).
"""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class FrameSink(Protocol):
    """Takes the frames detectors acquire."""

    def start_broadcasting(self) -> None:
        """A detector starts streaming: frames follow."""
        ...

    def broadcast_sync(self, detector: str, frame: np.ndarray) -> None:
        """A new frame of `detector`, which the sink keeps as it is: the detector
        does not write to it afterwards. Called from the detector's thread."""
        ...


@runtime_checkable
class NewestOnlySink(Protocol):
    """A sink that keeps only the newest frame per detector and says when it wants one: not while
    the last is still untaken (`LovekitSink`). A detector asks before it copies a frame."""

    def wants(self, detector: str) -> bool:
        """Whether a new frame of `detector` is wanted now."""
        ...


@dataclass(frozen=True)
class RgbaFrame:
    """A frame a detector's driver already scaled and converted for a stream (`RgbaSink`)."""

    rgba: np.ndarray
    """The frame, ``(height, width, 4)`` uint8 RGBA, of even size (which video encoders want)."""
    value_range: tuple[float, float] | None
    """The levels shown as black and as white (`newswitch.managers.drivers.stretch`), in the camera's
    units; None: the whole range of its pixel format (a color frame)."""
    convert_s: float
    """How long the driver took to convert it, in seconds."""
    scale: tuple[float, float] = (1.0, 1.0)
    """How many of the camera's pixels one pixel of it spans, along x (columns) and y (rows): what
    it was scaled down by. Its first pixel starts where the camera's first one does (the cut to
    even size drops the last row or column only)."""


@runtime_checkable
class RgbaSink(Protocol):
    """A sink that also takes frames a detector's driver already scaled and converted to RGBA
    (`LovekitSink`): sent as they are, with no conversion in Python."""

    rgba_width: int
    """How wide such a frame may be: what is sent."""

    def broadcast_rgba(self, detector: str, frame: RgbaFrame) -> None:
        """A new frame of `detector`, ready to send. Called from the detector's thread."""
        ...
