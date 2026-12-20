"""newswitch on a description's twin, for development: ``just simulate <instrument>``.

newswitch runs what a description wires and simulates nothing; this hands it the twin's parts
instead (`optismall.twin.parts`), and starts it as newswitch starts: as the arkitekt agent
(``backend/app.py``'s `main`, the standard way) or, with ``--fastapi``, as the FastAPI server
(``backend/main_fastapi.py``). Run in ``backend/``, beside them.

A twin's files are its own (`newswitch.settings.apart`): its agent database, images, cache and
calibration, named after how it runs, so it runs beside the rig its description is for and what it
calibrates is never taken for the rig's.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from newswitch.instrument import devices
from newswitch.instrument.devices import Devices
from newswitch.microscope.parts import Parts
from newswitch.settings import CONFIG_ENV_VAR, Settings, apart, load_settings

from optismall.twin.parts import Mode, twin_parts

#: How a twin started by uvicorn runs (`create`): ``everything``, ``virtual`` or ``unwired``.
MODE_ENV_VAR = "OPTISMALL_TWIN"
#: Whether each of its cameras' streams sends a test pattern instead (`create`).
PATTERN_ENV_VAR = "OPTISMALL_TEST_PATTERN"


@dataclass(frozen=True)
class Twin:
    """A description to run on its twin, and how."""

    named: str
    mode: Mode = "everything"
    test_pattern: bool = False

    def settings(self) -> Settings:
        """The description's settings, with files of the twin's own."""
        found = apart(load_settings(self.named), "debug" if self.test_pattern else self.mode)
        return found.model_copy(update={"test_pattern": self.test_pattern})


def described(settings: Settings) -> Devices:
    """The instrument `settings` name, and what its optics do where its files say so (an optikit
    report): its twin traces them otherwise.

    Raises:
        SpecError: It is no valid description, or no valid setup.
    """
    assert settings.instrument is not None  # load_settings names one
    return devices.load(settings.instrument)


def _parts(found: Devices, mode: Mode) -> Parts:
    return twin_parts(found.instrument, mode, found.predictions)


def run_agent(twin: Twin, argv: list[str]) -> None:
    """newswitch's agent (``app.py``) on `twin`, with the rest of the command line `argv` (its
    ``--url``, ``--force``), until stopped."""
    import app  # backend/app.py: this runs in backend/
    from newswitch.microscope.run import Run

    settings = twin.settings()
    found = described(settings)
    sys.argv = [sys.argv[0], *argv]
    app.main(Run(settings, found.instrument, parts=_parts(found, twin.mode)))


def create() -> object:
    """The FastAPI server on the twin of the description ``NEWSWITCH_CONFIG`` names, run as
    ``OPTISMALL_TWIN`` says (``uvicorn optismall.simulate:create --factory``)."""
    from main_fastapi import create_app  # backend/main_fastapi.py: this runs in backend/
    from newswitch.logging_setup import setup_logging

    setup_logging()
    twin = Twin(
        os.environ.get(CONFIG_ENV_VAR, ""),
        os.environ.get(MODE_ENV_VAR, "everything"),  # type: ignore[arg-type]
        os.environ.get(PATTERN_ENV_VAR, "") not in ("", "0", "false"),
    )
    settings = twin.settings()
    return create_app(settings, parts=_parts(described(settings), twin.mode))
