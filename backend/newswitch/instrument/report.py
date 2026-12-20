"""What optikit reports of a microscope it designed: ``<name>.report.yml``, as pydantic models.

optikit generates the report from a design archive (``<name>.dsn``), and nobody edits it: what it
lacks or has wrong is said beside it (`newswitch.instrument.setup`). It is not ours, so its models
are `Reply`: they take what newswitch reads and pass over the rest (the ``assemblies``, what only a
drawing needs). What is read has to be what it says, though, and a report of another version is
refused.

``sequences`` are the paths light takes, from a source through every part to the sample or a camera.
One that ends on a camera can have ``coordinates``: where on the camera the sample is seen, and how
that moves with each motor (`Jacobian`). ``detectors`` are the cameras' faces, ``optics`` the parts
light passes, and ``devices`` what is wired, from the ``root`` controller on.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StrictBool, StrictStr, model_validator

from newswitch.instrument.errors import SpecError
from newswitch.instrument.options import STEPPER_ID_TO_AXIS, Count, PositiveInt
from newswitch.instrument.records import Amount, Positive, Real, Reply, read

#: What a report states its version under, and the versions read here.
VERSION_KEY = "optikit-report"
VERSIONS = ("0.2",)
#: The controller everything is reached from: the computer newswitch runs on.
ROOT = "root"

#: A whole number of pixels, across and down.
PixelCount = tuple[PositiveInt, PositiveInt]
Vector = tuple[Real, Real, Real]


class Design(Reply):
    """What was designed."""

    name: StrictStr
    description: StrictStr = ""


class Notice(Reply):
    """Something optikit warns of in its own report."""

    code: StrictStr
    where: StrictStr = ""
    message: StrictStr = ""


class DesignInput(Reply):
    """A value the design can be moved by, and what it was exported at."""

    value: Real
    units: StrictStr
    min: Real | None = None
    max: Real | None = None


# --- light paths


class Place(Reply):
    """Where light starts or ends: a part of the design, and the device it is, if it is one."""

    part: StrictStr
    device: StrictStr | None = None


class Step(Reply):
    """One surface light meets, and what it does there."""

    part: StrictStr
    surface: Count | None = None
    action: StrictStr


class ImageGrid(Reply):
    """The pixels coordinates are in."""

    camera: StrictStr
    pixelcount: PixelCount
    pixelpitch_um: Positive


class Reference(Reply):
    """Where the motors stood, and where the followed point was seen then."""

    input: tuple[Real, ...]
    output: tuple[Real, ...]


class Jacobian(Reply):
    """How what is seen moves with the motors: ``rows`` (pixels, defocus) by ``columns`` (axes)."""

    rows: tuple[StrictStr, ...]
    columns: tuple[StrictStr, ...]
    row_units: tuple[StrictStr, ...]
    column_units: tuple[StrictStr, ...]
    reference: Reference
    values: tuple[tuple[Real, ...], ...]
    stderr: tuple[tuple[Real, ...], ...] | None = None
    status: StrictStr
    column_status: tuple[StrictStr, ...] | None = None
    """Whether what each axis does was found; None: as `status` says."""

    @model_validator(mode="after")
    def _one_shape(self) -> Self:
        down, across = len(self.rows), len(self.columns)
        for name, matrix in (("values", self.values), ("stderr", self.stderr)):
            if matrix is not None and [len(row) for row in matrix] != [across] * down:
                raise ValueError(f"{name} is not {down} rows of {across}, as rows and columns say")
        lengths = {
            "row_units": (len(self.row_units), down),
            "column_units": (len(self.column_units), across),
            "reference.output": (len(self.reference.output), down),
            "reference.input": (len(self.reference.input), across),
        }
        if self.column_status is not None:
            lengths["column_status"] = (len(self.column_status), across)
        for name, (found, wanted) in lengths.items():
            if found != wanted:
                raise ValueError(f"{name} has {found} entries, not {wanted}")
        return self


class Motor(Reply):
    """What an axis moves in the design."""

    input: StrictStr
    unit: StrictStr
    moves: tuple[StrictStr, ...]
    direction_world: Vector


class Followed(Reply):
    """The point of the sample a trace follows into the image."""

    part: StrictStr
    point_local_mm: tuple[Real, Real, Real]
    """In the part's own coordinates."""


