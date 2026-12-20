"""Tests of ``setup.yaml`` (`newswitch.instrument.setup`): what it adds to an optikit report, what it
corrects, and what keeps a microscope from being run."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from newswitch.instrument.errors import SpecError
from newswitch.instrument.setup import SETUP_FILE, load_setup, read_setup
from newswitch.tools import check_setup
from tests.conftest import REPORT_SETUP, Change, edited


def allowed_to_move(data: dict[str, Any]) -> None:
    """Motion allowed, and the limit that keeps it from that corrected."""
    data["allow_motion"] = True
    data["overrides"]["frame-xyz/z"]["pos"] = {"max": 6000.0}


# --- the committed one


def test_the_committed_setup_can_be_run_without_motion() -> None:
    """Every part is there; its stage is kept from moving until it is checked."""
    setup = load_setup(REPORT_SETUP)
    assert setup.name == REPORT_SETUP.name
    assert not setup.allow_motion
    assert setup.cameras["camera"].index == 0
    assert setup.axes["frame-xyz/x"].node == 11
    assert setup.axes["frame-xyz/x"].homing.direction == 1
    assert setup.light_sources["led-488"].max_power == pytest.approx(50.0)  # mW
    assert setup.light_sources["led"].max_power == pytest.approx(0.005)
    assert setup.ui is not None and "<Blok" in setup.ui.bloks["view-minimal"].bsx


def test_an_override_replaces_what_the_report_says_and_nothing_beside_it() -> None:
    """The report file stays as optikit wrote it; what was replaced is kept."""
    setup = read_setup(REPORT_SETUP / SETUP_FILE)
    assert setup.report.cameras()["camera"].manufacturer == "HikRobot"
    assert setup.report.cameras()["camera"].name == "MV-CE060-10UM"
    assert setup.report.axes()["frame-xyz/x"].steps_per_um == -3.2
    found = {one.key: (one.reported, one.stated) for one in setup.overrides}
    assert found["camera.manufacturer"] == ("HIK ROBOTICS", "HikRobot")
    assert found["frame-xyz/z.steps_per_um"] == (8.0, 3.2)


def test_an_override_can_be_of_one_value_in_a_group(setup_folder: Path) -> None:
    """A limit, say: the other stays."""
    setup = load_setup(edited(setup_folder, allowed_to_move))
    travel = setup.report.axes()["frame-xyz/z"].pos
    assert (travel.min, travel.max) == (-5000.0, 6000.0)
    assert setup.allow_motion


def test_overrides_and_warnings_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    """At every start: what is corrected here belongs into the design."""
    with caplog.at_level(logging.INFO, logger="newswitch.instrument.setup"):
        load_setup(REPORT_SETUP)
    assert "camera.manufacturer is 'HikRobot', not 'HIK ROBOTICS' as the report says" in caplog.text
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("5062.8 um, outside its -5000 to 5000 um" in line for line in warned)
    assert any("triggered by hardware" in line for line in warned)


def test_an_override_the_report_caught_up_with_is_said_to_be_needless(setup_folder: Path) -> None:
    """So the setup shrinks as optikit's library gets better."""
    fixed = edited(
        setup_folder, report=lambda d: d["devices"]["camera"].update(manufacturer="HikRobot")
    )
    (warning,) = (w for w in read_setup(fixed).warnings() if "remove it" in w)
    assert warning.startswith("overrides.camera.manufacturer")


# --- what keeps it from being run


def test_where_the_design_stands_outside_the_travel_motion_is_refused(setup_folder: Path) -> None:
    """The committed report has z beyond its limit: a warning while nothing moves, an error once
    something may."""
    assert not any("outside its" in problem for problem in read_setup(setup_folder).problems())
    edited(setup_folder, lambda d: d.update(allow_motion=True))
    with pytest.raises(SpecError, match=r"frame-xyz/z: .*5062\.8 um, outside its -5000 to 5000"):
        load_setup(setup_folder)


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (lambda d: d["additions"]["camera"].pop("index"), "nothing says which camera it is"),
        (lambda d: d["additions"]["led"].pop("max_power"), "led: .* add max_power in"),
        (lambda d: d["additions"].pop("led"), "add channel, pwm_max, max_power and node in"),
        (
            lambda d: d["additions"]["led"].update(node=20),
            "node 20, channel 0 is led-488's already",
        ),
        (lambda d: d["additions"]["frame-xyz/x"].pop("node"), "frame-xyz/x: .* add node in"),
        (
            lambda d: d["additions"]["frame-xyz/y"].update(node=11),
            "node 11, sub 0 is frame-xyz/x's already",
        ),
        (lambda d: d["additions"]["frame-xyz/x"].pop("homing"), "add homing.direction in"),
    ],
)
def test_what_neither_file_says_stops_the_start(
    setup_folder: Path, change: Change, finding: str
) -> None:
    """And the message says where to add it."""
    with pytest.raises(SpecError, match=finding):
        load_setup(edited(setup_folder, change))


def test_every_problem_is_listed_at_once(setup_folder: Path) -> None:
    """Not one per start."""
    edited(setup_folder, lambda d: d.update(additions={}))
    problems = read_setup(setup_folder).problems()
    for device in ("camera", "led-488", "led", "frame-xyz/x", "frame-xyz/y", "frame-xyz/z"):
        assert any(problem.startswith(f"{device}:") for problem in problems), device


