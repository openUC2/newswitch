"""Building blocks the routines share: which camera, z sweeps, fields of view, acquisition steps."""

from arkitekt import Task

from newswitch.managers import protocols
from newswitch.managers.services.values import Values
from newswitch.models.devices import Detector
from newswitch.models.frames import Frame

#: How finely a sweep for focus samples what a lens sees sharply.
PLANES_PER_DEPTH_OF_FIELD = 2


def first_camera(detector: protocols.DetectorManager, values: Values) -> str:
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
        raise ValueError("No camera is on, and gets light")
    seen = sorted({values.instrument.seen_sample(name, now) for name in cameras})
    if len(seen) > 1:
        raise ValueError(f"The cameras on see the samples {seen}: name the one that is meant")
    return cameras[0]


def z_sweep(center: float, z_range: float, steps: int) -> list[float]:
    """`steps` (>= 3) planes over `z_range` micrometres, centred on `center`."""
    if steps < 3:
        raise ValueError("a z sweep needs at least 3 planes")
    return [center - z_range / 2 + index * z_range / (steps - 1) for index in range(steps)]


def focus_range(depth_of_field_um: float, steps: int) -> float:
    """How far to sweep to find focus: `steps` planes, half a depth of field apart."""
    return depth_of_field_um / PLANES_PER_DEPTH_OF_FIELD * (steps - 1)


def field_of_view(
    detector: Detector, um_per_px_x: float, um_per_px_y: float
) -> tuple[float, float]:
    """The (width, height) in micrometres a detector sees at a pixel scale, in its windows."""
    height, width = detector.plane()
    return abs(um_per_px_x) * width, abs(um_per_px_y) * height


def acquire_step(
    acquisition_manager: protocols.AcquisitionManager,
    task: Task,
    done: int,
    total: int,
    message: str,
    names: list[str] | None = None,
) -> list[Frame]:
    """One step of a routine: a pause point, the frames, the progress (`done` of `total`)."""
    task.pausepoint()
    frames = acquisition_manager.acquire(names)
    task.progress(int(done / total * 100) if total else 100, message)
    return frames
