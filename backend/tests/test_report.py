"""Tests of reading an optikit report (`newswitch.instrument.report`): the one of the FRAME with
fluorescence, as optikit exported it, and what is wrong with changed copies of it."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest
import yaml

from newswitch.instrument import report as optikit
from newswitch.instrument.errors import SpecError
from newswitch.instrument.report import Report, report_of
from newswitch.paths import SETUPS_DIR

NAME = "frame-fluorescence-hik"
EXPORTED = yaml.safe_load((SETUPS_DIR / NAME / f"{NAME}.report.yml").read_text(encoding="utf-8"))
#: The path that ends on the camera.
TRANSMITTED = "led/led-to-cubcam-mv-ce060/camera"


def changed(change: Callable[[dict[str, Any]], Any]) -> Report:
    """The report with `change` made to it."""
    data = copy.deepcopy({key: value for key, value in EXPORTED.items() if key != "assemblies"})
    change(data)
    return report_of(data, "a report")


def test_the_exported_report_is_read_and_contradicts_nothing() -> None:
    """As optikit wrote it."""
    report = report_of(EXPORTED, "the report")
    assert report.problems() == []
    assert report.design.name == "FRAME fluorescence (HIK camera)"
    assert list(report.cameras()) == ["camera"]
    assert list(report.light_sources()) == ["led-488", "led"]
    assert list(report.axes()) == ["frame-xyz/x", "frame-xyz/y", "frame-xyz/z"]
    assert list(report.boards()) == ["frame-hat"]
    assert report.stages()["frame-xyz"].homing_order == ("z", "y", "x")
    assert report.axes()["frame-xyz/z"].design_input == "sample-z"


def test_each_device_is_found_where_it_is_wired() -> None:
    """From the computer to the board, and from the board to what is on it."""
    report = report_of(EXPORTED, "the report")
    board = report.connection_of("frame-hat")
    assert board is not None and board[0] == optikit.ROOT
    assert isinstance(board[1], optikit.CanopenConnection)
    assert board[1].transport.selectors.channel == "can0"
    led = report.connection_of("led-488")
    assert led is not None and led[0] == "frame-hat"
    assert isinstance(led[1], optikit.DirectConnection)
    assert (led[1].selectors.id, led[1].selectors.subid) == (4, 0)
    assert report.connection_of("frame-xyz") is None  # a stage is its axes


def test_how_the_image_moves_with_the_stage_is_read() -> None:
    """Pixels and defocus by axis, as they stand in the file."""
    path = report_of(EXPORTED, "the report").sequences[TRANSMITTED]
    assert (path.source.device, path.ends_on.device) == ("led", "camera")
    assert path.coordinates is not None
    jacobian = path.coordinates.jacobian
    assert jacobian.rows == ("col", "row", "defocus")
    assert jacobian.columns == ("frame-xyz/x", "frame-xyz/y", "frame-xyz/z")
    assert jacobian.values[0][0] == pytest.approx(8.2544)
    assert jacobian.values[1][1] == pytest.approx(-8.2544)
    assert jacobian.values[2][2] == pytest.approx(-392.032)
    assert jacobian.reference.input == (-8000.0, 0.0, 5062.8)


def test_what_the_optics_are_is_read() -> None:
    """The objective's focal length and aperture, and what the dichroic and the filter do."""
    optics = report_of(EXPORTED, "the report").optics
    (objective,) = optics["soptop-hr-20x"].fragment.surfaces
    assert objective.interaction_model is not None
    assert (objective.interaction_model.focal_length, objective.semi_aperture) == (9.0, 3.6)
    filter_, _ = optics["cubkindicspl-emifil-db488-561/emission-filter"].fragment.surfaces
    assert filter_.response is not None
    assert filter_.response.transmit_bands_um == ((0.5, 0.545), (0.575, 0.65))


def test_what_newswitch_does_not_know_is_passed_over() -> None:
    """The format is optikit's: a key it adds is no error."""
    report = changed(lambda d: d["devices"]["camera"].update(cooling={"value": -20}))
    assert report.problems() == []


@pytest.mark.parametrize("data", [None, [], {}, {"spec": "newswitch/instrument/v0"}])
def test_another_file_is_refused(data: Any) -> None:  # noqa: ANN401
    """It says what is missing."""
    with pytest.raises(SpecError, match="does not say it is an optikit report"):
        report_of(data, "a report")


def test_another_version_is_refused() -> None:
    """Rather than read for what it may not mean."""
    with pytest.raises(SpecError, match=r"0\.3.*only 0\.2"):
        changed(lambda d: d.update({optikit.VERSION_KEY: "0.3"}))


