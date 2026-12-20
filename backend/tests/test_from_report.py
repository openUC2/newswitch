"""Tests of a microscope made from an optikit report (`newswitch.instrument.from_report`): that of
``configs/setups/frame-fluorescence-hik``, against what optikit exported of it."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from newswitch.calibration.affine import calibrate_pixel_to_stage
from newswitch.instrument import devices, spec
from newswitch.instrument.errors import SpecError
from newswitch.instrument.from_report import microscope_of, names_in
from newswitch.instrument.options import UC2CanBusConfig
from newswitch.instrument.predict import Compiled
from newswitch.instrument.predictions import Predictions
from newswitch.instrument.setup import SETUP_FILE, load_setup
from newswitch.instrument.spec import Instrument
from newswitch.microscope.parts import bus_config
from tests.conftest import CAM_TEST, REPORT_SETUP, Change, edited

#: The sequences of its report: the laser line to the sample, and the lamp through it to the camera.
EXCITES = "cubfluledblu-acl25416/led-to-specimen"
IMAGES = "led/led-to-cubcam-mv-ce060/camera"
#: Its Jacobian: pixels per um of x and of y, um of focus per um of z.
PX_PER_UM = 8.2544
FOCUS_PER_UM = -392.032
OBJECTIVE = "soptop-hr-20x"
DICHROIC = "cubkindicspl-emifil-db488-561/dichroic"


@pytest.fixture(scope="module")
def built() -> tuple[Instrument, Predictions]:
    """The committed setup, made into what newswitch runs."""
    return microscope_of(load_setup(REPORT_SETUP))


@pytest.fixture(scope="module")
def instrument(built: tuple[Instrument, Predictions]) -> Instrument:
    """What it is."""
    return built[0]


@pytest.fixture(scope="module")
def table(built: tuple[Instrument, Predictions]) -> Compiled:
    """What its optics do."""
    return built[1].table(built[0])


def made(folder: Path, setup: Change = lambda _: None, report: Change | None = None) -> Instrument:
    """What is made of `folder` with its files changed."""
    return microscope_of(load_setup(edited(folder, setup, report)))[0]


# --- how the camera sees the sample


def test_a_pixel_is_what_the_report_traced(instrument: Instrument, table: Compiled) -> None:
    """0.1211 um on the sample: 2.4 um through 19.8x, which the objective's own focal length (9 mm)
    and the tube lens give."""
    answer = table.answer("camera", instrument.initial_state())
    (xx, xy), (yx, yy) = answer.pixel_to_stage
    assert math.hypot(xx, yx) == pytest.approx(1.0 / PX_PER_UM)
    assert math.hypot(xy, yy) == pytest.approx(0.1211, abs=1e-4)
    assert 2.4 / math.hypot(xx, yx) == pytest.approx(19.8, abs=0.05)
    assert answer.field_of_view_um == pytest.approx((372.2, 248.1), abs=0.1)


def test_its_signs_are_those_a_calibration_measures(
    instrument: Instrument, table: Compiled
) -> None:
    """A slide of beads, moved in x and in y as the report says the image moves, and calibrated as
    on a microscope: what comes out is what was predicted."""
    at = np.random.default_rng(3).uniform(-60.0, 316.0, (60, 2))
    rows, columns = np.mgrid[0:256, 0:256]

    def image(*moved_by: float) -> np.ndarray:
        found = np.zeros((256, 256))
        for column, row in at + moved_by:
            found += np.exp(-((columns - column) ** 2 + (rows - row) ** 2) / (2.0 * 2.5**2))
        return found

    step = 2.0  # um
    measured = calibrate_pixel_to_stage(
        image(0.0, 0.0), image(PX_PER_UM * step, 0.0), image(0.0, -PX_PER_UM * step), step, step
    )
    predicted = table.answer("camera", instrument.initial_state()).pixel_to_stage
    assert np.array(measured)[:2, :2] == pytest.approx(np.array(predicted), abs=2e-3)


def test_a_turned_camera_keeps_its_turn(setup_folder: Path) -> None:
    """Columns along y and rows along x: read from the Jacobian, not assumed away."""

    def turned(data: dict[str, Any]) -> None:
        jacobian = data["sequences"][IMAGES]["coordinates"]["J"]
        jacobian["values"][:2] = [[0.0, 8.0, 0.0], [4.0, 0.0, 0.0]]

    instrument, predictions = microscope_of(load_setup(edited(setup_folder, report=turned)))
    answer = predictions.table(instrument).answer("camera", instrument.initial_state())
    assert np.array(answer.pixel_to_stage) == pytest.approx(np.array([[0, -0.25], [-0.125, 0]]))


def test_the_middle_of_the_image_is_where_the_design_has_the_stage(built: Any) -> None:  # noqa: ANN401
    """optikit counts from the corner of pixel 0, newswitch from its middle: half a pixel apart."""
    for one in built[1].configurations:
        linear, offset = np.array(one.pixel_to_stage)[:, :2], np.array(one.pixel_to_stage)[:, 2]
        assert linear @ [1535.5, 1023.5] + offset == pytest.approx([-8000.0, 0.0])


# --- its focus


def test_it_is_sharp_where_the_report_has_the_focus(
    instrument: Instrument, table: Compiled
) -> None:
    """The design stands at 5062.8 um with the focus 259.6 um behind the sensor, which is 0.66 um of
    the stage; the blur grows from there on both sides."""
    start = instrument.initial_state()
    focus_at = 5062.8 + 259.6 / abs(FOCUS_PER_UM)
    spots = {
        off: table.answer("camera", {**start, "stage.z": focus_at + off}).spot_px
        for off in (-5.0, 0.0, 5.0)
    }
    assert spots[0.0] < 4.0  # 2.11 px in col and in row were traced, a little off its best focus
    assert spots[5.0] == pytest.approx(spots[-5.0], rel=1e-3)
    assert spots[5.0] > 3.0 * spots[0.0]


def test_its_depth_of_field_is_that_of_its_na(built: Any) -> None:  # noqa: ANN401
    """0.4, of an opening of 3.6 mm at 9 mm."""
    instrument, predictions = built
    objective = instrument.cubes["soptop_hr_20x"].element
    assert isinstance(objective, spec.Lens)
    assert (objective.f, objective.na) == (pytest.approx(9.0), pytest.approx(0.4))
    for one in predictions.configurations:
        assert one.focus.depth_of_field_um == pytest.approx(one.band_nm / 1000.0 / 0.4**2)
        assert one.focus.na_on_sensor == pytest.approx(0.4 / 19.81, rel=1e-3)


def test_the_stage_starts_within_its_travel(setup_folder: Path) -> None:
    """In focus if it goes that far; the committed one ends 63 um before it."""

    def further(data: dict[str, Any]) -> None:
        data["overrides"]["frame-xyz/z"]["pos"] = {"max": 6000.0}

    committed = microscope_of(load_setup(REPORT_SETUP))[0].initial_state()
    assert committed["stage.z"] == 5000.0
    assert made(setup_folder, further).initial_state()["stage.z"] == pytest.approx(
        5063.46, abs=0.01
    )


def test_each_axis_changes_what_the_jacobian_says(built: Any) -> None:  # noqa: ANN401
    """x and y where it looks, z how sharp it is: what a trace adds beside that is noise."""
    roles = built[1].roles["camera", "stage"]
    assert roles["stage.x"] == roles["stage.y"] == {"position"}
    assert roles["stage.z"] == {"blur"}


# --- its light


def test_each_light_makes_a_channel_of_its_own(instrument: Instrument, table: Compiled) -> None:
    """The dichroic keeps the 488 nm from the camera, so what arrives of it is a dye's light, in the
    first band the emission filter passes; the lamp's comes through."""
    channels = {one.source: one for one in table.channels(instrument.initial_state())}
    assert (channels["led_488"].kind, channels["led"].kind) == ("emitted", "direct")
    assert 500.0 < channels["led_488"].band_nm < 545.0
    assert channels["led"].band_nm == 525.0


