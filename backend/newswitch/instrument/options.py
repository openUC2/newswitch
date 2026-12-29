"""What a board's bus and each driver are told, as the description states it: every option by name,
checked when the description is read (`newswitch.instrument.hardware`), on a twin as on a rig.

A driver newswitch knows nothing of registers its own (`register_options`, through
`newswitch.managers.drivers.base.register_driver`). One that is not registered when a description is read
keeps what was stated (`OtherOptions`) until it is built.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr

from newswitch.instrument.records import Record

#: A number kept as it was written: a whole one stays whole, as a design's digest has it.
Number = StrictInt | StrictFloat
PositiveNumber = Annotated[StrictInt, Field(gt=0)] | Annotated[StrictFloat, Field(gt=0.0)]
PositiveInt = Annotated[StrictInt, Field(gt=0)]
Count = Annotated[StrictInt, Field(ge=0)]
#: One of the board's axes.
AxisName = Annotated[StrictStr, Field(pattern="^[XYZAxyza]$")]
#: A CAN node's id.
NodeId = Annotated[StrictInt, Field(ge=1, le=127)]


class Options(Record):
    """Options stated in a description."""

    def stated(self) -> dict[str, Any]:
        """Those the description states, as it does: what a design's digest is of."""
        return self.model_dump(mode="json", exclude_unset=True)


# --- the board's bus


class AxisHoming(Options):
    """How one axis homes. What it leaves out is the bus's ``home_*``; a polarity, then, what the
    motor's board holds (one that is stated, it keeps from then on), and a release 0 (rest), or what
    the node was last told since it started (canopen)."""

    direction: Literal[-1, 1] | None = None
    speed: PositiveInt | None = None
    """Steps per second."""
    timeout_ms: PositiveInt | None = None
    release: StrictInt | None = None
    """Steps to back off from the endstop after touching it."""
    polarity: Literal[0, 1] | None = None
    """0 normally low, 1 normally high."""


class BusOptions(Options):
    """What both links of a board take."""

    # Steps per micrometer (per degree for axis A). Must match the mechanics: its sign turns the
    # axis around.
    steps_per_um_x: Number = 1.0
    steps_per_um_y: Number = 1.0
    steps_per_um_z: Number = 1.0
    steps_per_deg_a: Number = 1.0
    default_speed: PositiveNumber = 5000.0
    """Micrometers per second."""
    move_timeout_s: PositiveNumber = 120.0
    reconnect_backoff_initial_s: PositiveNumber = 1.0
    reconnect_backoff_max_s: PositiveNumber = 30.0
    allow_motion: StrictBool = True
    """False: every motion command (moves, homing, the objective changer) is refused before it
    reaches the board; stopping still works. For a frame whose stage must not move."""
    home_speed_steps: PositiveInt = 15000
    home_direction: Literal[-1, 1] = -1
    homing: dict[AxisName, AxisHoming] = Field(default_factory=dict)
    """How each axis homes. Sent with every homing."""
    # Objective changer: a motor driving between calibrated slot positions (steps).
    # Index 0 = slot 1, index 1 = slot 2, ...
    objective_slot_positions_steps: tuple[StrictInt, ...] = (0, 20000)
    objective_speed_steps: PositiveInt = 20000

    @property
    def home_limit_ms(self) -> int:
        """How long an axis that does not say has to find its end switch."""
        raise NotImplementedError

    def homing_for_axis(self, axis: str) -> AxisHoming:
        """How an axis homes: its own settings over the home_* defaults."""
        own = next(
            (how for name, how in self.homing.items() if name.upper() == axis.upper()),
            AxisHoming(),
        )
        return AxisHoming(
            direction=self.home_direction if own.direction is None else own.direction,
            speed=own.speed or self.home_speed_steps,
            timeout_ms=own.timeout_ms or self.home_limit_ms,
            release=own.release,
            polarity=own.polarity,
        )


