"""What a record becomes in mikro, without a mikro: its axes by type, its parts, its anchors."""

from pathlib import Path

import numpy as np
import pytest
from mikro import dataset_arrays
from mikro.api import schema
from optismall.twin.parts import build_microscope

from newswitch.infra.mikro.store import (
    anchors_of_channels,
    dataset_axes,
    element_states,
    instrument_graph,
    microscope_state,
    mikro_parts,
)
from newswitch.instrument import spec
from newswitch.managers.protocols.dataset_store import AcquiredRecord
from newswitch.models.acquisition import AcquisitionChannel
from tests.conftest import acquisition, run_settings
from tests.test_acquire import StateStore
from tests.test_probes import he, run

INSTRUMENTS = Path(__file__).parents[2] / "configs" / "setups"


#: The ref of an instrument in mikro, as `ensureInstrument` hands it back.
REF = "sha256:test"


@pytest.fixture
def records(tmp_path: Path) -> tuple[spec.Instrument, AcquiredRecord, AcquiredRecord]:
    """The he-microscope's camera and thermometer, acquired together."""
    m = he(tmp_path)
    assert m.values is not None
    channel = AcquisitionChannel(name="air", detectors=["camera", "thermometer"])
    camera, thermometer = run(m, acquisition([channel], planes=[0.0, 1.0]), StateStore(m)).published
    return m.values.instrument, camera, thermometer


def test_every_axis_is_declared_as_what_it_is(
    records: tuple[spec.Instrument, AcquiredRecord, AcquiredRecord],
) -> None:
    """A camera's are time, channels and space; a thermometer's plane is an index, placed nowhere,
    and it has one position along each of z, y and x, as mikro has a dataset of no extent."""
    instrument, camera, thermometer = records
    names, axes, types = dataset_axes(instrument, camera)
    assert names == ("t", "c", "z", "y", "x")
    assert [axis.type for axis in axes] == [
        schema.AxisType.TIME,
        schema.AxisType.CHANNEL,
        *[schema.AxisType.SPACE] * 3,
    ]
    names, axes, types = dataset_axes(instrument, thermometer)
    assert names == ("t", "c", "plane", "z", "y", "x")
    assert types == {
        "t": "TIME",
        "c": "CHANNEL",
        "plane": "INDEX",
        "z": "SPACE",
        "y": "SPACE",
        "x": "SPACE",
    }
    assert "not placed" in (axes[2].description or "")


def test_a_reading_makes_a_pyramid_of_its_own(
    records: tuple[spec.Instrument, AcquiredRecord, AcquiredRecord],
) -> None:
    """With no space to coarsen, its level 0 is all of it."""
    instrument, _, thermometer = records
    names, _, types = dataset_axes(instrument, thermometer)
    level_zero, scales = dataset_arrays(
        thermometer.data, levels=1, method="mean", dims=names, types=types
    )
    assert level_zero.shape == (1, 1, 2, 1, 1, 1) and scales == []


def test_its_registration_goes_to_mikro_part_for_part(
    records: tuple[spec.Instrument, AcquiredRecord, AcquiredRecord],
) -> None:
    """A camera's pixels and planes onto the sample; a thermometer's one place, its point."""
    _, camera, thermometer = records
    pixels, _ = mikro_parts(camera.registration)
    assert pixels.kind == schema.PartKind.AFFINE
    assert (pixels.input_axes, pixels.output_axes) == (("z", "y", "x"), ("z", "y", "x"))
    assert np.array(pixels.affine) == pytest.approx(np.array(camera.registration[0].affine))
    point, _ = mikro_parts(thermometer.registration)
    assert (point.input_axes, point.output_axes) == (("z", "y", "x"), ("z", "y", "x"))
    assert np.array(point.affine) == pytest.approx(
        np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 30_000.0]])
    )


