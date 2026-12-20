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
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import Field, field_validator, model_validator

from newswitch.instrument.errors import SpecError
from newswitch.instrument.predict import Compiled, Configuration
from newswitch.instrument.records import Real, Record, read
from newswitch.instrument.spec import Instrument

#: The predictions' name in an instrument's folder.
PREDICTIONS = "predictions.yml"
#: What the file says it is; another format is refused.
FORMAT = "newswitch/predictions/v1"
#: Smaller than this is what a trace rounds to, and is written as 0. Every quantity of the file is
#: in units (micrometres, nanometres, shares) in which nothing that small can be told from none.
NOTHING = 1e-9


#: What changing a variable can change in an image (`newswitch.instrument.roles`).
Change = Literal["position", "scale", "blur", "colour", "light", "pixels", "sample"]


class _Detector(Record):
    """What a file says of one detector."""

    matrix_depends_on: tuple[str, ...]
    changes: dict[str, dict[str, tuple[Change, ...]]]
    """By the sample it sees, then by variable."""
    configurations: tuple[Configuration, ...]

    @model_validator(mode="after")
    def _traced_to_the_end(self) -> Self:
        """A trace says how much light arrives, too."""
        dark = [one.light for one in self.configurations if one.light and one.signal is None]
        if dark:
            raise ValueError(f"the light {dark[0]!r} needs signal")
        return self


class _File(Record):
    """``predictions.yml``, as it is written."""

    spec: Literal["newswitch/predictions/v1"]
    design: str
    generator: str = ""
    detectors: dict[str, _Detector]

    @field_validator("detectors", mode="before")
    @classmethod
    def _each_under_its_detector(cls, detectors: Any) -> Any:  # noqa: ANN401 - raw input
        """A configuration is told the detector it is under."""
        if not isinstance(detectors, Mapping):
            return detectors
        return {name: _told(name, of) for name, of in detectors.items()}


def _told(detector: str, of: Any) -> Any:  # noqa: ANN401 - raw input of any shape
    if not isinstance(of, Mapping) or not isinstance(of.get("configurations"), (list, tuple)):
        return of
    return {
        **of,
        "configurations": [
            {**one, "detector": detector} if isinstance(one, Mapping) else one
            for one in of["configurations"]
        ],
    }


class Predictions(Record):
    """What optismall found the optics of one design to do."""

    design: str
    """The design hash of the description it was made from (`Instrument.design_hash`)."""
    generator: str
    """What made it."""
    configurations: tuple[Configuration, ...]
    """Every light path to every detector."""
    influences: dict[str, frozenset[str]] = Field(default_factory=dict)
    """By detector: the variables found to change its pixels, which a calibration depends on."""
    roles: dict[tuple[str, str], dict[str, frozenset[Change]]] = Field(default_factory=dict)
    """By detector and a sample it can see, then by variable: what changing it changes
    (`newswitch.instrument.roles`). A variable that changes nothing there may be left out."""
    reference: dict[str, Real] = Field(default_factory=dict)
    """Where the design has the point of the sample it was traced with, by the move that takes it
    there sideways: what an axis' zero is measured against (`newswitch.calibration.axes`). Nothing:
    the moves count as their motors do, as those of a description written by hand. Not in the file."""

    def table(self, instrument: Instrument) -> Compiled:
        """The table a run answers from."""
        return Compiled(instrument, self.configurations)

    def to_data(self) -> dict[str, Any]:
        """As the file holds it, for YAML to write."""
        detectors = dict.fromkeys(
            [*self.influences, *(one.detector for one in self.configurations)]
        )
        file = _File.model_construct(
            spec=FORMAT,
            design=self.design,
            generator=self.generator,
            detectors={
                detector: _Detector(
                    matrix_depends_on=tuple(sorted(self.influences.get(detector, ()))),
                    changes={
                        sample: {name: tuple(sorted(found)) for name, found in row.items() if found}
                        for (of, sample), row in self.roles.items()
                        if of == detector
                    },
                    configurations=tuple(
                        one for one in self.configurations if one.detector == detector
                    ),
                )
                for detector in detectors
            },
        )
        return _plain(file.model_dump())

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
    def from_data(cls, data: Any, where: str = PREDICTIONS) -> Predictions:  # noqa: ANN401
        """What `data` says, as the file holds it.

        Raises:
            SpecError: It is no predictions of this format, or says something that cannot be:
                every such problem is listed.
        """
        if not isinstance(data, Mapping) or data.get("spec") != FORMAT:
            found = data.get("spec") if isinstance(data, Mapping) else None
            raise SpecError(f"{where}: is no {FORMAT} (spec: {found!r}): predict it again")
        file = read(_File, data, where)
        return cls(
            design=file.design,
            generator=file.generator,
            configurations=tuple(
                one for of in file.detectors.values() for one in of.configurations
            ),
            influences={
                name: frozenset(of.matrix_depends_on) for name, of in file.detectors.items()
            },
            roles={
                (detector, sample): {name: frozenset(found) for name, found in row.items()}
                for detector, of in file.detectors.items()
                for sample, row in of.changes.items()
            },
        )

    def unknown_to(self, instrument: Instrument) -> list[str]:
        """What it names that `instrument` does not have, or sets as it cannot be set."""
        variables = instrument.variables
        swaps = {name: v.slots for name, v in variables.items() if v.verb == "swaps"}
        found = [
            f"detectors: {name} is no detector"
            for name in {*self.influences, *(of for of, _ in self.roles)}
            if name not in instrument.cubes
        ]
        named = {name for row in self.roles.values() for name in row}.union(
            *self.influences.values(), self.reference
        )
        for index, one in enumerate(self.configurations):
            where = f"{one.detector}.configurations.{index}"
            if one.detector not in instrument.cubes:
                continue
            if one.sample not in instrument.samples():
                found.append(f"{where}: {one.sample} is no sample")
            if one.light is not None and one.light not in instrument.sources():
                found.append(f"{where}: {one.light} is no light")
            if set(one.slots) != set(swaps):
                found.append(f"{where}: sets {sorted(one.slots)}, the swaps are {sorted(swaps)}")
            found += [
                f"{where}: {name} has no slot {slot}"
                for name, slot in one.slots.items()
                if name in swaps and slot not in swaps[name]
            ]
            named |= {*one.axes, *one.pixel_to_stage_per_um}
        return found + [f"{name} is no variable" for name in sorted(named - set(variables))]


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
    found = Predictions.from_data(yaml.safe_load(path.read_text(encoding="utf-8")), str(path))
    if found.design != instrument.design_hash():
        raise SpecError(
            f"{instrument.name}: {PREDICTIONS} is of another design ({found.design[:12]}, the "
            f"description is {instrument.design_hash()[:12]}); {again}"
        )
    if unknown := found.unknown_to(instrument):
        raise SpecError(f"{path}: " + "; ".join(unknown) + f"; {again}")
    return found
