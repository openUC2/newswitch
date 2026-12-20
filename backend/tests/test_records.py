"""What comes in from outside is checked where it comes in (`newswitch.instrument.records`):
predictions, calibrations, a board's answers, a driver's options."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from newswitch.calibration.models import CalibratedAxis, CalibratedFocus, CalibratedMount
from newswitch.calibration.store import CalibrationStore, Stored
from newswitch.instrument import hardware, spec
from newswitch.instrument.errors import SpecError
from newswitch.instrument.options import DriverOptions, OtherOptions, PositiveInt
from newswitch.instrument.predictions import PREDICTIONS, Predictions, load_predictions
from newswitch.managers.drivers.base import Context, build_driver, register_driver
from newswitch.managers.drivers.uc2.replies import (
    EmergencyStop,
    GalvoFlags,
    ScannedNode,
    StepperPosition,
    accept,
    homings_of,
    positions_of,
    scan_of,
)
from newswitch.models.light_path import CalibratedLightPath
from newswitch.paths import SETUPS_DIR

FRAME = SETUPS_DIR / "johannes-frame"


# --- predictions.yml


def edited(tmp_path: Path, change: Callable[[dict[str, Any]], Any]) -> spec.Instrument:
    """johannes-frame, with `change` made to the first light path of its predictions."""
    data = yaml.safe_load((FRAME / PREDICTIONS).read_text(encoding="utf-8"))
    change(data["detectors"]["camera"]["configurations"][0])
    folder = tmp_path / "johannes-frame"
    folder.mkdir()
    description = yaml.safe_load((FRAME / spec.DESCRIPTION).read_text(encoding="utf-8"))
    description.pop("ui", None)  # its views are beside the real one; no part of the design
    (folder / spec.DESCRIPTION).write_text(yaml.safe_dump(description), encoding="utf-8")
    for part in FRAME.iterdir():
        if part.name not in (spec.DESCRIPTION, PREDICTIONS):
            (folder / part.name).symlink_to(part)
    (folder / PREDICTIONS).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return spec.load(folder)


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (lambda one: one["focus"].update(spot_um="sharp"), "0.focus.spot_um"),
        (lambda one: one["focus"].update(spot=1.0), "0.focus.spot: Extra inputs"),
        (lambda one: one["pixel_to_stage"].pop("y"), "a row for x and one for y"),
        (lambda one: one["pixel_to_stage"].update(x=[-0.24, 0.0]), "0.pixel_to_stage"),
        (lambda one: one["axes"].update({"stage.x": [float("nan"), 0.0, 0.0]}), "finite number"),
        (lambda one: one.pop("band_nm"), "the light 'laser' needs band_nm"),
        (lambda one: one["signal"]["electrons_per_mw_ms"].pop("total"), "total: Field required"),
        (lambda one: one.update(light="torch"), "torch is no light"),
        (lambda one: one.update(sample="shelf"), "shelf is no sample"),
        (lambda one: one.update(slots={"turret.slot": 1}), r"sets \['turret.slot'\]"),
        (lambda one: one["axes"].update({"stage.w": [1.0, 0.0, 0.0]}), "stage.w is no variable"),
    ],
)
def test_predictions_that_cannot_be_are_refused(
    tmp_path: Path, change: Callable[[dict[str, Any]], Any], finding: str
) -> None:
    """Where in the file, and what is wrong with it."""
    with pytest.raises(SpecError, match=finding):
        load_predictions(edited(tmp_path, change))


def test_every_problem_of_a_file_is_listed() -> None:
    """Not the first one only."""
    data = yaml.safe_load((FRAME / PREDICTIONS).read_text(encoding="utf-8"))
    first, second, _ = data["detectors"]["camera"]["configurations"]
    first["band_nm"], second["focus"]["na_on_sensor"] = -1.0, 0.0
    with pytest.raises(SpecError, match=r"0\.band_nm.*; .*1\.focus\.na_on_sensor"):
        Predictions.from_data(data)


# --- the calibration store


def test_a_calibration_comes_back_as_it_was_kept(tmp_path: Path) -> None:
    """Written and read through the same records."""
    kept = Stored(
        microscope="m",
        design="d",
        saved="2026-12-17T10:00:00Z",
        light_paths=[CalibratedLightPath(key="k")],
        mounts=[CalibratedMount(sample="stage", holder="slides", offset_x_um=-11.0)],
        axes=[CalibratedAxis(move="stage.x", zero_um=-9870.0, shift_um=130.0)],
        focus=[
            CalibratedFocus(detector="c", light="led", swaps={"w.slot": 2}, at_um={"stage.z": 4.5}),
            CalibratedFocus(detector="c", light=None, at_um={"stage.z": 1.0}),
        ],
    )
    store = CalibrationStore(tmp_path, "m")
    store.save(kept)
    assert store.load() == kept


def test_a_time_that_is_not_quoted_is_one_all_the_same(tmp_path: Path) -> None:
    """YAML reads it as a time, not as text."""
    (tmp_path / "m.yml").write_text(
        "microscope: m\ndesign: d\nsaved: 2026-11-25T10:31:04Z\n", encoding="utf-8"
    )
    found = CalibrationStore(tmp_path, "m").load()
    assert found is not None and found.saved.startswith("2026-11-25T10:31:04")


@pytest.mark.parametrize(
    ("text", "finding"),
    [
        ("", "no calibration store"),
        ("microscope: m\n", "design: Field required"),
        (
            "{microscope: m, design: d, mounts: [{sample: s, holder: h, offset_um: [1.0]}]}",
            "mounts",
        ),
        ("{microscope: m, design: d, light_paths: [{key: k, affine_matrix: [[1]]}]}", "affine"),
        ("{microscope: m, design: d, lightpaths: []}", "lightpaths"),
        ("{microscope: m, design: d, axes: [{move: stage.x}]}", "zero_um"),
        ("{microscope: m, design: d, focus: [{detector: c, at_um: {stage.z: far}}]}", "at_um"),
    ],
)
def test_what_is_no_calibration_is_said(tmp_path: Path, text: str, finding: str) -> None:
    """With where in the file."""
    (tmp_path / "m.yml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=finding):
        CalibrationStore(tmp_path, "m").load()


# --- what a board answers


def test_a_node_that_makes_no_sense_is_left_out_of_a_scan() -> None:
    """And the others are still found."""
    found = scan_of({"scan": [{"canId": "eleven"}, {"mac": "x"}, {"canId": 20, "new": 1}, None]})
    assert [node.can_id for node in found.nodes] == [20]


def test_an_answer_that_makes_no_sense_ends_no_link() -> None:
    """It is dropped, with a warning."""
    assert accept(StepperPosition, {"stepperid": 1, "position": "far"}) is None
    assert accept(StepperPosition, None) is None
    assert accept(GalvoFlags, {"raw": 2, "scan_active": 1, "temperature": 40}) == GalvoFlags(
        raw=2, scan_active=True
    )


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"steppers": [{"axis": 1, "pos": 0, "isDone": 1}]}, [("X", 2)]),
        ({"steppers": {"axis": 0, "isDone": 0}}, [("A", 1)]),
        ({"steppers": [{"stepperid": 2, "isDone": 1}, {"stepperid": 3}]}, [("Y", 2), ("Z", 1)]),
        ({"axis": "z", "isHomed": 1}, [("Z", 2)]),
        ({"stepperid": 1, "state": 3}, [("X", 3)]),
        ({"stepperid": 9, "isDone": 1}, [(None, 2)]),
        ({"isDone": 1}, [(None, 2)]),
        ("nonsense", []),
    ],
)
def test_a_homing_is_read_however_the_firmware_says_it(data: Any, said: list[Any]) -> None:  # noqa: ANN401
    """The motor by number or letter, one or several; done, going on or failed."""
    assert [(one.letter, one.phase) for one in homings_of(data)] == said


@pytest.mark.parametrize(
    ("answer", "positions"),
    [
        ([{"motor": {"steppers": [{"stepperid": 1, "position": 320}]}, "qid": 4}], {"X": 320.0}),
        ([{"qid": 4}, {"motor": {"steppers": [{"stepperid": 0, "position": -5}]}}], {"A": -5.0}),
        ([{"motor": {"steppers": [{"stepperid": 1}]}}], {}),
        ([{"motor": {}}], {}),
        ("No response received", {}),
        (None, {}),
    ],
)
def test_no_position_is_not_position_zero(answer: Any, positions: dict[str, float]) -> None:  # noqa: ANN401
    """UC2-REST answers with a text when the board is silent."""
    assert positions_of(answer) == positions


@pytest.mark.parametrize(("data", "active"), [({}, True), ({"active": 0}, False), (None, True)])
def test_an_emergency_stop_counts_as_pressed_unless_it_says_not(data: Any, active: bool) -> None:  # noqa: ANN401
    """Whatever else it says."""
    assert (accept(EmergencyStop, data) or EmergencyStop()).active is active


def test_a_firmware_s_types_are_taken_as_text() -> None:
    """A version sent as a number, a field sent as null."""
    node = ScannedNode.model_validate({"canId": 11, "fwVersion": 2, "mac": None})
    assert (node.firmware, node.mac) == ("2", "")


# --- a driver's options


class Geared(DriverOptions):
    """What a third party's driver takes."""

    gear: PositiveInt


