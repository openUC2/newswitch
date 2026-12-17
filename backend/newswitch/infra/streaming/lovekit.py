"""The detectors' frames as lovekit streams (arkitekt agent, ``app.py``).

Every detector is a lovekit `VideoStreamInput`, keyed by its cube in the instrument
(lovekit keeps a stream's id by its key over restarts; detectors change with
the description's order), titled by its name. The detectors hand their frames to a `LovekitSink`
from their own threads; it keeps the newest one per detector, and the background hook
`publish_camera_streams` sends what is new, at most `MAX_FPS` per stream, from the event
loop. The declared streams are held in the state `CameraStreams`, which the agent's
bloks show (``<StructureDisplay value="@stream" />``). Each stream declares its pixel axes
(`PIXEL_FORMAT`), and `CameraStreams.placements` says where its frames are on the sample as they go
out (`placement_steps`), so a viewer can mount it in the sample's space (``LovekitVideo``).

A stream is a view, not the data: a frame is scaled down to at most `STREAM_MAX_WIDTH` pixels
wide before it is sent, and a gray one stretched to eight bits from a sparse sample of its pixels
(`newswitch.managers.drivers.stretch`). A full 6 MP frame converted whole took 0.6 s on a Pi, and a
software encoder held to the stream's bitrate turned it to grain; scaled down, it averages the
sensor's noise away. A real camera's driver hands its frames over converted already
(`broadcast_rgba`: uc2_cam_py's ``ImgData.to_rgba``, in C++, a few milliseconds on a Pi); other
detectors hand over raw frames, binned and converted here (`stream_rgba`, a few tens of
milliseconds). Images and acquisitions keep every pixel: they never go through here.

lovekit takes RGBA only (``VideoTrack.send``); LiveKit converts it to the encoder's I420 itself.

Not imported by `newswitch.infra.streaming`: it needs the extra ``agent``
(``arkitekt[rekuest,lovekit]``).
"""

import asyncio
import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial

import numpy as np
from lovekit import AxisInput, AxisType, VideoFormatInput, VideoStreamInput, to_rgba
from lovekit.api.schema import Stream
from lovekit.lovekit import Lovekit

from newswitch.infra.streaming.test_pattern import timestamp_rgba
from newswitch.managers.drivers.stretch import STRETCH_PERCENTILES, STRETCH_SAMPLE, stretch_range
from newswitch.managers.protocols.frame_sink import FrameSink, RgbaFrame
from newswitch.states.space import SpaceState

logger = logging.getLogger(__name__)

#: How often the publisher says how its streams keep up, in seconds.
STATS_INTERVAL_S = 10.0
#: How soon the publisher looks again for a frame when none was new, in seconds.
POLL_INTERVAL_S = 0.005

