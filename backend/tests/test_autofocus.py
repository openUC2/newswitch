"""Unit tests for the software autofocus routine against the simulated microscope."""

import numpy as np
import pytest

from newswitch.managers.services.stage import stage_of
from newswitch.microscope.parts import Microscope
from newswitch.routines.autofocus import (
    SCORE_MAX_WIDTH,
    autofocus_sweep,
    compute_focus_metric,
    focus_image,
    past_peak,
    peak_of,
)


def test_compute_focus_metric_prefers_sharp_images() -> None:
    """A sharp checkerboard scores higher than its blurred version."""
    from scipy import ndimage

    rng = np.random.default_rng(42)
    sharp = (rng.random((64, 64)) > 0.5).astype(np.float32) * 255
    blurred = ndimage.gaussian_filter(sharp, sigma=3.0)

    assert compute_focus_metric(sharp) > compute_focus_metric(blurred)
    assert compute_focus_metric(sharp, "intensity_variance") > compute_focus_metric(
        blurred, "intensity_variance"
    )
    with pytest.raises(ValueError):
        compute_focus_metric(sharp, "no_such_metric")


def test_autofocus_sweep_finds_focus_on_simulated_microscope(microscope: Microscope) -> None:
    """The sweep finds the focal plane from a defocused start.

    The reference microscope's description is in focus at z = 0, and defocus blurs its image, so
    the sharpest plane of a sweep around it is that plane. Its first light source is on, so the
    frames carry signal.
    """
    assert microscope.values is not None and microscope.detector is not None
    stage = stage_of(microscope.values, "camera")
    stage.move(z=30.0, is_absolute=True)

    z_positions = [-30.0 + index * 5.0 for index in range(13)]
    best_z, metrics = autofocus_sweep(
        stage, microscope.detector, z_positions, "camera", stop_past_peak=False
    )

    assert len(metrics) == len(z_positions)
    assert abs(best_z) <= 5.0
    # Sharpness falls off on both sides of focus.
    assert metrics[0] < max(metrics) and metrics[-1] < max(metrics)


def test_a_sweep_ends_once_it_is_past_the_sharpest_plane(microscope: Microscope) -> None:
    """From below, past focus and two planes further: the rest of the sweep is not visited, and
    the focus found is the full sweep's."""
    assert microscope.values is not None and microscope.detector is not None
    stage = stage_of(microscope.values, "camera")
    z_positions = [-30.0 + index * 5.0 for index in range(13)]

    best_z, metrics = autofocus_sweep(stage, microscope.detector, z_positions, "camera")

    assert len(metrics) < len(z_positions)
    assert abs(best_z) <= 2.5
    assert stage.state.z == z_positions[len(metrics) - 1]  # the routine moves to best_z after


def test_a_peak_is_clear_before_the_sweep_ends() -> None:
    """Risen to a peak and fallen well below it twice: past. Still rising, fallen once, or a
    peak no sharper than noise on a flat score: not yet."""
    assert past_peak([1.0, 2.0, 6.0, 2.0, 1.5])
    assert not past_peak([1.0, 2.0, 6.0, 2.0])
    assert not past_peak([1.0, 2.0, 6.0, 5.0, 1.5])  # 5 is not halfway down
    assert not past_peak([6.0, 2.0, 1.0, 1.0])  # it never rose: focus may be below
    assert not past_peak([10.0, 10.5, 12.0, 10.1, 10.0])  # 12 is noise on 10


def test_focus_is_fitted_between_the_planes() -> None:
    """A Gaussian's samples give its centre back, between them; at either end, or with no peak
    among the three, the sharpest plane itself."""
    zs = [-10.0, -5.0, 0.0, 5.0, 10.0]
    metrics = [float(np.exp(-((z - 1.7) ** 2) / (2 * 4.0**2))) for z in zs]
    assert peak_of(zs, metrics) == pytest.approx(1.7)
    assert peak_of(zs, [5.0, 4.0, 3.0, 2.0, 1.0]) == -10.0
    assert peak_of(zs, [1.0, 2.0, 3.0, 4.0, 5.0]) == 10.0
    assert -5.0 <= peak_of(zs, [1.0, 3.0, 3.0, 3.0, 1.0]) <= 5.0


def test_a_wide_frame_is_scored_binned() -> None:
    """A full 3072 x 2048 frame is scored as one 1024 x 682 plane: three by three pixels
    averaged; one narrow enough is scored as it is."""
    frame = np.arange(2048 * 3072, dtype=np.float32).reshape(2048, 3072)
    scored = focus_image(frame)
    assert scored.shape == (682, SCORE_MAX_WIDTH)
    assert scored[0, 0] == pytest.approx(frame[:3, :3].mean())
    small = np.ones((64, 64), dtype=np.uint16)
    assert focus_image(small).shape == (64, 64)
    assert focus_image(np.stack([frame, frame])).shape == (682, SCORE_MAX_WIDTH)
