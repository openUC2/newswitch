"""The serial driver on UC2-REST and the board it simulates (`uc2rest.simulated`), which answers as
the firmware's ``DOCS/SERIAL_PROTOCOL.md`` says: a board that does not answer, or not as hoped, is an
error and never a position or a success."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from newswitch.instrument.options import UC2RestBusConfig
from newswitch.managers.drivers.uc2 import rest_bus
from newswitch.managers.drivers.uc2.rest_bus import UC2RestBus
from newswitch.models.uc2 import (
    BusError,
    ButtonPressed,
    EStopChanged,
    HomingChanged,
    MotionDone,
    ObjectiveInPlace,
    PositionUpdate,
    UC2Event,
)
from newswitch.states.uc2 import UC2State

pytest.importorskip("uc2rest")
from uc2rest.simulated import SimulatedBoard

Scenario = Callable[[UC2RestBus, SimulatedBoard, list[UC2Event]], Awaitable[None]]


def run(scenario: Scenario, board: SimulatedBoard | None = None, **options: Any) -> None:  # noqa: ANN401
    """`scenario` with a bus of 2 steps per um for X, its board, and the events that come."""
    port = board or SimulatedBoard()

    async def go() -> None:
        config = UC2RestBusConfig(steps_per_um_x=2, reconnect_backoff_initial_s=0.05, **options)
        bus = UC2RestBus(UC2State(), config.model_copy(update={"serialport": port}))
        events: list[UC2Event] = []

        async def listen() -> None:
            async for event in bus.subscribe():
                events.append(event)

        tasks = [asyncio.create_task(listen()), asyncio.create_task(bus.abackground())]
        try:
            await asyncio.wait_for(scenario(bus, port, events), 30)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(go())


async def until(condition: Callable[[], object]) -> None:
    """Wait for it, 5 s at most."""
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def sent(board: SimulatedBoard, task: str) -> list[dict[str, Any]]:
    """The requests of a task that the board got."""
    return [request for request in board.requests if request["task"] == task]


def of(events: list[UC2Event], kind: type) -> list[Any]:
    """The events of a kind."""
    return [event for event in events if isinstance(event, kind)]


def test_a_move_is_over_where_the_board_says_it_ended() -> None:
    """Absolute and relative, each by one request."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        assert await bus.amove_axis("X", 10, is_absolute=True) == 10
        assert await bus.amove_axis("x", 2.5) == 12.5
        assert await bus.aget_position("X") == 12.5
        assert board.axes[1].position == 25 and len(sent(board, "/motor_act")) == 2
        await until(lambda: len(of(events, MotionDone)) == 2)
        assert [(end.axis, end.position) for end in of(events, MotionDone)] == [
            ("X", 10),
            ("X", 12.5),
        ]

    run(scenario)


def test_where_the_axes_are_is_known_before_anything_moves() -> None:
    """The board is asked once it is connected: a move by some way starts from there."""
    parked = SimulatedBoard()
    parked.axes[1].position = 900

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await until(lambda: PositionUpdate(axis="X", position=450) in events)

    run(scenario, parked)


def test_a_moving_axis_says_where_it_is() -> None:
    """The board does so by itself, also for a motor that something else moves: it is never asked."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await until(lambda: bus.state.connected)
        asked = len(sent(board, "/motor_get"))
        await bus.amove_axis("X", 1000, is_absolute=True, speed=1000)
        on_the_way = [e.position for e in of(events, PositionUpdate) if 0 < e.position < 1000]
        assert len(on_the_way) >= 3 and on_the_way == sorted(on_the_way)
        assert len(sent(board, "/motor_get")) == asked

    run(scenario)


def test_a_move_into_an_end_switch_did_not_get_there() -> None:
    """It is an error, that says where the axis is."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        board.axes[1].guarded, board.axes[1].switches = True, [-1000, 400]
        with pytest.raises(RuntimeError, match=r"axis X did not get there: .*switch.* 400 steps"):
            await bus.amove_axis("X", 1000, is_absolute=True)
        assert await bus.aget_position("X") == 200

    run(scenario)


