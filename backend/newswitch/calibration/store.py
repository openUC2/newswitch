"""Where what was calibrated of a microscope is kept: one YAML file per microscope, in
``settings.calibration_dir``, never in its description.

What it holds is of one design (`Instrument.design_hash`): a calibration measures how this copy
differs from what it is built as, and a changed design voids all of it. It is written whole each
time something is calibrated, atomically: a file half written is never read.

```yaml
microscope: johannes-frame
design: 3f9a...                  # Instrument.design_hash()
saved: 2026-11-25T10:31:04Z
light_paths:                     # the pixel-to-stage matrix measured, by what it depends on
  - {key: 1a2b..., affine_matrix: [[...], ...]}
mounts:                          # how far each holder sits from its design's mount
  - {sample: stage, holder: slides, offset_um: [-11.0, 7.0], rotation_deg: 0.0, measured: ...}
axes:                            # where on its axis each motor counts from, once homed
  - {move: stage.x, zero_um: -9870.0, shift_um: 130.0, measured: ...}
focus:                           # where each light path was last in focus
  - {detector: camera, light: led_488, swaps: {}, at_um: {stage.z: 4310.5}, measured: ...}
```
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

import yaml
from pydantic import BeforeValidator, Field, StrictInt, ValidationError

from newswitch.calibration.models import CalibratedAxis, CalibratedFocus, CalibratedMount
from newswitch.instrument.errors import problems_of
from newswitch.instrument.records import Real, Record
from newswitch.models.light_path import CalibratedLightPath


def _as_text(when: Any) -> Any:  # noqa: ANN401 - raw input of any shape
    """A time as text: YAML reads one that is not quoted as a time."""
    return when.isoformat() if hasattr(when, "isoformat") else when


When = Annotated[str, BeforeValidator(_as_text)]
Row = tuple[Real, Real, Real, Real]


class _LightPath(Record):
    key: str
    affine_matrix: tuple[Row, Row, Row, Row]


class _Mount(Record):
    sample: str
    holder: str
    offset_um: tuple[Real, Real]
    rotation_deg: Real = 0.0
    measured: When = ""


class _Axis(Record):
    move: str
    zero_um: Real
    shift_um: Real = 0.0
    measured: When = ""


class _Focus(Record):
    detector: str
    light: str | None = None
    swaps: dict[str, StrictInt] = Field(default_factory=dict)
    at_um: dict[str, Real]
    measured: When = ""


class _File(Record):
    """A store's file, as it is written."""

    microscope: str
    design: str
    saved: When = ""
    light_paths: tuple[_LightPath, ...] = ()
    mounts: tuple[_Mount, ...] = ()
    axes: tuple[_Axis, ...] = ()
    focus: tuple[_Focus, ...] = ()


@dataclass
class Stored:
    """What a store holds."""

    microscope: str
    design: str
    saved: str
    light_paths: list[CalibratedLightPath] = field(default_factory=list)
    mounts: list[CalibratedMount] = field(default_factory=list)
    axes: list[CalibratedAxis] = field(default_factory=list)
    focus: list[CalibratedFocus] = field(default_factory=list)


class CalibrationStore:
    """The calibrations of the microscope `name`, in `folder`."""

    def __init__(self, folder: Path, name: str) -> None:
        """The store ``<folder>/<name>.yml``; nothing is read or written yet."""
        self.path = Path(folder) / f"{name}.yml"

    def load(self) -> Stored | None:
        """What is kept; None: nothing is.

        Raises:
            ValueError: The file is not a calibration store.
        """
        if not self.path.is_file():
            return None
        try:
            file = _File.model_validate(yaml.safe_load(self.path.read_text(encoding="utf-8")))
        except (ValidationError, yaml.YAMLError) as error:
            why = problems_of(error) if isinstance(error, ValidationError) else [str(error)]
            raise ValueError(f"{self.path}: no calibration store: {'; '.join(why)}") from error
        return Stored(
            microscope=file.microscope,
            design=file.design,
            saved=file.saved,
            light_paths=[
                CalibratedLightPath(
                    affine_matrix=[list(row) for row in one.affine_matrix], key=one.key
                )
                for one in file.light_paths
            ],
            mounts=[
                CalibratedMount(
                    sample=one.sample,
                    holder=one.holder,
                    offset_x_um=one.offset_um[0],
                    offset_y_um=one.offset_um[1],
                    rotation_deg=one.rotation_deg,
                    measured=one.measured,
                )
                for one in file.mounts
            ],
            axes=[CalibratedAxis(**one.model_dump()) for one in file.axes],
            focus=[CalibratedFocus(**one.model_dump()) for one in file.focus],
        )

    def save(self, stored: Stored) -> None:
        """Keep `stored`, replacing what was: written beside it, then moved over it."""
        file = _File(
            microscope=stored.microscope,
            design=stored.design,
            saved=stored.saved,
            light_paths=tuple(
                _LightPath(
                    key=one.key,
                    affine_matrix=tuple(tuple(map(float, row)) for row in one.affine_matrix),
                )
                for one in stored.light_paths
            ),
            mounts=tuple(
                _Mount(
                    sample=one.sample,
                    holder=one.holder,
                    offset_um=(float(one.offset_x_um), float(one.offset_y_um)),
                    rotation_deg=float(one.rotation_deg),
                    measured=one.measured,
                )
                for one in stored.mounts
            ),
            axes=tuple(
                _Axis(
                    move=one.move,
                    zero_um=float(one.zero_um),
                    shift_um=float(one.shift_um),
                    measured=one.measured,
                )
                for one in stored.axes
            ),
            focus=tuple(
                _Focus(
                    detector=one.detector,
                    light=one.light,
                    swaps=dict(one.swaps),
                    at_um={move: float(at) for move, at in one.at_um.items()},
                    measured=one.measured,
                )
                for one in stored.focus
            ),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                yaml.safe_dump(file.model_dump(mode="json"), out, sort_keys=False)
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
