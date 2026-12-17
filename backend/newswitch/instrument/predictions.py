"""What the optics of an instrument do, as optismall predicted them: ``predictions.yml``, beside its
description.

newswitch traces nothing. Tracing every light path to each detector, and nudging every variable to
see what it changes, is optismall's (``just predict <instrument>``, at the repository's root): it
writes what it found here, under the design hash of the description it traced. A run reads it, and
refuses it when it is missing or of another design: no routine should run on a pixel size nobody
predicted.

The file goes by detector. Each has its ``configurations``: one per light that makes a channel there
and combination of slots, complete in itself (`newswitch.instrument.predict.Configuration`): the
matrix from its pixels to the stage, where each axis takes what it sees, its focus and its light.

What newswitch does with it is arithmetic: the current values applied through what each axis was
found to do, light scaled by power and exposure (`newswitch.instrument.predict`), and what the
calibration measured over what was predicted.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from newswitch.instrument.errors import SpecError
from newswitch.instrument.predict import Compiled, Configuration, Focus
from newswitch.instrument.spec import Instrument

#: The predictions' name in an instrument's folder.
PREDICTIONS = "predictions.yml"
#: What the file says it is; another format is refused.
FORMAT = "newswitch/predictions/v1"
#: Smaller than this is what a trace rounds to, and is written as 0. Every quantity of the file is
#: in units (micrometres, nanometres, shares) in which nothing that small can be told from none.
NOTHING = 1e-9


@dataclass(frozen=True)
class Predictions:
    """What optismall found the optics of one design to do."""

    design: str
    """The design hash of the description it was made from (`Instrument.design_hash`)."""
    generator: str
    """What made it."""
    configurations: tuple[Configuration, ...]
    """Every light path to every detector."""
    influences: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """By detector: the variables found to change its pixels, which a calibration depends on."""
    roles: Mapping[tuple[str, str], Mapping[str, frozenset[str]]] = field(default_factory=dict)
    """By detector and a sample it can see, then by variable: what changing it changes
    (`newswitch.instrument.roles`). A variable that changes nothing there may be left out."""

    def table(self, instrument: Instrument) -> Compiled:
        """The table a run answers from."""
        return Compiled(instrument, self.configurations)

    def to_data(self) -> dict[str, Any]:
        """As the file holds it."""
        detectors = dict.fromkeys(
            [*self.influences, *(one.detector for one in self.configurations)]
        )
        return {
            "spec": FORMAT,
            "design": self.design,
            "generator": self.generator,
            "detectors": {
                detector: {
                    "matrix_depends_on": sorted(self.influences.get(detector, ())),
                    "changes": {
                        sample: {name: sorted(found) for name, found in row.items() if found}
                        for (of, sample), row in self.roles.items()
                        if of == detector
                    },
                    "configurations": [
                        _plain(_configuration_data(one))
                        for one in self.configurations
                        if one.detector == detector
                    ],
                }
                for detector in detectors
            },
        }

    def dump(self) -> str:
        """As the file holds it, as text: a matrix' row, or a few numbers of a kind, on one line."""
        return yaml.dump(
            _laid_out(self.to_data()),
            Dumper=_Dumper,
            sort_keys=False,
            width=1000,
            allow_unicode=True,
        )

    @classmethod
    def from_data(cls, data: Mapping[str, Any], where: str = PREDICTIONS) -> Predictions:
        """What `data` says, as the file holds it.

        Raises:
            SpecError: It is no predictions of this format.
        """
        if not isinstance(data, Mapping) or data.get("spec") != FORMAT:
            found = data.get("spec") if isinstance(data, Mapping) else None
            raise SpecError(f"{where}: is no {FORMAT} (spec: {found!r}): predict it again")
        detectors = data.get("detectors") or {}
        return cls(
            design=str(data["design"]),
            generator=str(data.get("generator", "")),
            configurations=tuple(
                _configuration(detector, one)
                for detector, of in detectors.items()
                for one in of["configurations"]
            ),
            influences={
                detector: frozenset(of["matrix_depends_on"]) for detector, of in detectors.items()
            },
            roles={
                (detector, sample): {name: frozenset(found) for name, found in row.items()}
                for detector, of in detectors.items()
                for sample, row in of["changes"].items()
            },
        )