def _section(**options: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"actuators": {"focus": {"driver": "test.geared", **options}}}


def test_a_third_party_s_options_are_checked_when_it_registered_first() -> None:
    """As the description is read."""
    register_driver("test.geared", lambda variable, options, context: options, Geared)  # type: ignore[arg-type, return-value]
    assert hardware.parse(_section(gear=3)).actuators["focus"].options == Geared(gear=3)
    with pytest.raises(SpecError, match="driver test.geared: gear"):
        hardware.parse(_section(gear=0))


def test_and_when_it_is_built_if_it_registered_later() -> None:
    """Kept as they were stated until then."""
    stepper = next(iter(spec.load(FRAME).variables.values()))
    register_driver("test.late", lambda variable, options, context: options, Geared)  # type: ignore[arg-type, return-value]
    built = build_driver("test.late", stepper, OtherOptions(gear=3), Context())  # type: ignore[call-arg]
    assert built == Geared(gear=3)  # type: ignore[comparison-overlap]
    with pytest.raises(SpecError, match="driver test.late: gear"):
        build_driver("test.late", stepper, OtherOptions(gear="high"), Context())  # type: ignore[call-arg]


def test_options_are_dumped_as_they_were_stated() -> None:
    """Without defaults, whole numbers whole: a design's digest, and with it every calibration and
    prediction, is of them."""
    board = hardware.parse(
        {"boards": {"uc2": {"transport": "canopen", "node_x": 12, "steps_per_um_x": 3}}}
    ).board
    assert board is not None
    assert board.options.stated() == {"node_x": 12, "steps_per_um_x": 3}
    with pytest.raises(ValidationError):
        board.options.node_x = 13  # type: ignore[misc, union-attr]