def test_a_stopped_move_did_not_get_there() -> None:
    """Stopped by `astop_axis`; cancelled, the board gets a stop."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        move = asyncio.create_task(bus.amove_axis("X", 5000, is_absolute=True))
        await until(lambda: board.axes[1].motion)
        await bus.astop_axis("X")
        with pytest.raises(RuntimeError, match="it was stopped"):
            await move
        for motion in (bus.amove_axis("X", 5000, is_absolute=True), bus.ahome_axis("X")):
            task = asyncio.ensure_future(motion)
            await until(lambda: board.axes[1].motion)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert board.axes[1].motion is None

    run(scenario)


def test_an_overdue_move_is_stopped() -> None:
    """After `move_timeout_s`."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        with pytest.raises(TimeoutError):
            await bus.amove_axis("X", 5000, is_absolute=True, speed=1000)
        assert board.axes[1].motion is None

    run(scenario, move_timeout_s=0.2)


def test_an_axis_homes_as_it_says() -> None:
    """By its own settings, else the bus's; its position is 0 then."""
    near = SimulatedBoard()
    near.axes[1].switches, near.axes[3].switches = [-400, 600], [-20000, 300]

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await bus.amove_axis("X", 100, is_absolute=True)
        await bus.ahome_axis("X")
        await bus.ahome_axis("z")
        assert await bus.aget_position("X") == 0
        first, second = (request["home"]["steppers"][0] for request in sent(board, "/home_act"))
        expected = {"stepperid": 1, "timeout": 2000, "speed": 9000, "direction": -1}
        assert first == first | expected | {"endstoppolarity": 0, "endoffset": 20}
        expected = {"stepperid": 3, "timeout": 90_000, "speed": 15000, "direction": 1}
        assert second == second | expected | {"endoffset": 0}
        assert "endstoppolarity" not in second  # the board would keep it, for its end switch too
        await until(lambda: len(of(events, HomingChanged)) == 4)
        said = [(event.axis, event.status) for event in of(events, HomingChanged)]
        assert said == [("X", 1), ("X", 2), ("Z", 1), ("Z", 2)]
        assert [e.position for e in of(events, MotionDone) if e.axis == "X"][-1] == 0

    own = {"direction": -1, "speed": 9000, "timeout_ms": 2000, "polarity": 0, "release": 20}
    run(scenario, near, homing={"X": own}, home_timeout_s=90)


def test_a_homing_that_finds_no_switch_is_an_error() -> None:
    """And said to be one."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        with pytest.raises(RuntimeError, match="homing axis X did not get there: no end switch"):
            await bus.ahome_axis("X")
        await until(lambda: len(of(events, HomingChanged)) == 2)
        assert [event.status for event in of(events, HomingChanged)] == [1, 3]

    run(scenario, home_timeout_s=0.1)


def test_a_board_that_does_not_know_a_position_says_none() -> None:
    """Not position 0: the motor's own board is gone, or the whole board is silent."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await bus.amove_axis("X", 25, is_absolute=True)
        del board.nodes[11]
        with pytest.raises(RuntimeError, match="does not say where axis X is"):
            await bus.aget_position("X")
        board.silent = True
        with pytest.raises(Exception, match="did not answer"):
            await bus.aget_position("Z")

    run(scenario)