class Coordinates(Reply):
    """What was traced of a path that ends on a camera."""

    follows: Followed | None = None
    image: ImageGrid
    at_rest_px: tuple[Real, Real]
    spot_rms_px: tuple[Amount, Amount]
    best_focus_mm: Real
    jacobian: Jacobian = Field(alias="J")
    motors: dict[str, Motor]


class LightPath(Reply):
    """The way light takes from a source, surface by surface (a ``sequence`` of the report)."""

    wavelength_um: Positive
    source: Place
    ends_on: Place
    parts: tuple[Step, ...]
    coordinates: Coordinates | None = None


class SensorFace(Reply):
    """A camera's sensor in the design."""

    device: StrictStr
    pixelcount: PixelCount
    pixelpitch_um: Positive


# --- what light passes


class Interaction(Reply):
    """What a surface does with light beside bending it."""

    type: StrictStr
    focal_length: Real | None = None
    is_reflective: StrictBool | None = None


class Response(Reply):
    """What a coating lets through or sends back, by wavelength."""

    kind: StrictStr
    transmit_bands_um: tuple[tuple[Positive, Positive], ...] = Field(
        default=(), alias="transmit-bands-um"
    )
    reflect_bands_um: tuple[tuple[Positive, Positive], ...] = Field(
        default=(), alias="reflect-bands-um"
    )


class Geometry(Reply):
    """The shape of a surface."""

    radius: float | None = None
    """Infinite: flat."""


class Surface(Reply):
    """One surface of a part."""

    geometry: Geometry = Geometry()
    semi_aperture: Positive | None = None
    interaction_model: Interaction | None = None
    response: Response | None = None


class Fragment(Reply):
    """The surfaces of a part, in order."""

    surfaces: tuple[Surface, ...]


class Optic(Reply):
    """A part light passes."""

    fragment: Fragment


# --- connections


class CanSelectors(Reply):
    """Which CAN interface."""

    channel: StrictStr


class CanTransport(Reply):
    """A CAN bus."""

    type: Literal["can"]
    interface: Literal["socketcan", "waveshare"]
    selectors: CanSelectors
    bitrate: PositiveInt


class CanopenConnection(Reply):
    """A controller behind a CAN bus."""

    protocol: Literal["canopen"]
    transport: CanTransport


class CameraSelectors(Reply):
    """Which camera: the name a user gave it, kept in the camera. None: "" in the report."""

    user_defined_name: StrictStr = ""


class CameraConnection(Reply):
    """A camera the computer reaches itself."""

    protocol: Literal["usb3-vision", "gige-vision"]
    selectors: CameraSelectors = CameraSelectors()


class DirectSelectors(Reply):
    """Which output of a controller, in UC2-REST's numbers."""

    id: Count
    subid: Count = 0


class DirectConnection(Reply):
    """A device on an output of its controller."""

    protocol: Literal["direct"]
    selectors: DirectSelectors


Connection = Annotated[
    CanopenConnection | CameraConnection | DirectConnection, Field(discriminator="protocol")
]


# --- devices


class Quantity(Reply):
    """A value a device has, and what it can be set to."""

    value: Real
    min: Real | None = None
    max: Real | None = None
    inc: Positive | None = None
    unit: StrictStr


class Milliseconds(Quantity):
    """An exposure time."""

    unit: Literal["ms"]


class Hertz(Quantity):
    """A frame rate."""

    unit: Literal["Hz"]


class Decibels(Quantity):
    """A gain."""

    unit: Literal["dB"]


class Travel(Reply):
    """How far an axis goes, from its own zero."""

    min: Real
    max: Real
    unit: Literal["um"]

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.min >= self.max:
            raise ValueError(f"min {self.min:g} is not below max {self.max:g}")
        return self


class Speed(Reply):
    """How fast an axis goes."""

    value: Positive
    unit: Literal["um/s"]


class Trigger(Reply):
    """What starts an exposure."""

    type: StrictStr
    edge: StrictStr | None = None


class Device(Reply):
    """What every device states."""

    name: StrictStr | None = None
    manufacturer: StrictStr | None = None


class Controller(Device):
    """What others are wired to: ``root``, the computer, or a board."""

    type: Literal["controller"]
    connections: dict[str, Connection] = Field(default_factory=dict)