def test_no_row_of_a_part_sends_every_input_to_one_value(tmp_path: Path) -> None:
    """mikro's rule: an AFFINE row with an all-zero linear part collapses its output axis, and the
    server refuses it. None of the records of any kind of detector has one."""
    m = he(tmp_path)
    assert m.values is not None
    channel = AcquisitionChannel(name="air", detectors=["camera", "thermometer"])
    records = run(m, acquisition([channel], planes=[0.0, 1.0]), StateStore(m)).published
    flim = build_microscope(run_settings(tmp_path / "flim"), spec.load(INSTRUMENTS / "flim"))
    records += run(
        flim,
        acquisition(
            [AcquisitionChannel(detectors=["spad"], set_to={"laser_488.power": 50})],
            planes=[0.0, 1.0],
        ),
        StateStore(flim),
    ).published
    for record in records:
        for part in mikro_parts(record.registration):
            assert part.affine is not None
            linear = np.array(part.affine)[:, : len(part.input_axes)]
            assert linear.size and np.all(np.any(linear != 0.0, axis=1)), (record.name, part)


def test_only_light_has_a_light_path(
    records: tuple[spec.Instrument, AcquiredRecord, AcquiredRecord],
) -> None:
    """A camera channel says how the light came; a thermometer's says what it is, no more."""
    instrument, camera, thermometer = records
    for anchor in anchors_of_channels(instrument, camera, REF):
        assert anchor.microscope is not None and anchor.microscope.instrument == REF
        engaged = {e.element for e in anchor.microscope.elements or () if e.engaged is not False}
        assert camera.detector in engaged
    (anchor,) = anchors_of_channels(instrument, thermometer, REF)
    assert anchor.microscope is None
    assert anchor.label is not None and anchor.label.label == "air thermometer (degC)"


def test_a_channel_disengages_what_its_light_did_not_pass(
    records: tuple[spec.Instrument, AcquiredRecord, AcquiredRecord],
) -> None:
    """The path mikro draws of a channel is the instrument less what is disengaged on its anchor:
    every element named, and only those the light took engaged."""
    instrument, camera, _ = records
    graph = instrument_graph(instrument)
    for anchor in anchors_of_channels(instrument, camera, REF):
        assert anchor.microscope is not None
        states = {e.element: e.engaged for e in anchor.microscope.elements or ()}
        assert set(states) <= {element.id for element in graph.elements}
        assert any(engaged is False for engaged in states.values()), "nothing left out"
        assert any(engaged for engaged in states.values())


def test_the_instrument_is_every_element_and_every_edge(
    records: tuple[spec.Instrument, AcquiredRecord, AcquiredRecord],
) -> None:
    """Each cube an element (each slot of a swap one, in a group), edges between their ports."""
    instrument, _, _ = records
    graph = instrument_graph(instrument)
    ids = {element.id for element in graph.elements}
    for cube in instrument.cubes.values():
        if cube.swaps:
            (swap,) = cube.swaps.values()
            group = next(g for g in graph.groups or () if g.name == cube.name)
            assert set(group.elements) == {f"{cube.name}:{slot}" for slot in swap.slots}
        else:
            assert cube.name in ids
    for edge in graph.edges:
        assert edge.source_element_id in ids and edge.target_element_id in ids
        assert edge.id == f"{edge.source_element_id}->{edge.target_element_id}"


def test_a_plane_says_how_each_element_was_set(
    records: tuple[spec.Instrument, AcquiredRecord, AcquiredRecord],
) -> None:
    """The stage as lengths; a source's power and a camera's exposure in mikro's slots, with
    their units; a swap's alternatives engaged or not."""
    instrument, camera, _ = records
    plane = camera.planes[0]
    state = microscope_state(instrument, plane.state, camera.sample, REF)
    assert state.instrument == REF and state.stage is not None
    by_element = {e.element: e for e in state.elements or ()}
    sensor = by_element[camera.detector]
    assert sensor.exposure is not None and "ms" in str(sensor.exposure)
    powered = [e for e in by_element.values() if e.power is not None]
    assert powered and all("mW" in str(e.power) for e in powered)
    for cube in instrument.cubes.values():
        for swap in cube.swaps.values():
            engaged = [
                f"{cube.name}:{slot}"
                for slot in swap.slots
                if by_element[f"{cube.name}:{slot}"].engaged
            ]
            assert engaged == [f"{cube.name}:{plane.state[swap.name]}"]
    assert element_states(instrument, plane.state, camera.sample) == list(state.elements or ())
