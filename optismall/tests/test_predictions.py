"""What optismall writes into each ``predictions.yml``, and that each committed one says what
tracing its description says now (``just predict --check``)."""

import shutil
from pathlib import Path

import pytest
import yaml
from newswitch.instrument import spec
from newswitch.instrument.predictions import PREDICTIONS, Predictions
from newswitch.reference import REFERENCE_INSTRUMENT
from newswitch.settings import CONFIGS_DIR

from optismall.__main__ import _every_instrument
from optismall.comments import commented
from optismall.predictions import differences, predict, write

FAKE = CONFIGS_DIR / "fake-microscope"


@pytest.mark.parametrize("folder", _every_instrument(), ids=lambda folder: folder.name)
def test_each_committed_prediction_is_what_tracing_says(folder: Path) -> None:
    """A description changed without ``just predict`` fails here, and its predictions in CI."""
    assert differences(spec.load(folder)) == []


def test_every_instrument_is_predicted() -> None:
    folders = set(_every_instrument())
    assert Path(REFERENCE_INSTRUMENT) in folders
    assert CONFIGS_DIR / "johannes-frame" in folders
    assert not any("expected-failures" in str(folder) for folder in folders)


def test_what_is_written_reads_back_as_what_was_traced(tmp_path: Path) -> None:
    copy = tmp_path / "fake-microscope"
    shutil.copytree(FAKE, copy, ignore=shutil.ignore_patterns(PREDICTIONS, "out"))
    instrument = spec.load(copy)
    written = write(instrument)
    text = written.read_text(encoding="utf-8")
    assert text.startswith("#")  # says what made it, and how to make it again
    read = Predictions.from_data(yaml.safe_load(text))
    assert read.design == instrument.design_hash()
    assert differences(instrument) == []
    assert predict(instrument).design == read.design


def test_a_changed_design_is_told_apart(tmp_path: Path) -> None:
    copy = tmp_path / "fake-microscope"
    shutil.copytree(FAKE, copy, ignore=shutil.ignore_patterns("out"))
    data = yaml.safe_load((copy / "microscope.yml").read_text(encoding="utf-8"))
    data["name"] = "another-microscope"
    (copy / "microscope.yml").write_text(yaml.safe_dump(data), encoding="utf-8")
    found = differences(spec.load(copy))
    assert any("design" in line for line in found), found


@pytest.mark.parametrize("folder", _every_instrument(), ids=lambda folder: folder.name)
def test_the_comments_change_nothing_and_are_fresh(folder: Path) -> None:
    """With them, a file says what it says without; and each committed one has them as written."""
    instrument = spec.load(folder)
    committed = Predictions.from_data(
        yaml.safe_load((folder / PREDICTIONS).read_text(encoding="utf-8"))
    )
    text = commented(instrument, committed)
    assert yaml.safe_load(text) == committed.to_data()
    assert (folder / PREDICTIONS).read_text(encoding="utf-8") == text


def test_each_light_path_is_said_in_words() -> None:
    """Where its light goes, how large a pixel is, and how the image lies on the stage."""
    instrument = spec.load(CONFIGS_DIR / "johannes-frame")
    text = commented(instrument, predict(instrument))
    assert "# led -> stage -> objective -> dichroic -> tube -> camera" in text
    assert "# 10x, 0.24 um per pixel" in text
    assert "the image is turned by 180° against the stage" in text
    assert "stage:  # while it looks at the sample on stage" in text
