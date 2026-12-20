"""The microscope in a folder, whichever way it is described.

Two ways, side by side until every microscope has a report of optikit's:

- ``setup.yaml``: an optikit report and what it lacks (`newswitch.instrument.setup`). The report says
  what the optics do, too (`newswitch.instrument.from_report`).
- ``microscope.yml``: a description written by hand (`newswitch.instrument.spec`). What its optics do
  is in the ``predictions.yml`` beside it, read when it is run (a twin traces them instead).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from newswitch.instrument import spec
from newswitch.instrument.errors import SpecError
from newswitch.instrument.from_report import microscope_of
from newswitch.instrument.predictions import Predictions
from newswitch.instrument.setup import SETUP_FILE, load_setup
from newswitch.instrument.spec import DESCRIPTION, Instrument


@dataclass(frozen=True)
class Devices:
    """What a microscope's files say it is."""

    instrument: Instrument
    predictions: Predictions | None = None
    """What its optics do, where the files that describe it say so; None: ``predictions.yml``."""


def load(path: str | Path) -> Devices:
    """The microscope at `path`: its ``setup.yaml`` or ``microscope.yml``, or the folder with one.

    Raises:
        SpecError: There is none, or it cannot be run as described; or the folder has both, and
            `path` does not say which.
    """
    path = Path(path)
    if path.is_dir():
        there = [name for name in (SETUP_FILE, DESCRIPTION) if (path / name).is_file()]
        if len(there) > 1:
            raise SpecError(f"{path} has a {' and a '.join(there)}: name the file to run")
        if not there:
            raise SpecError(f"{path} has neither a {SETUP_FILE} nor a {DESCRIPTION}")
        path /= there[0]
    if path.name == SETUP_FILE:
        return Devices(*microscope_of(load_setup(path)))
    return Devices(spec.load(path))
