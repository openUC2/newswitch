"""How a gray frame is stretched to eight bits for a live stream: shared by the stream's own
conversion (`newswitch.infra.streaming.lovekit.stream_rgba`) and a camera driver that converts
natively (`newswitch.managers.drivers.uc2.uc2_detector`, through uc2_cam_py's ``ImgData.to_rgba``).

A gray frame is shown between the 1st and 99.9th percentile of a sparse sample of its pixels: a
uint16 frame shifted down to eight bits shows nothing of a dim sample, and the frame's darkest
and brightest pixel would let a single hot pixel set the scale. Color frames are not stretched.
"""

from __future__ import annotations

import numpy as np

#: Every how many pixels (per axis) of the frame streamed the stretch is sampled.
STRETCH_SAMPLE = 4
#: The percentiles of the sample shown as black and as white.
STRETCH_PERCENTILES = (1.0, 99.9)


def full_scale(data: np.ndarray) -> float:
    """The brightest a frame of this kind can be: 8, 12 or 16 bits, from its type and values (a
    12-bit camera delivers uint16 that stay below 4096)."""
    if data.dtype == np.uint8:
        return 255.0
    brightest = float(data.max()) if data.size else 0.0
    return 4095.0 if brightest <= 4095 else 65535.0


def stretch_range(sample: np.ndarray, data: np.ndarray) -> tuple[float, float]:
    """The levels shown as black and as white: the `STRETCH_PERCENTILES` of `sample`, a sparse
    sample of the gray frame `data`.

    Where nearly all of it is one level (black), up to `data`'s brightest pixel, so a small bright
    spot is seen; where all of it is one level, the sensor's whole range (`full_scale`), so a
    saturated frame is white and a dark one black. Only these two cases read all of `data`.
    """
    low, high = (float(v) for v in np.percentile(sample, STRETCH_PERCENTILES))
    if high <= low:
        high = float(data.max())
    if high <= low:
        low, high = 0.0, full_scale(data)
    return low, high