def test_a_board_older_than_the_protocol_moves_nothing_but_can_be_flashed() -> None:
    """It is said what is wrong; what the board is, is known."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        with pytest.raises(RuntimeError, match=r"v2026\.1\.0.* not speak serial protocol 3.*flash"):
            await bus.amove_axis("X", 10)
        found = await bus.aidentify()
        assert found is not None and (found.kind, found.firmware) == ("master", "v2026.1.0")
        assert await bus.ascan_nodes() == []
        assert bus.state.board == found and not bus.state.connected
        await until(lambda: of(events, BusError))
        assert not sent(board, "/motor_act")

    run(scenario, SimulatedBoard(protocol=None))


def test_a_node_older_than_the_protocol_is_named() -> None:
    """The others move."""
    old = SimulatedBoard()
    old.nodes[11] = 2

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        assert await bus.amove_axis("Z", 10) == 10
        assert "node 11 does not speak serial protocol 3" in bus.state.last_error
        assert [event.message for event in of(events, BusError)] == [bus.state.last_error]
        with pytest.raises(Exception, match="node 11 does not answer"):
            await bus.amove_axis("X", 10, is_absolute=True)

    run(scenario, old)


def test_what_the_board_says_unasked_is_passed_on() -> None:
    """A gamepad moved an axis, the emergency stop, a button."""

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await bus.aget_position("X")
        board.drive(1, 50)
        board.event("estop", active=1)
        board.event("message", key=1, data=7)
        await until(lambda: of(events, ButtonPressed))
        assert of(events, PositionUpdate)[-1] == PositionUpdate(axis="X", position=25)
        assert of(events, EStopChanged) == [EStopChanged(active=True)] and bus.state.estop_active
        assert of(events, ButtonPressed) == [ButtonPressed(key="1", data=7)]
        board.event("estop", active=0)
        await until(lambda: not bus.state.estop_active)
        # The stop of a FRAME is at its GPIO node; a collision alone is none.
        board.event("gpio", node=60, estop=1, trip=0)
        await until(lambda: bus.state.estop_active)
        board.event("gpio", node=60, estop=0, trip=1)
        board.event("gpio", node=60, estop=0, trip=0)
        await until(lambda: len(of(events, EStopChanged)) == 4)
        said = [event.active for event in of(events, EStopChanged)]
        assert said == [True, False, True, False] and not bus.state.estop_active

    run(scenario)


def test_an_unplugged_board_is_found_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """UC2-REST does not reconnect by itself."""
    monkeypatch.setattr(rest_bus, "LINK_CHECK_S", 0.05)

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await bus.amove_axis("X", 10, is_absolute=True)
        again = SimulatedBoard()
        bus.config = bus.config.model_copy(update={"serialport": again})
        board.unplug()
        await until(lambda: not bus.state.connected)
        assert await bus.aget_position("X") == 0
        assert "is gone" in of(events, BusError)[0].message and bus.state.connected
        await bus.amove_axis("X", 5, is_absolute=True)
        assert again.axes[1].position == 10

    run(scenario)


def test_the_objective_changer_is_axis_a() -> None:
    """Its slots are the ones the description states."""
    changer = SimulatedBoard()
    changer.axes[0].switches = [-300, 5000]

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await bus.aobjective_move(2)
        status = await bus.aobjective_status()
        assert (status.slot, status.position_steps, board.axes[0].position) == (2, 700, 700)
        with pytest.raises(ValueError, match="slot 3 out of range"):
            await bus.aobjective_move(3)
        await bus.aobjective_home()
        (homing,) = sent(board, "/home_act")
        assert homing["home"]["steppers"][0]["stepperid"] == 0
        assert homing["home"]["steppers"][0]["direction"] == -1
        assert "endstoppolarity" not in homing["home"]["steppers"][0]
        assert (await bus.aobjective_status()).slot == 1

    run(scenario, changer, objective_slot_positions_steps=[100, 700])


def test_the_board_says_which_objective_is_in_place() -> None:
    """From the start on: whoever turned the changer before, newswitch does not guess."""
    changer = SimulatedBoard()
    changer.axes[0].position = 700

    async def scenario(bus: UC2RestBus, board: SimulatedBoard, events: list[UC2Event]) -> None:
        await until(lambda: of(events, ObjectiveInPlace))
        assert of(events, ObjectiveInPlace) == [ObjectiveInPlace(slot=2)]
        await bus.amove_axis("A", 400, is_absolute=True)  # between two slots
        await bus.amove_axis("A", 100, is_absolute=True)
        await until(lambda: of(events, ObjectiveInPlace)[-1].slot == 1)
        # It may say so twice, on the way and at the end; between the slots it says nothing.
        assert {event.slot for event in of(events, ObjectiveInPlace)[1:]} == {1}

    run(scenario, changer, objective_slot_positions_steps=[100, 700])
