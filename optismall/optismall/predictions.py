"""What newswitch answers from: ``predictions.yml``, beside each instrument's description.

`predict` traces a description (`optismall.compiler`), finds what each variable does (`roles`,
`compiler.influences`) and names each channel (`naming`), into newswitch's `Predictions`. `write`
puts that beside the description, `stale` says which of those files no longer say what tracing
says (``just predict --check``: a committed file a design change left behind).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import yaml
from newswitch.instrument import spec
from newswitch.instrument.predictions import Predictions, predictions_path
from newswitch.instrument.spec import Instrument

from optismall import __version__
from optismall.compiler import compile_instrument, influences
from optismall.naming import library_naming
from optismall.roles import find_roles

logger = logging.getLogger(__name__)

#: What a file and a trace may differ by and still agree: what another machine's floats differ by.
TOLERANCE = 1e-6

_predicted: dict[str, Predictions] = {}


def predict(instrument: Instrument) -> Predictions:
    """What `instrument`'s optics do, traced now (once per design: kept for the next ask)."""
    design = instrument.design_hash()
    found = _predicted.get(design)
    if found is None:
        found = Predictions(
            design=design,
            generator=f"optismall {__version__}",
            states=compile_instrument(instrument).states,
            influences=influences(instrument),
            roles=find_roles(instrument),
            apart_by=tuple(library_naming().apart_by),
        )
        _predicted[design] = found
    return found


def write(instrument: Instrument) -> Path:
    """Trace `instrument`, and write what it does beside its description; where it went."""
    path = predictions_path(instrument)
    path.write_text(_HEADER.format(name=instrument.name) + predict(instrument).dump())
    return path


_HEADER = """\
# What the optics of {name} do, as optismall traced them: newswitch answers from this, and traces
# nothing. Generated, never edited: run `just predict` at the repository's root after changing the
# description, and commit both.
"""


def _agree(one: Any, other: Any, where: str) -> list[str]:  # noqa: ANN401 - YAML values
    """Where two values as YAML holds them differ, beyond `TOLERANCE` for numbers."""
    if isinstance(one, Mapping) and isinstance(other, Mapping):
        found = [f"{where}.{key}: only in one" for key in set(one) ^ set(other)]
        for key in set(one) & set(other):
            found += _agree(one[key], other[key], f"{where}.{key}")
        return found
    if isinstance(one, list) and isinstance(other, list):
        if len(one) != len(other):
            return [f"{where}: {len(one)} against {len(other)} items"]
        return [
            d for i, (a, b) in enumerate(zip(one, other)) for d in _agree(a, b, f"{where}[{i}]")
        ]
    numbers = (int, float)
    if isinstance(one, numbers) and isinstance(other, numbers) and not isinstance(one, bool):
        if math.isclose(float(one), float(other), rel_tol=TOLERANCE, abs_tol=TOLERANCE):
            return []
        return [f"{where}: {one} against {other}"]
    return [] if one == other else [f"{where}: {one!r} against {other!r}"]


def differences(instrument: Instrument) -> list[str]:
    """Where `instrument`'s predictions file differs from what tracing it says: none, when fresh."""
    path = predictions_path(instrument)
    if not path.is_file():
        return [f"{path}: missing"]
    held = yaml.safe_load(path.read_text())
    traced = predict(instrument).to_data()
    held.pop("generator", None)
    traced.pop("generator", None)
    return [f"{path.name}{d}" for d in _agree(held, traced, "")]


def instruments(paths: Iterable[Path]) -> list[Instrument]:
    """The instruments at `paths`: each a description, or a folder holding one."""
    return [spec.load(path) for path in paths]


def stale(found: Iterable[Instrument]) -> dict[str, list[str]]:
    """Of `found`, those whose predictions file is missing or no longer what tracing says."""
    return {
        instrument.name: problems for instrument in found if (problems := differences(instrument))
    }