class UC2RestBusConfig(BusOptions):
    """Configuration for the serial (uc2rest) transport."""

    serialport: StrictStr | None = None
    """None: autodetected. A description states its board's ``port``."""
    baudrate: PositiveInt = 115200
    device_id: StrictStr | None = None
    require_master: StrictBool = False
    home_direction: Literal[-1, 1] = 1
    home_timeout_s: PositiveNumber = 30.0
    position_update_min_interval_s: Annotated[Number, Field(ge=0)] = 0.1
    """How long to wait before the board is asked again where its axes are, while one moves: it
    does not say so by itself."""

    @property
    def home_limit_ms(self) -> int:
        """Its `home_timeout_s`."""
        return round(self.home_timeout_s * 1000)


class UC2CanBusConfig(BusOptions):
    """Configuration for the CANopen transport (node map, scaling, link)."""

    interface: Literal["socketcan", "waveshare"] | None = None
    """None: found out."""
    channel: StrictStr | None = None
    """SocketCAN interface, e.g. "can0"."""
    port: StrictStr | None = None
    """Waveshare USB-CAN-A serial port. A description states its board's ``port``."""
    bitrate: PositiveInt = 500_000
    sdo_timeout: PositiveNumber = 2.0
    # Default openUC2 node map (one motor board per axis).
    node_x: NodeId = 11
    node_y: NodeId = 12
    node_z: NodeId = 13
    node_a: NodeId = 14
    node_led: NodeId = 20
    node_laser: NodeId = 21
    node_galvo: NodeId = 30
    # Sub-axis index on the node (0-based) for boards driving several motors.
    # With one motor board per axis (default node map) these stay 0.
    sub_x: Count = 0
    sub_y: Count = 0
    sub_z: Count = 0
    sub_a: Count = 0
    home_timeout_ms: PositiveInt = 20000
    position_update_min_interval_s: Annotated[Number, Field(ge=0)] = 0.1
    """How often a moving axis's position is passed on at most: a motor node broadcasts it every
    10 ms while running, and each one passed on is a state update and a new coordinate graph. Where
    it stops is always passed on."""
    objective_node: NodeId = 15
    objective_sub: Count = 0

    @property
    def home_limit_ms(self) -> int:
        """Its `home_timeout_ms`."""
        return self.home_timeout_ms


#: What each transport's board takes.
BUSES: dict[str, type[BusOptions]] = {"rest": UC2RestBusConfig, "canopen": UC2CanBusConfig}


# --- the drivers


class DriverOptions(Options):
    """What an actuator states for its driver."""


class OtherOptions(DriverOptions):
    """What is stated for a driver nobody registered yet: anything."""

    model_config = ConfigDict(extra="allow")


class StepperConfig(DriverOptions):
    """One axis of a board's steppers."""

    axis: AxisName
    steps_per_um: Number
    """Nothing can be said about this one: a wrong guess moves the sample somewhere else."""


class LaserConfig(DriverOptions):
    """A channel of a board's lasers, and on a canopen bus the CAN node it is on (default: the
    bus's laser node)."""

    channel: Count
    pwm_max: PositiveInt = 1023
    node: NodeId | None = None


Byte = Annotated[StrictInt, Field(ge=0, le=255)]


class LedArrayConfig(DriverOptions):
    """The color a board's LED array fills with at full power (0-255 each)."""

    r: Byte = 255
    g: Byte = 255
    b: Byte = 255


class WheelConfig(DriverOptions):
    """A wheel on one axis of the board."""

    axis: AxisName
    positions: dict[StrictInt, Number]
    """Where each slot is, along the axis."""


class TurretConfig(DriverOptions):
    """The board's objective changer: a motor of its own node (canopen), or axis A (rest)."""

    positions: dict[StrictInt, StrictInt] | None = None
    """Where each slot is, in steps."""


_drivers: dict[str, type[DriverOptions]] = {
    "uc2.stepper": StepperConfig,
    "uc2.laser": LaserConfig,
    "uc2.ledarray": LedArrayConfig,
    "uc2.wheel": WheelConfig,
    "uc2.turret": TurretConfig,
}


def register_options(driver: str, options: type[DriverOptions]) -> None:
    """What ``driver: <driver>`` takes."""
    _drivers[driver] = options


def options_of(driver: str) -> type[DriverOptions]:
    """What ``driver: <driver>`` takes; anything, for one nobody registered."""
    return _drivers.get(driver, OtherOptions)