def test_a_contradiction_in_the_report_stops_the_start(setup_folder: Path) -> None:
    """Whatever the setup adds."""

    def unwired(data: dict[str, Any]) -> None:
        del data["devices"]["frame-hat"]["connections"]["led"]

    with pytest.raises(SpecError, match=r"devices\.led: no connection leads to it"):
        load_setup(edited(setup_folder, report=unwired))


def test_a_camera_named_in_the_design_needs_no_addition(setup_folder: Path) -> None:
    """The name a user gave it, which the camera keeps."""

    def named(data: dict[str, Any]) -> None:
        camera = data["devices"]["root"]["connections"]["camera"]
        camera["selectors"]["user_defined_name"] = "frame-1"

    edited(setup_folder, lambda d: d["additions"].pop("camera"), named)
    assert read_setup(setup_folder).problems() == []


def test_more_than_one_board_is_refused(setup_folder: Path) -> None:
    """newswitch drives one."""

    def another(data: dict[str, Any]) -> None:
        devices = data["devices"]
        devices["hat-2"] = {"type": "controller", "connections": {}}
        devices["root"]["connections"]["hat-2"] = devices["root"]["connections"]["frame-hat"]

    with pytest.raises(SpecError, match="one board, not frame-hat, hat-2"):
        load_setup(edited(setup_folder, report=another))


# --- what is no setup


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (lambda d: d.update(spec="newswitch/instrument/v0"), "does not say it is a setup"),
        (lambda d: d.update(spec="newswitch/setup/v9"), "spec"),
        (lambda d: d.update(report="nowhere.yml"), "nowhere.yml does not exist"),
        (lambda d: d.pop("allow_motion"), "allow_motion"),
        (lambda d: d.update(settings={}), "settings"),
        (lambda d: d["additions"].update(lamp={}), "additions: lamp: the report has no such"),
        (lambda d: d["additions"].update({"frame-xyz": {}}), "frame-xyz: the report has no such"),
        (lambda d: d["additions"]["camera"].update(gain=3), "additions.camera: gain"),
        (lambda d: d["additions"]["camera"].update(serial_number="1"), "give only one"),
        (lambda d: d["additions"]["led"].update(max_power=5), "needs its unit"),
        (lambda d: d["additions"]["frame-xyz/x"].update(node=200), "additions.frame-xyz/x: node"),
        (lambda d: d["additions"]["frame-hat"]["nodes"].update(galvo=0), "frame-hat: nodes.galvo"),
        (lambda d: d["additions"]["frame-hat"]["nodes"].update(turret=15), "nodes.turret"),
        (lambda d: d["overrides"].update(lamp={"a": 1}), "overrides.lamp: the report does not"),
        (
            lambda d: d["overrides"]["camera"].update(serial_number="1"),
            "overrides.camera.serial_number: the report does not state it",
        ),
        (lambda d: d["overrides"]["camera"].update(pixelpitch_um=-1.0), "with the overrides"),
        (
            lambda d: d["ui"]["bloks"]["view-minimal"].update(file="../views/none.bsx"),
            "none.bsx does not exist",
        ),
    ],
)
def test_a_wrong_setup_is_refused(setup_folder: Path, change: Change, finding: str) -> None:
    """With the file and what is wrong in it."""
    with pytest.raises(SpecError, match=finding) as raised:
        read_setup(edited(setup_folder, change))
    assert str(setup_folder / SETUP_FILE) in str(raised.value)


def test_a_missing_or_broken_file_is_said(tmp_path: Path) -> None:
    """Rather than a traceback about reading it."""
    with pytest.raises(SpecError, match="does not exist"):
        read_setup(tmp_path / SETUP_FILE)
    (tmp_path / SETUP_FILE).write_text("spec: [", encoding="utf-8")
    with pytest.raises(SpecError, match="no valid YAML"):
        read_setup(tmp_path)


# --- the tool


def test_the_tool_shows_what_is_made_of_both_files(caplog: pytest.LogCaptureFixture) -> None:
    """The devices, what was added and overridden; the committed setup passes."""
    with caplog.at_level(logging.INFO, logger="newswitch.console"):
        assert check_setup.check(REPORT_SETUP) == 0
    assert "led-488 (488 nm) -> specimen" in caplog.text
    assert "frame-xyz/x: homing, node" in caplog.text
    assert "frame-xyz/z.steps_per_um: 8.0 -> 3.2" in caplog.text
    assert (
        "camera, Brightfield 525 nm: 0.1211 um per pixel, 372.2 x 248.1 um in view" in caplog.text
    )
    assert "frame-xyz/x: stage.x" in caplog.text
    assert "It is complete." in caplog.text


def test_the_tool_fails_on_what_newswitch_cannot_make_of_it(
    setup_folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Both files are complete, and still it could not be run."""
    unset = edited(setup_folder, report=lambda d: d["devices"]["camera"].pop("exposure_time_ms"))
    with caplog.at_level(logging.INFO, logger="newswitch.console"):
        assert check_setup.check(unset) == 1
    assert "devices.camera: it has no exposure_time_ms" in caplog.text
    assert "It is complete." not in caplog.text


def test_the_tool_fails_on_what_could_not_be_run(
    setup_folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A gap, and a file that is none."""
    with caplog.at_level(logging.INFO, logger="newswitch.console"):
        assert check_setup.check(edited(setup_folder, lambda d: d["additions"].pop("camera"))) == 1
        assert "error: camera: nothing says which camera it is" in caplog.text
        assert check_setup.check(setup_folder / "nowhere") == 1
    assert "nowhere does not exist" in caplog.text
