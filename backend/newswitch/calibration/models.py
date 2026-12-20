"""What a calibration found: where a holder sits, where a motor counts from, where a light path is
in focus."""

from dataclasses import dataclass

from arkitekt import model_field


@dataclass
class MeasuredMount:
    """Where a holder was measured to sit on its stage, from its calibration slide."""

    sample: str = model_field(description="The sample, by the cube holding it")
    holder: str = model_field(description="Which of its holders")
    x_mm: float = model_field(description="Where the holder's origin is on the stage, along x")
    y_mm: float = model_field(description="... and along y, from where homing puts the stage")
    rotation_deg: float = model_field(default=0.0, description="How far it is turned, as described")
    shift_um: list[float] = model_field(
        default_factory=list, description="How far that is from where it was taken to be, x and y"
    )
    pixel_um: float = model_field(default=0.0, description="Image scale measured on the way")
    saved_to: str | None = model_field(
        default=None, description="The calibration store it was kept in, if it was"
    )


@dataclass
class CalibratedMount:
    """How far a holder sits from where its design puts it (its `mount`): what is kept of it."""

    sample: str = model_field(description="The sample, by the cube holding it")
    holder: str = model_field(description="Which of its holders")
    offset_x_um: float = model_field(default=0.0, description="Off its design's place, along x")
    offset_y_um: float = model_field(default=0.0, description="... and along y")
    rotation_deg: float = model_field(
        default=0.0, description="Turned further than its design says"
    )
    measured: str = model_field(default="", description="When it was measured, ISO 8601")


@dataclass
class CalibratedAxis:
    """Where on its axis the motor of a move counts from, once homed (`calibrate_axes`)."""

    move: str = model_field(description="The move, as stage.x")
    zero_um: float = model_field(description="Where on the axis, as designed, the motor's 0 is")
    shift_um: float = model_field(
        default=0.0, description="How far that is from where the design takes it to be"
    )
    measured: str = model_field(default="", description="When it was measured, ISO 8601")


@dataclass
class CalibratedFocus:
    """Where a detector is in focus through one light path, as an autofocus last found it."""

    detector: str = model_field(description="The detector")
    light: str | None = model_field(description="The source whose light it was focused in")
    swaps: dict[str, int] = model_field(
        default_factory=dict, description="Which slot each swap was in"
    )
    at_um: dict[str, float] = model_field(
        default_factory=dict, description="Where each move that focuses it was then"
    )
    measured: str = model_field(default="", description="When it was found, ISO 8601")
