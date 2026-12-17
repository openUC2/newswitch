"""``predictions.yml``: what optismall traced of a description, which a rig runs on.

newswitch only reads it (`newswitch.instrument.predictions`), and refuses one that is missing or
of another design. Whether one says what tracing says is optismall's to check
(``just predict --check``); here, that each committed one is of its description's design.
"""

import shutil
from pathlib import Path

import pytest
import yaml

from newswitch.instrument import spec
from newswitch.instrument.errors import SpecError
from newswitch.instrument.predictions import PREDICTIONS, Predictions, load_predictions
from newswitch.reference import REFERENCE_INSTRUMENT
from newswitch.settings import BACKEND_DIR

DESCRIBED = [
    *sorted(path.parent for path in (BACKEND_DIR / "instruments").glob("*/microscope.yml")),
    Path(REFERENCE_INSTRUMENT),
]


@pytest.mark.parametrize("folder", DESCRIBED, ids=lambda folder: folder.name)
def test_every_description_has_predictions_of_its_design(folder: Path) -> None:
    """After a description changes: ``just predict <name>``, and commit both."""
    instrument = spec.load(folder)
    found = load_predictions(instrument)
    assert found.design == instrument.design_hash()
    assert found.states, "it predicts nothing"
    assert set(found.influences) <= set(instrument.detectors())


def test_a_rig_without_predictions_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "fake-microscope"
    shutil.copytree(BACKEND_DIR / "instruments" / "fake-microscope", folder)
    (folder / PREDICTIONS).unlink()
    with pytest.raises(SpecError, match="no predictions.yml .*just predict"):
        load_predictions(spec.load(folder))


def test_predictions_of_another_design_are_refused(tmp_path: Path) -> None:
    folder = tmp_path / "fake-microscope"
    shutil.copytree(BACKEND_DIR / "instruments" / "fake-microscope", folder)
    data = yaml.safe_load((folder / PREDICTIONS).read_text())
    data["design"] = "0" * 64
    (folder / PREDICTIONS).write_text(yaml.safe_dump(data))
    with pytest.raises(SpecError, match="of another design.*just predict"):
        load_predictions(spec.load(folder))


def test_another_format_is_refused() -> None:
    with pytest.raises(SpecError, match="is no newswitch/predictions/v0"):
        Predictions.from_data({"spec": "something/else"})


def test_what_is_read_is_what_was_written() -> None:
    found = load_predictions(spec.load(BACKEND_DIR / "instruments" / "fake-microscope"))
    again = Predictions.from_data(yaml.safe_load(found.dump()))
    assert again == found