def test_nobody_said_how_bright_it_is(instrument: Instrument, table: Compiled) -> None:
    """So no number is made up, the image is not called black, and what is on is still known."""
    dark = instrument.initial_state()
    assert [one.electrons for one in table.channels(dark)] == [None, None]
    for power in (0.0, 0.005):
        answer = table.answer("camera", {**dark, "led.power": power})
        assert answer.light is None and answer.read_noise_counts is None and not answer.black
    assert table.answer("camera", dark).band_nm is None
    assert table.answer("camera", {**dark, "led.power": 0.005}).band_nm == 525.0


@pytest.mark.parametrize(
    ("on", "live"),
    [
        ({"led.power": 0.004, "led_488.power": 5.0}, "led"),
        ({"led.power": 0.0005, "led_488.power": 40.0}, "led_488"),
    ],
)
def test_the_image_is_of_the_light_nearest_its_full_power(
    instrument: Instrument, table: Compiled, on: dict[str, float], live: str
) -> None:
    """5 uW and 50 mW cannot be compared in mW, where nobody said what each makes."""
    state = {**instrument.initial_state(), **on}
    assert table.configuration("camera", state).light == live


def test_light_takes_the_way_of_the_report(instrument: Instrument) -> None:
    """Reflected onto the sample through the objective, and back through it and the dichroic."""
    hops = {(edge.source, edge.target): edge for edge in instrument.illumination}
    dichroic = "cubkindicspl_emifil_db488_561_dichroic"
    assert hops[dichroic, "soptop_hr_20x"].via == "reflect"
    assert hops["soptop_hr_20x", "stage"].side == "epi"
    assert hops["led_condenser", "stage"].side == "transmitted"
    back = {(edge.source, edge.target): edge.via for edge in instrument.detection}
    assert back[dichroic, "cubkindicspl_emifil_db488_561_emission_filter"] == "transmit"
    assert ("stage", "soptop_hr_20x") in back and len(back) == 8


