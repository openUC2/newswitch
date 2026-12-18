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
from newswitch.instrument.predict import Compiled
from newswitch.instrument.predictions import PREDICTIONS, Predictions, load_predictions
from newswitch.reference import REFERENCE_INSTRUMENT
from newswitch.settings import CONFIGS_DIR

DESCRIBED = [
    *sorted(path.parent for path in CONFIGS_DIR.glob("*/microscope.yml")),
    Path(REFERENCE_INSTRUMENT),
]


@pytest.mark.parametrize("folder", DESCRIBED, ids=lambda folder: folder.name)
def test_every_description_has_predictions_of_its_design(folder: Path) -> None:
    """After a description changes: ``just predict <name>``, and commit both."""
    instrument = spec.load(folder)
    found = load_predictions(instrument)
    assert found.design == instrument.design_hash()
    assert {one.detector for one in found.configurations} == set(instrument.detectors())
    assert set(found.influences) == set(instrument.detectors())


def test_a_rig_without_predictions_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "fake-microscope"
    shutil.copytree(CONFIGS_DIR / "fake-microscope", folder)
    (folder / PREDICTIONS).unlink()
    with pytest.raises(SpecError, match="no predictions.yml .*just predict"):
        load_predictions(spec.load(folder))


def test_predictions_of_another_design_are_refused(tmp_path: Path) -> None:
    folder = tmp_path / "fake-microscope"
    shutil.copytree(CONFIGS_DIR / "fake-microscope", folder)
    data = yaml.safe_load((folder / PREDICTIONS).read_text(encoding="utf-8"))
    data["design"] = "0" * 64
    (folder / PREDICTIONS).write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(SpecError, match="of another design.*just predict"):
        load_predictions(spec.load(folder))


@pytest.mark.parametrize("spec_", ["something/else", "newswitch/predictions/v0"])
def test_another_format_is_refused(spec_: str) -> None:
    with pytest.raises(SpecError, match="is no newswitch/predictions/v1.*predict it again"):
        Predictions.from_data({"spec": spec_})


def test_what_is_read_is_what_was_written() -> None:
    found = load_predictions(spec.load(CONFIGS_DIR / "fake-microscope"))
    again = Predictions.from_data(yaml.safe_load(found.dump()))
    assert again == found


# --- what it says of a light path


def table_of(name: str) -> Compiled:
    """What the committed predictions of `name` say."""
    instrument = spec.load(CONFIGS_DIR / name)
    return load_predictions(instrument).table(instrument)


def test_the_matrix_says_where_a_pixel_is_on_the_stage() -> None:
    """From the corner of the sensor, with the stage at 0: its middle looks at the stage's 0."""
    table = table_of("johannes-frame")
    state = table.instrument.initial_state()
    found = table.configuration("camera", state)
    for row in found.pixel_to_stage:
        assert row[0] * (3072 - 1) / 2 + row[1] * (2048 - 1) / 2 + row[2] == pytest.approx(0.0)
    assert table.looks_at("camera", {**state, "stage.x": 50.0, "stage.z": -7.0}) == (
        50.0,
        0.0,
        -7.0,
    )


def test_each_light_has_a_configuration_of_its_own() -> None:
    """Depth of field goes with the wavelength that arrives: 488 nm never reaches this camera."""
    table = table_of("johannes-frame")
    lights = table.lights("camera", table.instrument.initial_state())
    assert list(lights) == ["laser", "led", "ring"]
    for one in lights.values():
        assert one.band_nm is not None and one.band_nm > 500.0
        assert one.focus.depth_of_field_um == pytest.approx(one.band_nm / 1000.0 / 0.25**2)


def test_the_light_that_is_on_picks_the_configuration() -> None:
    """Of several, the one that makes the most of the image; with none, the first."""
    table = table_of("johannes-frame")
    off = table.instrument.initial_state()

    def light(**powers: float) -> str | None:
        state = {**off, **{f"{name}.power": power for name, power in powers.items()}}
        return table.configuration("camera", state).light

    assert light() == "laser"
    assert light(led=1e-3) == "led"
    assert light(ring=1e-5) == "ring"
    assert light(led=1e-3, ring=1e-5) == "led"
    assert table.configuration("camera", {**off, "led.power": 1e-3}, "ring").light == "ring"


def test_a_camera_without_a_light_still_has_a_matrix() -> None:
    """One configuration, of no light and no channel."""
    table = table_of("cam-test")
    [found] = table.configurations
    assert (found.light, found.channel, found.band_nm) == (None, "", None)
    assert table.answer("sim_cam", table.instrument.initial_state()).pixel_to_stage[0][0] != 0.0


def test_a_configuration_is_of_one_setting_of_the_slots() -> None:
    """Another objective is another matrix, under the same light."""
    table = table_of("fake-microscope")
    state = table.instrument.initial_state()
    low = table.configuration("camera_b", {**state, "objective.slot": 1}, "laser_488")
    high = table.configuration("camera_b", {**state, "objective.slot": 2}, "laser_488")
    assert low.pixel_to_stage[0][0] == pytest.approx(2.0 * high.pixel_to_stage[0][0], rel=1e-2)