#: The most frames a stream is sent per second; a detector may acquire faster.
MAX_FPS = 15.0
#: The widest a streamed frame is: wider frames are binned down by a whole factor (3072 -> 1024).
STREAM_MAX_WIDTH = 1024
#: What a stream's encoder may spend, in bits per second: enough for a binned frame at MAX_FPS.
STREAM_BITRATE = 2_500_000
#: The least time between two updates of where the streams' frames are, in seconds: the stage's
#: readings change many times a second, and each update sends the whole ``camera_streams`` state.
PLACEMENT_INTERVAL_S = 0.5
#: How far a stream's frames must move before it is updated, in streamed pixels: less is
#: the stage's readings jittering, not a move anyone sees.
PLACEMENT_TOLERANCE_PX = 0.5
#: How large the test pattern is (``simulate: debug``): the size a stream sends at most, 3:2.
TEST_PATTERN_SIZE = (STREAM_MAX_WIDTH, STREAM_MAX_WIDTH * 2 // 3)


def bin_factor(width: int, max_width: int = STREAM_MAX_WIDTH) -> int:
    """The whole factor `binned` averages a frame `width` pixels wide over."""
    return max(1, -(-width // max_width))


def binned(frame: np.ndarray, max_width: int = STREAM_MAX_WIDTH) -> np.ndarray:
    """`frame` averaged over squares of a whole factor, so it is at most `max_width` wide, and
    of even size (which video encoders want). A frame narrow enough is sent as it is."""
    height, width = frame.shape[:2]
    factor = bin_factor(width, max_width)
    if factor == 1:
        return frame
    rows, cols = height // factor // 2 * 2, width // factor // 2 * 2
    view = frame[: rows * factor, : cols * factor]
    if view.dtype.kind in "ui":
        # Added up in integers, rows then columns, one slice at a time, and divided once: a third
        # of the time of numpy's sum over an axis, a sixth of a float mean. 8-bit frames add up in
        # 16 bits while they fit. A color frame's channels ride along (y, x, c).
        rest = frame.shape[2:]
        fits = view.dtype.itemsize == 1 and factor * factor * 255 < 2**16
        wide = np.uint16 if fits else np.uint32
        by_rows = view.reshape(rows, factor, cols * factor, *rest)
        summed = by_rows[:, 0].astype(wide)
        for k in range(1, factor):
            summed += by_rows[:, k]
        by_cols = summed.reshape(rows, cols, factor, *rest)
        total = by_cols[:, :, 0].copy()
        for k in range(1, factor):
            total += by_cols[:, :, k]
        return total.astype(np.float32) * np.float32(1.0 / (factor * factor))
    shape = (rows, factor, cols, factor, *frame.shape[2:])
    return view.reshape(shape).mean(axis=(1, 3), dtype=np.float32)


def stream_rgba(frame: np.ndarray, max_width: int = STREAM_MAX_WIDTH) -> np.ndarray:
    """A frame as the RGBA bytes a video track takes, binned down to the stream's size.

    A gray image is stretched between the levels `stretch_range` finds in a sparse sample of its
    pixels (a uint16 frame shifted down to eight bits shows nothing of a dim sample); a color one
    is binned and handed to lovekit's `to_rgba`."""
    data = binned(np.asarray(frame), max_width)
    if data.ndim != 2:
        return to_rgba(np.asarray(data, dtype=np.uint8) if data.dtype != np.uint8 else data)
    low, high = stretch_range(data[::STRETCH_SAMPLE, ::STRETCH_SAMPLE], data)
    scale = 255.0 / (high - low) if high > low else 0.0
    eight = np.clip((data - low) * scale, 0, 255).astype(np.uint8)
    rgba = np.empty((*eight.shape, 4), dtype=np.uint8)
    rgba[..., :3] = eight[..., None]
    rgba[..., 3] = 255
    return rgba


#: Where a streamed frame's pixels are, as its stream declares it: rows, columns and colors. With
#: two SPACE axes a viewer can place the frames (Orkestrator's ``LovekitVideo``); they are left
#: uncalibrated, one step a pixel, as each stream's `placement_steps` take them.
PIXEL_FORMAT = VideoFormatInput(
    axes=(
        AxisInput(name="y", type=AxisType.SPACE),
        AxisInput(name="x", type=AxisType.SPACE),
        AxisInput(name="c", type=AxisType.CHANNEL),
    )
)


@dataclass
class PlacementStep:
    """A mikro-style transformation step, as a viewer's mount takes it (``transform``)."""

    kind: str
    affine: list[list[float]]
    """One row per output axis: a coefficient per input axis, then the offset."""


def placement_steps(
    to_sample: Sequence[Sequence[float]], scale: tuple[float, float]
) -> list[PlacementStep]:
    """Where a streamed frame's pixels are on the sample: one AFFINE step from its pixel axes
    (`PIXEL_FORMAT`: y, then x) onto the sample's x, y and z, in micrometres.

    `to_sample` is the camera's placement (`DetectorPlacement.to_sample`: column, row and plane of
    the camera's own pixels to sample micrometres, a pixel's index at its middle); `scale` is how
    many camera pixels one streamed pixel spans, along x and y. A viewer draws streamed pixel
    (row, column) from its corner, which is camera pixel (row·sy − ½, column·sx − ½) by index.
    """
    sx, sy = scale
    rows = []
    for row in to_sample[:3]:
        along_x, along_y, offset = float(row[0]), float(row[1]), float(row[3])
        rows.append([along_y * sy, along_x * sx, offset - (along_x + along_y) / 2])
    return [PlacementStep(kind="AFFINE", affine=rows)]


def placement_moved(
    before: Sequence[PlacementStep], after: Sequence[PlacementStep], tolerance_px: float
) -> bool:
    """Whether `after` puts a stream's frames somewhere else than `before`: placed where it was
    not (or the other way round), shifted by more than `tolerance_px` streamed pixels, or scaled
    or turned at all."""
    if len(before) != len(after) or not after:
        return len(before) != len(after)
    old, new = np.array(before[0].affine), np.array(after[0].affine)
    if old.shape != new.shape:
        return True
    pixel_um = float(min(np.linalg.norm(new[:, 0]), np.linalg.norm(new[:, 1]))) or 1.0
    return bool(np.abs(new[:, -1] - old[:, -1]).max() > tolerance_px * pixel_um) or bool(
        np.abs(new[:, :-1] - old[:, :-1]).max() > 1e-6 * pixel_um
    )


@dataclass(frozen=True)
class CameraStream:
    """A detector as a stream: its detector, and the key and title of its stream."""

    detector: str
    key: str
    title: str


class LovekitSink:
    """Takes the detectors' frames and keeps the newest per detector, for lovekit."""

    def __init__(self, cameras: Sequence[CameraStream] = (), test_pattern: bool = False) -> None:
        """A sink for `cameras`, the detectors it publishes.

        Args:
            test_pattern: Each stream sends the time it sends instead of its camera's frames
                (`newswitch.infra.streaming.test_pattern`): to test the network, not the camera.
        """
        self.cameras = list(cameras)
        self.test_pattern = test_pattern
        self._newest: dict[str, np.ndarray | RgbaFrame] = {}
        self._lock = threading.Lock()
        self.offered: dict[str, int] = {}
        """How many new frames each detector had (the publisher sends the newest it takes)."""

    def start_broadcasting(self) -> None:
        """A detector streams: nothing to start, frames are taken as they come."""

    def broadcast_sync(self, detector: str, frame: np.ndarray) -> None:
        """Keep `frame` as the newest of `detector` (called from the detector's thread)."""
        with self._lock:
            self._newest[detector] = frame

    #: How wide a frame handed over ready to send (`broadcast_rgba`) may be: what is sent.
    rgba_width = STREAM_MAX_WIDTH

    def broadcast_rgba(self, detector: str, frame: RgbaFrame) -> None:
        """Keep a frame already scaled to the stream (at most `rgba_width` wide) and converted to
        RGBA by the camera's driver as the newest of `detector`: it is sent as it is, with no
        conversion here (a camera that converts natively, straight from its ring, offers it)."""
        with self._lock:
            self._newest[detector] = frame

    def wants(self, detector: str) -> bool:
        """Whether a new frame of `detector` is wanted: not while the last one is still untaken,
        as it would only replace it. A detector asks before it copies a frame (a 6 MP frame at
        30 fps is 375 MB/s of copying, of which the stream sends a third)."""
        with self._lock:
            self.offered[detector] = self.offered.get(detector, 0) + 1
            return detector not in self._newest

    def take(self, detector: str) -> np.ndarray | RgbaFrame | None:
        """The newest frame of `detector` since the last take, or None."""
        with self._lock:
            return self._newest.pop(detector, None)


@dataclass
class CameraStreams:
    """The detectors' streams, as lovekit declared them, what each is titled, and where its frames
    are on the sample: at the same place in ``titles`` and ``placements`` as the stream in
    ``streams`` (a view's tab per camera, a mount per stream)."""

    streams: list[Stream] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    placements: list[list[PlacementStep]] = field(default_factory=list)
    """Each stream's `placement_steps` onto the sample's x, y, z in micrometres, as its last frame
    sent was; none while it is not placed (no frame yet, or its camera is not on the sample)."""


class _Placements:
    """Where each stream's frames are, kept in `live` by the stream's key: at most every
    `PLACEMENT_INTERVAL_S`, and only once they moved by more than `PLACEMENT_TOLERANCE_PX`."""

    def __init__(self, live: CameraStreams, space: SpaceState, keys: Sequence[str]) -> None:
        self.live = live
        self.space = space
        self.keys = list(keys)
        self.steps: dict[str, list[PlacementStep]] = {key: [] for key in self.keys}
        self.updated: dict[str, float] = {}
        live.placements = [[] for _ in self.keys]

    def sent(self, camera: "CameraStream", scale: tuple[float, float]) -> None:
        """A frame of `camera` went out, `scale` camera pixels to a streamed one."""
        now = time.monotonic()
        if now - self.updated.get(camera.key, -PLACEMENT_INTERVAL_S) < PLACEMENT_INTERVAL_S:
            return
        placed = self.space.detectors.get(camera.detector)
        steps = placement_steps(placed.to_sample, scale) if placed is not None else []
        if placement_moved(self.steps[camera.key], steps, PLACEMENT_TOLERANCE_PX):
            self.steps[camera.key] = steps
            self.updated[camera.key] = now
            self.live.placements = [self.steps[key] for key in self.keys]


async def publish_camera_streams(
    lovekit: Lovekit, sink: FrameSink, live: CameraStreams, space: SpaceState
) -> None:
    """Background: declare a stream per detector and send each its newest frames, keeping where
    each one's frames are on the sample in `live` (from `space`, as each frame goes out).

    `sink` is the agent's `FrameSink` context, which ``app.py`` provides as a
    `LovekitSink`.
    """
    if not isinstance(sink, LovekitSink):
        raise TypeError(f"lovekit publishes a LovekitSink, not {type(sink).__name__}")
    if not sink.cameras:
        return  # no detector, no stream
    declared = {
        camera.key: VideoStreamInput(
            key=camera.key,
            title=camera.title,
            format=PIXEL_FORMAT,
            max_framerate=MAX_FPS,
            max_bitrate=STREAM_BITRATE,
            # lovekit 7 publishes with LiveKit's default options and offers no choice of layers:
            # one full-size layer would spare the agent's machine every software encoding more
            # (the Pi 5 encodes no video in hardware), but cannot be asked for (open point).
        )
        for camera in sink.cameras
    }
    async with lovekit.publish(declared.values()) as published:
        streams = list(published.streams)
        live.titles = [stream.title or stream.key for stream in streams]
        live.streams = streams
        placements = _Placements(live, space, [stream.key for stream in streams])
        stats = _Stats()
        while not published.stopped.is_set():
            started_round = time.perf_counter()
            sent_any = False
            if sink.test_pattern:
                for camera in sink.cameras:
                    started = time.perf_counter()
                    rgba = timestamp_rgba(*TEST_PATTERN_SIZE, frame=stats.total(camera.key) + 1)
                    drawn = time.perf_counter()
                    await published[declared[camera.key]].send(rgba)
                    stats.add(
                        camera.key,
                        rgba.shape,
                        partial(_levels, rgba[..., 0]),
                        drawn - started,
                        time.perf_counter() - drawn,
                    )
                stats.report(sink)
                busy = time.perf_counter() - started_round
                await asyncio.sleep(max(0.0, 1.0 / MAX_FPS - busy))
                continue
            for camera in sink.cameras:
                frame = sink.take(camera.detector)
                if isinstance(frame, RgbaFrame):
                    # Scaled and converted by the camera's driver already: sent as it is.
                    started = time.perf_counter()
                    await published[declared[camera.key]].send(frame.rgba)
                    placements.sent(camera, frame.scale)
                    stats.add(
                        camera.key,
                        frame.rgba.shape,
                        partial(_stretched, frame.value_range),
                        frame.convert_s,
                        time.perf_counter() - started,
                    )
                    sent_any = True
                elif frame is not None:
                    # Binned and converted off the event loop, which also runs the agent's
                    # actions and state updates.
                    started = time.perf_counter()
                    rgba = await asyncio.to_thread(stream_rgba, frame)
                    converted = time.perf_counter()
                    await published[declared[camera.key]].send(rgba)
                    factor = float(bin_factor(frame.shape[1]))
                    placements.sent(camera, (factor, factor))
                    stats.add(
                        camera.key,
                        frame.shape,
                        partial(_levels, frame),
                        converted - started,
                        time.perf_counter() - converted,
                    )
                    sent_any = True
            stats.report(sink)
            # At most MAX_FPS: after a frame, wait out only what is left of its period (converting
            # took some of it); with nothing new, look again soon, so a fresh frame waits little.
            busy = time.perf_counter() - started_round
            await asyncio.sleep(max(0.0, 1.0 / MAX_FPS - busy) if sent_any else POLL_INTERVAL_S)


def _levels(frame: np.ndarray) -> str:
    """How bright a raw frame sent was: its 1st and 99.9th percentile and its brightest pixel,
    in its own units (so a black frame shows as one, and a dark one with a bright spot too)."""
    sample = np.asarray(frame)[::STRETCH_SAMPLE, ::STRETCH_SAMPLE]
    low, high = np.percentile(sample, STRETCH_PERCENTILES)
    return f"p1 {low:.0f} / p99.9 {high:.0f} / max {np.asarray(frame).max():.0f}"


def _stretched(value_range: tuple[float, float] | None) -> str:
    """How a frame its driver converted was stretched: the levels shown as black and as white, in
    the camera's units, or its pixel format's whole range (a color frame)."""
    if value_range is None:
        return "full range"
    low, high = value_range
    return f"stretch {low:.0f} - {high:.0f}"


class _Stats:
    """How the streams keep up, said every `STATS_INTERVAL_S`: what each camera offered, what
    was sent, and how long converting and sending a frame took."""

    def __init__(self) -> None:
        self.since = time.monotonic()
        self.sent: dict[str, int] = {}
        self.convert: dict[str, float] = {}
        self.send: dict[str, float] = {}
        self.shape: dict[str, tuple[int, ...]] = {}
        self.offered_before: dict[str, int] = {}
        self.levels: dict[str, Callable[[], str]] = {}
        self.totals: dict[str, int] = {}

    def total(self, key: str) -> int:
        """How many frames `key` has sent since the stream started."""
        return self.totals.get(key, 0)

    def add(
        self,
        key: str,
        shape: tuple[int, ...],
        levels: Callable[[], str],
        convert: float,
        send: float,
    ) -> None:
        """A frame of `shape` was sent on `key`, converted in `convert` and sent in `send` seconds.
        `levels` says how bright it was: called only when the stats are said, for the last one."""
        self.levels[key] = levels
        self.totals[key] = self.totals.get(key, 0) + 1
        self.sent[key] = self.sent.get(key, 0) + 1
        self.convert[key] = self.convert.get(key, 0.0) + convert
        self.send[key] = self.send.get(key, 0.0) + send
        self.shape[key] = shape

    def report(self, sink: LovekitSink) -> None:
        elapsed = time.monotonic() - self.since
        if elapsed < STATS_INTERVAL_S:
            return
        for camera in sink.cameras:
            key = camera.key
            offered = sink.offered.get(camera.detector, 0)
            new = offered - self.offered_before.get(camera.detector, 0)
            self.offered_before[camera.detector] = offered
            sent = self.sent.get(key, 0)
            if not new and not sent:
                continue
            logger.info(
                "stream %s: camera offered %.1f fps, sent %.1f fps, frame %s, convert %.1f ms, "
                "send %.1f ms, levels %s",
                key,
                new / elapsed,
                sent / elapsed,
                "x".join(str(n) for n in self.shape.get(key, ())),
                1000 * self.convert.get(key, 0.0) / max(sent, 1),
                1000 * self.send.get(key, 0.0) / max(sent, 1),
                self.levels[key]() if key in self.levels else "-",
            )
        self.since = time.monotonic()
        self.sent.clear()
        self.convert.clear()
        self.send.clear()