# --- what it is called, and how it is wired


def test_names_are_identifiers_and_the_stage_is_the_stage() -> None:
    """The views look for ``stage``, whatever the report calls it."""
    assert names_in(load_setup(REPORT_SETUP)) == {
        "camera": "camera",
        "led-488": "led_488",
        "led": "led",
        "frame-xyz/x": "stage.x",
        "frame-xyz/y": "stage.y",
        "frame-xyz/z": "stage.z",
    }


def test_the_board_is_driven_as_both_files_say(instrument: Instrument) -> None:
    """The link from the report, the nodes from the setup; and nothing may move."""
    config = bus_config(instrument.hardware)
    assert isinstance(config, UC2CanBusConfig)
    assert (config.interface, config.channel, config.bitrate) == ("socketcan", "can0", 500_000)
    assert (config.node_x, config.node_y, config.node_z) == (11, 12, 13)
    assert (config.node_a, config.node_laser, config.node_led, config.node_galvo) == (
        10,
        20,
        30,
        40,
    )
    assert (config.steps_per_um_x, config.steps_per_um_z) == (-3.2, 3.2)
    assert (config.homing["Z"].direction, config.homing["Z"].release) == (1, -10000)
    assert config.allow_motion is False


def test_the_camera_is_the_one_the_setup_picks(instrument: Instrument, setup_folder: Path) -> None:
    """By index there; by the name in the design, where the setup picks none."""
    assert instrument.hardware.cameras["camera"].index == 0
    assert instrument.hardware.cameras["camera"].vendor == "HikRobot"

    def named(data: dict[str, Any]) -> None:
        data["devices"]["root"]["connections"]["camera"]["selectors"]["user_defined_name"] = "uc2"

    both = made(setup_folder, report=named).hardware.cameras["camera"]
    assert (both.index, both.user_name) == (0, None)  # the setup's goes first
    alone = made(setup_folder, lambda d: d["additions"]["camera"].pop("index"))
    assert (alone.hardware.cameras["camera"].index, alone.hardware.cameras["camera"].user_name) == (
        None,
        "uc2",
    )


# --- what newswitch does not run


def _optic(part: str, change: Change) -> Change:
    return lambda d: [change(s) for s in d["optics"][part]["fragment"]["surfaces"]]


@pytest.mark.parametrize(
    ("change", "finding"),
    [
        (
            lambda d: d["sequences"][EXCITES]["ends_on"].update(part="another"),
            "light reaches 2 samples",
        ),
        (
            lambda d: d["sequences"][IMAGES].pop("coordinates"),
            "camera with coordinates, so nothing says where",
        ),
        (
            lambda d: d["sequences"][IMAGES]["coordinates"]["motors"]["frame-xyz/z"].update(
                moves=[OBJECTIVE]
            ),
            f"frame-xyz/z: it moves {OBJECTIVE}, and .* moves the sample",
        ),
        (lambda d: d["devices"]["camera"].pop("exposure_time_ms"), "camera: .* exposure_time_ms"),
        (
            _optic(OBJECTIVE, lambda s: s.pop("semi_aperture")),
            f"optics.{OBJECTIVE}: .* to take its NA from",
        ),
        (lambda d: d["optics"].pop(DICHROIC), f"there is no '{DICHROIC}'"),
        (
            lambda d: d["sequences"][IMAGES]["coordinates"]["J"]["values"].__setitem__(
                1, [8.2544, 0.0, 0.0]
            ),
            "move what it sees the same way",
        ),
    ],
)
def test_what_it_cannot_run_is_refused(setup_folder: Path, change: Change, finding: str) -> None:
    """With the file and what is wrong, rather than half a microscope."""
    with pytest.raises(SpecError, match=finding) as raised:
        made(setup_folder, report=change)
    assert str(setup_folder / SETUP_FILE) in str(raised.value)


