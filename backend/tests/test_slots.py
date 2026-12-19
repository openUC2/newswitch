"""Where a microscope stands and where its holders go, as arkitekt places things (RFC-2): its
footprint and its slots."""

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from arkitekt import App

from newswitch.infra.placement import declare_placement
from newswitch.instrument import spec
from newswitch.instrument.errors import SpecError
from newswitch.reference import REFERENCE_INSTRUMENT

FRAME = Path(__file__).parents[2] / "configs" / "setups" / "johannes-frame"

#: An SBS-footprint insert's slot, 12 cm up.
SBS_SLOT = {
    "at": {"x": "0 mm", "y": "120 mm", "z": "0 mm"},
    "seat": {"x": "127.76 mm", "y": "20 mm", "z": "85.48 mm"},
}


def edited(tmp_path: Path, folder: Path, change: Callable[[dict[str, Any]], None]) -> Path:
    """A copy of the instrument in `folder`, its description changed by `change`."""
    copy = tmp_path / folder.name
    shutil.copytree(folder, copy)
    path = copy / spec.DESCRIPTION
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return copy


def stage_of(data: dict[str, Any]) -> dict[str, Any]:
    """The sample cube's element."""
    return data["cubes"]["stage"]["element"]


def test_the_frame_has_a_slot_for_its_holder() -> None:
    """The 4-slide insert seats in it, the stage's cube names it, and the frame has a footprint."""
    frame = spec.load(FRAME)
    ((name, (sample, slot)),) = frame.slots().items()
    assert name == sample == "stage"
    assert (slot.seat.x, slot.seat.z) == (127.76, 85.48)
    assert frame.footprint is not None


def test_an_agent_declares_the_slot_and_the_box_it_takes() -> None:
    """In meters, Y up, as arkitekt registers them."""
    app = App("placement-test")
    assert declare_placement(app, spec.load(FRAME)) == ["stage"]
    declared = app.declaration()
    (slot,) = declared.registered_slots.values()
    assert slot.name == "stage"
    assert slot.affine_matrix[1][3] == pytest.approx(0.12)
    assert slot.extent == pytest.approx((0.12776, 0.02, 0.08548))
    assert slot.seat_tolerance == pytest.approx(0.0005)
    assert declared.registered_footprint is not None


def test_without_a_slot_nothing_is_declared() -> None:
    """A microscope that states none is placed by nothing."""
    app = App("placement-test")
    assert declare_placement(app, spec.load(REFERENCE_INSTRUMENT)) == []
    assert not app.declaration().registered_slots


def test_a_holder_that_does_not_seat_is_refused(tmp_path: Path) -> None:
    """The reference's slide is no SBS plate: it would not sit in the insert."""

    def change(data: dict[str, Any]) -> None:
        stage_of(data)["slot"] = SBS_SLOT
        data["footprint"] = {"x": "300 mm", "y": "250 mm", "z": "300 mm"}

    with pytest.raises(SpecError, match="slide .* does not seat"):
        spec.load(edited(tmp_path, REFERENCE_INSTRUMENT, change))


def test_a_slot_needs_a_footprint(tmp_path: Path) -> None:
    """arkitekt places an agent with slots by the box it takes."""
    with pytest.raises(SpecError, match="footprint"):
        spec.load(edited(tmp_path, FRAME, lambda data: data.pop("footprint")))


def test_where_it_stands_is_not_what_is_calibrated(tmp_path: Path) -> None:
    """Moving the slot or the footprint keeps the design's calibration."""

    def change(data: dict[str, Any]) -> None:
        stage_of(data)["slot"]["at"]["y"] = "140 mm"
        data["footprint"]["y"] = "400 mm"

    moved = spec.load(edited(tmp_path, FRAME, change))
    assert moved.design_hash() == spec.load(FRAME).design_hash()
