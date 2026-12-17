"""Software autofocus routine: sweep Z, score sharpness, move to the best plane.

Port of ImSwitch's AutofocusController core. The metric/sweep core
(`autofocus_sweep`) is a plain function usable from hooks and tests; the
registered `run_autofocus` adds task progress, pause points, and the shared
`AutofocusState`.

As fast as it can be without a stage that sweeps by itself: a frame is scored binned down to
`SCORE_MAX_WIDTH` (a full 3072 x 2048 one took 0.7 s on a Pi 5, binned 50 ms), the sweep ends
once it is clearly past the sharpest plane (`past_peak`), and the focus is fitted between the
planes around it (`peak_of`), so fewer planes find it as well.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from arkitekt import Task
from scipy import ndimage

from newswitch.managers.protocols.detector import DetectorManager
from newswitch.managers.protocols.optics import OpticsManager
from newswitch.managers.services.stage import Stage, stage_of
from newswitch.managers.services.values import Values
from newswitch.routines.common import focus_range, z_sweep
from newswitch.states.autofocus import AutofocusState

#: The Gaussian (px) the Laplacian focus metric is taken over, against pixel noise.
FOCUS_METRIC_SIGMA = 1.0
#: The widest a frame is scored: a wider one is first averaged over squares of a whole factor.
#: What decides focus is the sample's detail over many pixels, not the finest pixel.
SCORE_MAX_WIDTH = 1024
#: How many planes in a row past the sharpest, each less than halfway down from it to the dullest
#: before it, end a sweep.
PAST_PEAK_PLANES = 2
#: How much sharper than the dullest plane before it the sharpest must be to count as a peak, not
#: noise on a flat score.
PEAK_CONTRAST = 1.3


def focus_image(image: np.ndarray, max_width: int = SCORE_MAX_WIDTH) -> np.ndarray:
    """What is scored of an image: one plane (the mean over any leading axes), as float, averaged
    over squares of the least whole factor that makes it at most `max_width` wide."""
    data = np.asarray(image)
    while data.ndim > 2:
        data = data.mean(axis=0, dtype=np.float32)
    factor = max(1, -(-data.shape[1] // max_width))
    if factor == 1:
        return data.astype(np.float32, copy=False)
    height, width = data.shape[0] // factor * factor, data.shape[1] // factor * factor
    data = data[:height, :width]
    # Summed a pixel of each square at a time, in integers where they are: a third of the time of
    # a mean over a reshape.
    whole = data.dtype.kind in "ub" and data.dtype.itemsize <= 2
    total = np.zeros((height // factor, width // factor), np.uint32 if whole else np.float32)
    for row in range(factor):
        for column in range(factor):
            total += data[row::factor, column::factor]
    return total.astype(np.float32) / np.float32(factor * factor)


def compute_focus_metric(image: np.ndarray, metric: str = "laplacian_variance") -> float:
    """Score the sharpness of an image (higher = sharper).

    ``laplacian_variance`` is the variance of the image's Laplacian of Gaussian: the small
    Gaussian (1 px) keeps shot and read noise, which is sharp at every focus, from
    drowning the sample's edges. ``intensity_variance`` is the plain image variance.
    Either of the image as `focus_image` makes it: binned down when wide.
    """
    data = focus_image(image)
    if metric == "laplacian_variance":
        return float(ndimage.gaussian_laplace(data, sigma=FOCUS_METRIC_SIGMA).var())
    if metric == "intensity_variance":
        return float(data.var())
    raise ValueError(f"Unknown focus metric {metric!r}")


def past_peak(metrics: list[float], planes: int = PAST_PEAK_PLANES) -> bool:
    """Whether a sweep scoring `metrics` so far is past its peak: the sharpest plane is
    `PEAK_CONTRAST` times the dullest before it, and the last `planes` after it are all less than
    halfway down from it to that one. A sweep that has not risen yet, or rises still, is not."""
    best = int(np.argmax(metrics))
    if best == 0 or len(metrics) - 1 - best < planes:
        return False
    floor = min(metrics[:best])
    peak = metrics[best]
    if not peak > PEAK_CONTRAST * floor:
        return False
    halfway = floor + (peak - floor) / 2
    return all(value < halfway for value in metrics[-planes:])


def peak_of(z_positions: list[float], metrics: list[float]) -> float:
    """Where focus is: the vertex of a Gaussian through the sharpest plane and its neighbours
    (a parabola through their logarithms, as sharpness falls off about so around focus), within
    them; the sharpest plane itself at either end of the sweep, or where the three make no peak."""
    best = int(np.argmax(metrics))
    if best == 0 or best == len(metrics) - 1:
        return z_positions[best]
    around = slice(best - 1, best + 2)
    zs = np.array(z_positions[around], dtype=float)
    scores = np.array(metrics[around], dtype=float)
    heights = np.log(scores) if (scores > 0).all() else scores
    curve, slope, _ = np.polyfit(zs - zs[1], heights, 2)
    if not curve < 0:
        return z_positions[best]
    return float(np.clip(zs[1] - slope / (2 * curve), zs.min(), zs.max()))


def autofocus_sweep(
    stage: Stage,
    detector: DetectorManager,
    z_positions: list[float],
    detector_name: str | None = None,
    metric: str = "laplacian_variance",
    on_step: Callable[[int, float, float], None] | None = None,
    stop_past_peak: bool = True,
) -> tuple[float, list[float]]:
    """Visit each absolute Z in turn, score sharpness, and return (best_z, metrics).

    The sweep ends early once it is `past_peak` (with `stop_past_peak`): `metrics` are those of
    the planes visited, the first of `z_positions`. `best_z` is `peak_of` them, between planes.

    Plain core shared by the registered routine, the autofocus hook, and
    tests — no task-context calls in here.
    """
    metrics: list[float] = []
    for index, z_position in enumerate(z_positions):
        stage.move(z=z_position, is_absolute=True)
        image = detector.capture_image(detector_name).data
        value = compute_focus_metric(image, metric)
        metrics.append(value)
        if on_step is not None:
            on_step(index, z_position, value)
        if stop_past_peak and past_peak(metrics):
            break
    return peak_of(z_positions[: len(metrics)], metrics), metrics


def _first_camera(detector: DetectorManager, values: Values) -> str:
    """The first camera that is on, when those that are on see one sample.

    Raises:
        ValueError: None is on; or they see several samples, and which to focus is not said.
    """
    now = values.snapshot()
    cameras = [
        d.name
        for d in detector.list_active_detectors()
        if d.delivers_images() and values.instrument.sample_of(d.name, now) is not None
    ]
    if not cameras:
        raise ValueError("No camera is on, and gets light, to focus with")
    seen = sorted({values.instrument.seen_sample(name, now) for name in cameras})
    if len(seen) > 1:
        raise ValueError(f"The cameras on see the samples {seen}: name the detector to focus with")
    return cameras[0]


def run_autofocus(
    values: Values,
    detector: DetectorManager,
    autofocus_state: AutofocusState,
    optics: OpticsManager,
    task: Task,
    z_range: float | None = None,
    steps: int = 11,
    detector_name: str | None = None,
    focus: str | None = None,
    metric: str = "laplacian_variance",
) -> float:
    """Autofocus: sweep Z around the current position and move to the sharpest plane.

    Args:
        z_range: Total sweep range in micrometers, centered on the current Z. By default, from
            how deep the detector's objective sees sharply.
        steps: Number of Z planes to score (>= 3).
        detector_name: The detector to read frames from; by default, the first camera that is on,
            when the cameras that are on see one sample.
        focus: What to focus with, if several things do.
        metric: "laplacian_variance" (default) or "intensity_variance".

    Returns:
        The Z position (micrometers) of best focus; the stage is left there.
    """
    name = detector_name or _first_camera(detector, values)
    stage = stage_of(values, name, focus)
    if stage.z_move is None:
        raise ValueError(f"Nothing here focuses {name}")
    if z_range is None:
        z_range = focus_range(optics.depth_of_field_um(name), steps)
    z_positions = z_sweep(stage.state.z, z_range, steps)

    autofocus_state.running = True
    autofocus_state.metric_name = metric
    autofocus_state.z_positions = []
    autofocus_state.metrics = []

    def on_step(index: int, z_position: float, value: float) -> None:
        task.pausepoint()
        autofocus_state.z_positions.append(z_position)
        autofocus_state.metrics.append(value)
        task.progress(int((index + 1) / steps * 90), f"z={z_position:.2f} metric={value:.1f}")

    try:
        best_z, metrics = autofocus_sweep(
            stage,
            detector,
            z_positions,
            detector_name=name,
            metric=metric,
            on_step=on_step,
        )
        stage.move(z=best_z, is_absolute=True, task=task)
        optics.found_focus(name)
        autofocus_state.best_z = best_z
        autofocus_state.best_metric = max(metrics)
        task.progress(100, f"focused at z={best_z:.2f}")
        return best_z
    finally:
        autofocus_state.running = False