def _device(name: str, **values: Any) -> Callable[[dict[str, Any]], None]:  # noqa: ANN401
    return lambda d: d["devices"][name].update(values)


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (_device("camera", type="spectrometer"), "devices.camera"),
        (_device("camera", exposure_time_ms={"value": 1.0, "unit": "s"}), "exposure_time_ms.unit"),
        (_device("frame-xyz/x", steps_per_um=0.0), "never move"),
        (_device("frame-xyz/x", steps_per_um="8"), "steps_per_um"),
        (_device("frame-xyz/x", pos={"min": 5.0, "max": 5.0, "unit": "um"}), "not below max"),
        (
            lambda d: d["devices"]["root"]["connections"]["frame-hat"].update(protocol="ethercat"),
            "ethercat",
        ),
        (
            lambda d: d["sequences"][TRANSMITTED]["coordinates"]["J"]["values"].pop(),
            "values is not 3 rows of 3",
        ),
        (
            lambda d: d["sequences"][TRANSMITTED]["coordinates"]["J"]["reference"]["input"].pop(),
            "reference.input has 2 entries, not 3",
        ),
        (
            lambda d: d["sequences"][TRANSMITTED]["coordinates"]["J"]["column_status"].pop(),
            "column_status has 2 entries, not 3",
        ),
    ],
)
def test_a_value_that_is_none_is_refused(
    change: Callable[[dict[str, Any]], Any], finding: str
) -> None:
    """Each named by where it is."""
    with pytest.raises(SpecError, match=finding):
        changed(change)


def _connections(data: dict[str, Any], controller: str = "frame-hat") -> dict[str, Any]:
    return data["devices"][controller]["connections"]


def _jacobian(data: dict[str, Any]) -> dict[str, Any]:
    return data["sequences"][TRANSMITTED]["coordinates"]["J"]


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (lambda d: d["devices"].pop("root"), "devices.root: there is no such controller"),
        (lambda d: _connections(d).pop("led"), "devices.led: no connection leads to it"),
        (lambda d: _connections(d, "root").pop("camera"), "devices.camera: no connection"),
        # the board is not reached, so nothing on it is
        (lambda d: _connections(d, "root").pop("frame-hat"), "devices.frame-xyz/z: no connection"),
        (
            lambda d: _connections(d).update(lamp=_connections(d)["led"]),
            "connections.lamp: there is no such device",
        ),
        (
            lambda d: _connections(d, "root").update({"led": _connections(d)["led"]}),
            "devices.led: wired to more than one controller",
        ),
        (
            lambda d: _connections(d)["led"]["selectors"].update(id=4),
            "id 4, subid 0 is led-488's already",
        ),
        (lambda d: _connections(d)["frame-xyz/x"]["selectors"].update(id=7), "has no motor 7"),
        (_device("frame-xyz", axes={"x": "frame-xyz/q"}), "no axis 'frame-xyz/q'"),
        (_device("frame-xyz", homing_order=["z", "x"]), "is not every axis of the stage once"),
        (
            lambda d: d["sequences"][TRANSMITTED]["source"].update(device="camera"),
            "'camera' is no light source",
        ),
        (
            lambda d: d["sequences"][TRANSMITTED]["ends_on"].update(device="led"),
            "'led' is no camera",
        ),
        (lambda d: _jacobian(d).update(status="partial"), "it is 'partial', not valid"),
        (
            lambda d: _jacobian(d).update(column_status=["valid", "below-noise", "valid"]),
            "what frame-xyz/y does is 'below-noise', not valid",
        ),
        (lambda d: _jacobian(d).update(row_units=["um", "um", "um"]), "its rows are"),
        (lambda d: _jacobian(d).update(column_units=["mm", "mm", "mm"]), "not um"),
        (
            lambda d: _jacobian(d).update(columns=["a", "frame-xyz/y", "frame-xyz/z"]),
            "there is no axis 'a'",
        ),
        (lambda d: d["inputs"].pop("sample-x"), "the design has no input 'sample-x'"),
        (_device("camera", pixelcount=[1920, 1200]), "traced with 3072 x 2048 pixels"),
        (
            lambda d: d["detectors"]["cubcam-mv-ce060/camera"].update(device="led"),
            "'led' is no camera",
        ),
    ],
)
def test_a_contradiction_is_found(change: Callable[[dict[str, Any]], Any], finding: str) -> None:
    """Every rule, broken once."""
    problems = changed(change).problems()
    assert any(finding in problem for problem in problems), problems


def test_a_motor_and_a_light_may_have_the_same_number() -> None:
    """A board numbers its motors and its light sources each from 0."""
    report = changed(lambda d: _connections(d)["led"]["selectors"].update(id=1))  # as frame-xyz/x
    assert report.problems() == []