class Camera(Device):
    """A camera."""

    type: Literal["detector"]
    pixelcount: PixelCount
    pixelpitch_um: Positive
    channels: PositiveInt = 1
    exposure_time_ms: Milliseconds | None = None
    framerate_per_sec: Hertz | None = None
    gain_db: Decibels | None = None
    binning: PositiveInt = 1
    trigger: Trigger | None = None


class LightSource(Device):
    """A lamp, an LED, a laser."""

    type: Literal["lightsource"]
    wavelength_nm: Positive
    coherence: StrictStr | None = None
    channels: PositiveInt = 1


class Axis(Device):
    """One motor, and what it moves by."""

    type: Literal["axis"]
    steps_per_um: Real
    """Its sign turns the axis around."""
    homing_required: StrictBool = False
    pos: Travel
    vel: Speed
    design_input: StrictStr | None = Field(default=None, alias="optikit_dsn_variable")

    @model_validator(mode="after")
    def _it_moves(self) -> Self:
        if self.steps_per_um == 0:
            raise ValueError("steps_per_um is 0: the axis would never move")
        return self


class Stage(Device):
    """Axes that move one thing, by direction."""

    type: Literal["stage"]
    axes: dict[str, StrictStr] = Field(min_length=1)
    homing_order: tuple[StrictStr, ...] | None = None


AnyDevice = Annotated[Controller | Camera | LightSource | Axis | Stage, Field(discriminator="type")]


# --- the whole