def test_a_second_stage_is_refused(setup_folder: Path) -> None:
    """One sample, one stage."""

    def reported(data: dict[str, Any]) -> None:
        found = data["devices"]
        found["other"] = {"type": "stage", "axes": {"x": "other/x"}}
        found["other/x"] = {**found["frame-xyz/x"], "optikit_dsn_variable": "other-x"}
        found["frame-hat"]["connections"]["other/x"] = {
            "protocol": "direct",
            "selectors": {"id": 0, "subid": 0},
        }

    def added(data: dict[str, Any]) -> None:
        data["additions"]["other/x"] = {"node": 14, "homing": {"direction": 1}}

    with pytest.raises(SpecError, match="frame-xyz, other: newswitch runs a report with one stage"):
        made(setup_folder, added, reported)


def test_names_that_would_be_the_same_are_refused(setup_folder: Path) -> None:
    """``led-488`` beside ``led_488``: neither could be told from the other."""

    def alike(data: dict[str, Any]) -> None:
        found = data["sequences"]
        for path in found.values():
            for step in path["parts"]:
                if step["part"] == "led/condenser":
                    step["part"] = "led_488"
        data["optics"]["led_488"] = data["optics"].pop("led/condenser")

    with pytest.raises(
        SpecError, match="led-488 and the part led_488 would both be called led_488"
    ):
        made(setup_folder, report=alike)


# --- which design it is


def test_a_new_export_of_the_same_design_is_the_same_design(setup_folder: Path) -> None:
    """optikit's notes, the views and the permission to move are none of what a calibration is of."""
    before = microscope_of(load_setup(REPORT_SETUP))[0].design_hash()

    def noted(data: dict[str, Any]) -> None:
        data["warnings"] = []

    def allowed(data: dict[str, Any]) -> None:
        data["ui"]["bloks"].pop("view-acquire")

    assert made(setup_folder, allowed, noted).design_hash() == before


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["overrides"]["frame-xyz/x"].update(steps_per_um=3.2),
        lambda d: d["additions"]["led"].update(max_power="6 uW"),
    ],
)
def test_another_device_is_another_design(setup_folder: Path, change: Change) -> None:
    """Whichever of the two files says it."""
    before = microscope_of(load_setup(REPORT_SETUP))[0].design_hash()
    assert made(setup_folder, change).design_hash() != before


# --- either way a microscope is described


def test_both_ways_are_loaded_alike() -> None:
    """A report brings what its optics do; a description is traced beside it."""
    from_report, described = devices.load(REPORT_SETUP), devices.load(CAM_TEST)
    assert from_report.predictions is not None
    assert from_report.instrument.name == REPORT_SETUP.name
    assert from_report.instrument.design_hash() == from_report.predictions.design
    assert described.predictions is None and described.instrument.name == "cam-test"


def test_a_folder_with_both_has_to_say_which(setup_folder: Path) -> None:
    """While a microscope goes from the one to the other."""
    old = (CAM_TEST / spec.DESCRIPTION).read_text(encoding="utf-8")
    (setup_folder / spec.DESCRIPTION).write_text(old, encoding="utf-8")
    (setup_folder / "view.bsx").write_bytes((CAM_TEST / "view.bsx").read_bytes())
    with pytest.raises(SpecError, match=r"has a setup\.yaml and a microscope\.yml: name the file"):
        devices.load(setup_folder)
    assert devices.load(setup_folder / SETUP_FILE).predictions is not None
    assert devices.load(setup_folder / spec.DESCRIPTION).instrument.name == "cam-test"


def test_a_folder_without_either_is_said(tmp_path: Path) -> None:
    """Not with a traceback."""
    with pytest.raises(SpecError, match=r"neither a setup\.yaml nor a microscope\.yml"):
        devices.load(tmp_path)