def _configuration_data(one: Configuration) -> dict[str, Any]:
    """`one`, as the file holds it: what it has nothing to say of left out."""
    x, y = one.pixel_to_stage
    data: dict[str, Any] = {"channel": one.channel or None, "light": one.light}
    if one.description:
        data["description"] = one.description
    data |= {"slots": one.slots, "sample": one.sample}
    if one.light is not None:
        data |= {"kind": one.kind, "dyes": one.dyes, "band_nm": one.band_nm}
    data |= {"pixel_to_stage": {"x": x, "y": y}, "axes": one.axes}
    if one.pixel_to_stage_per_um:
        data["pixel_to_stage_per_um"] = {
            name: {"x": row_x, "y": row_y}
            for name, (row_x, row_y) in one.pixel_to_stage_per_um.items()
        }
    data["focus"] = {
        "na_on_sensor": one.focus.na_on_sensor,
        "depth_of_field_um": one.focus.depth_of_field_um,
        "spot_um": one.focus.spot_um,
        "blur_um_per_um": one.focus.blur_um_per_um,
    }
    data["corner"] = {"light": one.corner_light, "distortion_percent": one.distortion_percent}
    if one.signal:
        data["signal"] = one.signal
    return data


def _configuration(detector: str, data: Mapping[str, Any]) -> Configuration:
    """What `_configuration_data` wrote."""

    def rows(matrix: Mapping[str, Any]) -> Any:  # noqa: ANN401 - as many columns as it has
        return tuple(matrix["x"]), tuple(matrix["y"])

    focus = data["focus"]
    return Configuration(
        detector=detector,
        light=data["light"],
        slots=data["slots"],
        sample=data["sample"],
        pixel_to_stage=rows(data["pixel_to_stage"]),
        axes={name: tuple(rates) for name, rates in data["axes"].items()},
        focus=Focus(
            na_on_sensor=focus["na_on_sensor"],
            depth_of_field_um=focus["depth_of_field_um"],
            spot_um=focus["spot_um"],
            blur_um_per_um=tuple(focus["blur_um_per_um"]),
        ),
        channel=data["channel"] or "",
        description=data.get("description", ""),
        kind=data.get("kind", ""),
        dyes=tuple(data.get("dyes", ())),
        band_nm=data.get("band_nm"),
        pixel_to_stage_per_um={
            name: rows(matrix) for name, matrix in data.get("pixel_to_stage_per_um", {}).items()
        },
        corner_light=data["corner"]["light"],
        distortion_percent=data["corner"]["distortion_percent"],
        signal=data.get("signal", {}),
    )


def _plain(value: Any) -> Any:  # noqa: ANN401 - whatever the table holds
    """`value` as YAML holds it: lists for tuples, Python numbers for numpy's, floats to 10
    significant digits (what a trace on another machine agrees with)."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if hasattr(value, "item"):  # a numpy scalar
        value = value.item()
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return value
        return 0.0 if abs(value) < NOTHING else float(f"{value:.10g}")
    return value


# ------------------------------------------------------------- how it is laid out


class _OneLine(dict):  # type: ignore[type-arg]
    """A mapping written on one line."""


class _Dumper(yaml.SafeDumper):
    """Writes lists and `_OneLine` mappings on one line each, the rest as a block."""

    def ignore_aliases(self, data: Any) -> bool:  # noqa: ANN401
        """Everything in full: no ``&id001`` where two lights share a matrix."""
        return True

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        """A list's items indented under its key."""
        super().increase_indent(flow, False)


def _list(dumper: yaml.SafeDumper, data: Iterable[Any]) -> yaml.Node:
    items = list(data)
    block = any(isinstance(item, dict) for item in items)
    return dumper.represent_sequence("tag:yaml.org,2002:seq", items, flow_style=not block)


_Dumper.add_representer(list, _list)
_Dumper.add_representer(
    _OneLine,
    lambda dumper, data: dumper.represent_mapping(
        "tag:yaml.org,2002:map", data.items(), flow_style=True
    ),
)

#: The parts of a configuration that read best on one line.
_ON_ONE_LINE = ("slots", "focus", "corner", "signal")


def _laid_out(data: dict[str, Any]) -> dict[str, Any]:
    """`data` with the short mappings of each configuration marked to go on one line."""
    for of in data["detectors"].values():
        for one in of["configurations"]:
            for key in _ON_ONE_LINE:
                if key in one:
                    one[key] = _OneLine(one[key])
    return data


def predictions_path(instrument: Instrument) -> Path:
    """Where `instrument`'s predictions are."""
    return instrument.folder / PREDICTIONS


def load_predictions(instrument: Instrument) -> Predictions:
    """The predictions beside `instrument`'s description.

    Raises:
        SpecError: There are none, or they are of another design: they name the command that
            makes them.
    """
    path = predictions_path(instrument)
    again = f"predict them: just predict {instrument.folder}"
    if not path.is_file():
        raise SpecError(f"{instrument.name}: no {PREDICTIONS} beside its description; {again}")
    found = Predictions.from_data(yaml.safe_load(path.read_text()), str(path))
    if found.design != instrument.design_hash():
        raise SpecError(
            f"{instrument.name}: {PREDICTIONS} is of another design ({found.design[:12]}, the "
            f"description is {instrument.design_hash()[:12]}); {again}"
        )
    return found
