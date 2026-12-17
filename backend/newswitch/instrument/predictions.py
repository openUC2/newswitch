"""What the optics of an instrument do, as optismall predicted them: ``predictions.yml``, beside its
description.

newswitch traces nothing. Tracing every combination of swaps for each detector, and nudging every
variable to see what it changes, is optismall's (``just predict <instrument>``, at the repository's
root): it writes what it found here, under the design hash of the description it traced. A run
reads it, and refuses it when it is missing or of another design: no routine should run on a pixel
size nobody predicted.

What newswitch does with it is arithmetic: the current values applied through what each move was
found to do, light scaled by power and exposure (`newswitch.instrument.predict`), and what the
calibration measured over what was predicted.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from newswitch.instrument.errors import SpecError
from newswitch.instrument.predict import Compiled
from newswitch.instrument.spec import Instrument

#: The predictions' name in an instrument's folder.
PREDICTIONS = "predictions.yml"
#: What the file says it is; another format is refused.
FORMAT = "newswitch/predictions/v0"


@dataclass(frozen=True)
class Predictions:
    """What optismall found the optics of one design to do."""

    design: str
    """The design hash of the description it was made from (`Instrument.design_hash`)."""
    generator: str
    """What made it."""
    states: Mapping[str, Mapping[str, Mapping[str, Any]]]
    """By combination of swaps (`predict.state_key`), then by each detector that sees a sample
    under it: ``imaging`` (as traced where everything starts), ``moves`` (what each move of the
    optics does to that, per micrometre), ``focus`` (how sharp what is in focus is, and how blur
    grows on either side), ``depth_of_field_um``, ``reach`` (each source that makes a channel
    there: of which kind, dyes, band, and its name and description) and ``coupling`` (what each
    source makes arrive, on the reference sample: `predict.assemble`)."""
    influences: Mapping[str, frozenset[str]] = field(default_factory=dict)
    """By detector: the variables found to change its pixels, which a calibration depends on."""
    roles: Mapping[tuple[str, str], Mapping[str, frozenset[str]]] = field(default_factory=dict)
    """By detector and a sample it can see, then by variable: what changing it changes
    (`newswitch.instrument.roles`)."""
    apart_by: tuple[str, ...] = ()
    """What sets apart channels that would be named alike, in its order (`naming.apart`)."""

    def table(self, instrument: Instrument) -> Compiled:
        """The table a run answers from."""
        return Compiled(instrument, self.states)

    def to_data(self) -> dict[str, Any]:
        """As the file holds it."""
        return {
            "spec": FORMAT,
            "design": self.design,
            "generator": self.generator,
            "states": _plain(self.states),
            "influences": {detector: sorted(names) for detector, names in self.influences.items()},
            "roles": {
                f"{detector}@{sample}": {name: sorted(changes) for name, changes in row.items()}
                for (detector, sample), row in self.roles.items()
            },
            "apart_by": list(self.apart_by),
        }

    def dump(self) -> str:
        """As the file holds it, as text."""
        return yaml.safe_dump(self.to_data(), sort_keys=False, width=100, allow_unicode=True)

    @classmethod
    def from_data(cls, data: Mapping[str, Any], where: str = PREDICTIONS) -> Predictions:
        """What `data` says, as the file holds it.

        Raises:
            SpecError: It is no predictions of this format.
        """
        if not isinstance(data, Mapping) or data.get("spec") != FORMAT:
            found = data.get("spec") if isinstance(data, Mapping) else None
            raise SpecError(f"{where}: is no {FORMAT} (spec: {found!r}): predict it again")
        roles: dict[tuple[str, str], dict[str, frozenset[str]]] = {}
        for key, row in (data.get("roles") or {}).items():
            detector, _, sample = str(key).partition("@")
            roles[detector, sample] = {name: frozenset(changes) for name, changes in row.items()}
        return cls(
            design=str(data["design"]),
            generator=str(data.get("generator", "")),
            states=data.get("states") or {},
            influences={
                detector: frozenset(names)
                for detector, names in (data.get("influences") or {}).items()
            },
            roles=roles,
            apart_by=tuple(data.get("apart_by") or ()),
        )


def _plain(value: Any) -> Any:  # noqa: ANN401 - whatever the table holds
    """`value` as YAML holds it: lists for tuples, Python numbers for numpy's, floats to 12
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
        return value if not math.isfinite(value) else float(f"{value:.12g}")
    return value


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