class Report(Reply):
    """A whole report, as far as newswitch reads it."""

    version: StrictStr = Field(alias=VERSION_KEY)
    design: Design
    warnings: tuple[Notice, ...] = ()
    inputs: dict[str, DesignInput] = Field(default_factory=dict)
    sequences: dict[str, LightPath]
    detectors: dict[str, SensorFace]
    devices: dict[str, AnyDevice]
    optics: dict[str, Optic] = Field(default_factory=dict)

    def controllers(self) -> dict[str, Controller]:
        """The controllers, ``root`` included."""
        return {name: d for name, d in self.devices.items() if isinstance(d, Controller)}

    def boards(self) -> dict[str, Controller]:
        """The controllers that are boards: all but the computer itself."""
        return {name: d for name, d in self.controllers().items() if name != ROOT}

    def cameras(self) -> dict[str, Camera]:
        """The cameras."""
        return {name: d for name, d in self.devices.items() if isinstance(d, Camera)}

    def light_sources(self) -> dict[str, LightSource]:
        """The light sources."""
        return {name: d for name, d in self.devices.items() if isinstance(d, LightSource)}

    def axes(self) -> dict[str, Axis]:
        """The motors."""
        return {name: d for name, d in self.devices.items() if isinstance(d, Axis)}

    def stages(self) -> dict[str, Stage]:
        """What the motors make up together."""
        return {name: d for name, d in self.devices.items() if isinstance(d, Stage)}

    def connection_of(self, device: str) -> tuple[str, Connection] | None:
        """The controller `device` is wired to, and how; None: nothing leads to it."""
        return next(
            (
                (name, controller.connections[device])
                for name, controller in self.controllers().items()
                if device in controller.connections
            ),
            None,
        )

    def problems(self) -> list[str]:
        """Where the report contradicts itself, each named by its place in the file."""
        return [
            *self._wiring_problems(),
            *self._stage_problems(),
            *self._light_path_problems(),
            *self._camera_problems(),
        ]

    def _wiring_problems(self) -> Iterator[str]:
        if not isinstance(self.devices.get(ROOT), Controller):
            yield f"devices.{ROOT}: there is no such controller, and everything is reached from it"
            return
        wired: Counter[str] = Counter()
        for name, controller in self.controllers().items():
            outputs: dict[tuple[type[Device], int, int], str] = {}
            for device, connection in controller.connections.items():
                where = f"devices.{name}.connections.{device}"
                wired[device] += 1
                if device not in self.devices:
                    yield f"{where}: there is no such device"
                    continue
                if not isinstance(connection, DirectConnection):
                    continue
                at = connection.selectors
                kind = type(self.devices[device])
                if kind is Axis and at.id not in STEPPER_ID_TO_AXIS:
                    yield f"{where}: a board has no motor {at.id}, only {sorted(STEPPER_ID_TO_AXIS)}"
                # a motor and a light source of the same number are two different outputs
                other = outputs.setdefault((kind, at.id, at.subid), device)
                if other != device:
                    yield f"{where}: id {at.id}, subid {at.subid} is {other}'s already"
        reached = self._reached()
        for name, device in self.devices.items():
            if name == ROOT or isinstance(device, Stage):
                continue  # a stage is its axes, which are wired
            if wired[name] > 1:
                yield f"devices.{name}: wired to more than one controller"
            elif name not in reached:
                yield f"devices.{name}: no connection leads to it from {ROOT}"

    def _reached(self) -> set[str]:
        """Every device the connections lead to, from ``root`` on."""
        controllers = self.controllers()
        reached: set[str] = set()
        waiting = [ROOT]
        while waiting:
            controller = controllers.get(waiting.pop())
            found = set(controller.connections) - reached if controller is not None else set()
            reached |= found
            waiting += found
        return reached

    def _stage_problems(self) -> Iterator[str]:
        axes = self.axes()
        for name, stage in self.stages().items():
            for direction, axis in stage.axes.items():
                if axis not in axes:
                    yield f"devices.{name}.axes.{direction}: there is no axis {axis!r}"
            order = stage.homing_order
            if order is not None and sorted(order) != sorted(stage.axes):
                yield (
                    f"devices.{name}.homing_order: {list(order)} is not every axis of the stage "
                    f"once ({', '.join(stage.axes)})"
                )

    def _light_path_problems(self) -> Iterator[str]:
        axes, inputs = self.axes(), self.inputs
        for name, path in self.sequences.items():
            where = f"sequences.{name}"
            if path.source.device not in self.light_sources():
                yield f"{where}.source: {path.source.device!r} is no light source"
            end = path.ends_on.device
            if end is not None and end not in self.cameras():
                yield f"{where}.ends_on: {end!r} is no camera"
            if path.coordinates is None:
                continue
            where = f"{where}.coordinates"
            jacobian = path.coordinates.jacobian
            if jacobian.status != "valid":
                yield f"{where}.J: optikit says it is {jacobian.status!r}, not valid"
            for axis, status in zip(jacobian.columns, jacobian.column_status or (), strict=False):
                if status != "valid":
                    yield f"{where}.J: optikit says what {axis} does is {status!r}, not valid"
            units = dict(zip(jacobian.rows, jacobian.row_units, strict=True))
            if units != {"col": "px", "row": "px", "defocus": "um"}:
                yield f"{where}.J: its rows are {units}, not col and row in px, defocus in um"
            if set(jacobian.column_units) != {"um"}:
                yield f"{where}.J: its columns are in {list(jacobian.column_units)}, not um"
            for axis in jacobian.columns:
                if axis not in axes:
                    yield f"{where}.J: there is no axis {axis!r}"
            for axis, motor in path.coordinates.motors.items():
                if motor.input not in inputs:
                    yield f"{where}.motors.{axis}: the design has no input {motor.input!r}"
            if path.coordinates.image.camera not in self.detectors:
                yield f"{where}.image: there is no detector {path.coordinates.image.camera!r}"

    def _camera_problems(self) -> Iterator[str]:
        cameras = self.cameras()
        for name, face in self.detectors.items():
            camera = cameras.get(face.device)
            if camera is None:
                yield f"detectors.{name}: {face.device!r} is no camera"
            elif (camera.pixelcount, camera.pixelpitch_um) != (face.pixelcount, face.pixelpitch_um):
                yield (
                    f"detectors.{name}: traced with {_pixels(face)}, but {face.device} has "
                    f"{_pixels(camera)}"
                )


def _pixels(of: SensorFace | Camera) -> str:
    across, down = of.pixelcount
    return f"{across} x {down} pixels of {of.pixelpitch_um:g} um"


def report_of(data: Any, where: str) -> Report:  # noqa: ANN401 - raw input of any shape
    """`data`, read from `where`, as a report. Whether it contradicts itself: `Report.problems`.

    Raises:
        SpecError: It is none, or of a version not read here, or a value is not what it must be.
            Every problem is listed.
    """
    if not isinstance(data, Mapping) or VERSION_KEY not in data:
        raise SpecError(f"{where} does not say it is an optikit report ({VERSION_KEY})")
    if data[VERSION_KEY] not in VERSIONS:
        raise SpecError(
            f"{where}: {VERSION_KEY} {data[VERSION_KEY]!r} is not read here, only "
            f"{', '.join(VERSIONS)}: export it with an optikit of that version"
        )
    return read(Report, data, where)
