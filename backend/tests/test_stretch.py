"""How a gray frame is stretched for a live stream (`newswitch.managers.drivers.stretch`)."""

import numpy as np

from newswitch.managers.drivers.stretch import STRETCH_SAMPLE, full_scale, stretch_range


def test_a_dim_frame_is_stretched_between_its_percentiles_not_its_hot_pixel() -> None:
    """A dim 12-bit frame is shown between the 1st and 99.9th percentile of its sample: a single
    hot pixel sets nothing."""
    frame = np.tile(np.arange(100, 200, dtype=np.uint16), (400, 4))  # sampled: 100 x 100
    frame[0, 0] = 4095
    sample = frame[::STRETCH_SAMPLE, ::STRETCH_SAMPLE]
    low, high = stretch_range(sample, frame)
    assert 100 <= low < 110 and 190 < high < 200


def test_a_black_frame_with_a_bright_spot_shows_the_spot() -> None:
    """Nearly all of it one level: up to its brightest pixel, which the sample may miss."""
    frame = np.zeros((64, 64), dtype=np.uint16)
    frame[1, 1] = 900
    assert stretch_range(frame[::STRETCH_SAMPLE, ::STRETCH_SAMPLE], frame) == (0.0, 900.0)


def test_a_flat_frame_shows_as_its_level_of_the_sensors_range() -> None:
    """All of it one level: the whole range of its kind, so saturated is white and dark black."""
    saturated = np.full((8, 8), 4088, dtype=np.uint16)
    assert stretch_range(saturated, saturated) == (0.0, 4095.0)
    assert stretch_range(np.zeros((8, 8), np.uint8), np.zeros((8, 8), np.uint8)) == (0.0, 255.0)
    assert full_scale(np.full((2, 2), 5000, dtype=np.uint16)) == 65535.0
