"""Homing, moving and asking for a position over the serial link, through UC2-REST's own code: a
board that does not answer, or not as hoped, is an error and never a position or a success."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from newswitch.instrument.options import UC2RestBusConfig
from newswitch.managers.drivers.uc2 import rest_bus
from newswitch.managers.drivers.uc2.replies import homings_of
from newswitch.managers.drivers.uc2.rest_bus import UC2RestBus
from newswitch.models.uc2 import HomingChanged, MotionDone
from newswitch.states.uc2 import UC2State

pytest.importorskip("uc2rest")

SILENT = "No response received"


class Board:
    """A board behind UC2-REST: `home.Home` is the library's, what it posts ends here."""

    def __init__(self, bus: UC2RestBus) -> None:
        """Every motor at 0; it answers, and moves reach their target."""
        from uc2rest.home import Home

        self.bus = bus
        self.steps = {0: 0, 1: 0, 2: 0, 3: 0}
        self.posted: list[tuple[str, dict[str, Any]]] = []
        self.stopped: list[str] = []
        self.answers = True
        self.reaches = True
        self.on_home: Callable[[], None] = lambda: None
        motor = SimpleNamespace(motorAxisOrder=[0, 1, 2, 3])
        self.sync = SimpleNamespace(post_json=self.post_json, motor=motor)
        self.sync.home = Home(self.sync)

    def post_json(self, path: str, payload: dict[str, Any], **_: Any) -> Any:  # noqa: ANN401
        """The answer to a message, as UC2-REST hands it on."""
        self.posted.append((path, payload))
        if path == "/home_act":
            self.on_home()
            return 1
        if not self.answers:
            return SILENT
        steppers = [{"stepperid": i, "position": at} for i, at in self.steps.items()]
        return [{"motor": {"steppers": steppers}, "qid": 1}]

    async def call(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        """As UC2-REST's asyncio client does it."""
        return await asyncio.to_thread(fn, *args, **kwargs)

    async def move_axis(self, axis: str, steps: int, is_absolute: bool, **_: Any) -> Any:  # noqa: ANN401
        """A move that gets there, or one nothing is heard of."""
        stepper = "AXYZ".index(axis)
        if not self.reaches:
            return SILENT
        self.steps[stepper] = steps if is_absolute else self.steps[stepper] + steps
        return [{"return": 1}]

    async def stop(self, axis: str) -> None:
        """Note it."""
        self.stopped.append(axis)

    def says(self, data: dict[str, Any]) -> Callable[[], None]:
        """What the pump does with a ``home`` message, from UC2-REST's thread."""

        def say() -> None:
            for one in homings_of(data):
                assert one.letter is not None
                self.bus._broker.publish_threadsafe(HomingChanged(one.letter, one.phase))

        return say


def run(scenario: Callable[[UC2RestBus, Board], Any], **options: Any) -> None:  # noqa: ANN401
    """`scenario` with a connected bus of 2 steps per um and its board."""

    async def go() -> None:
        config = UC2RestBusConfig(steps_per_um_x=2, steps_per_um_z=2, **options)
        bus = UC2RestBus(UC2State(), config)
        bus._broker.bind_loop()
        board = Board(bus)
        bus._client = board  # type: ignore[assignment]
        bus._connected.set()
        await scenario(bus, board)

    asyncio.run(go())


@pytest.mark.parametrize(("axis", "stepper"), [("X", 1), ("z", 3), ("A", 0)])
def test_an_axis_homes_by_its_number(axis: str, stepper: int) -> None:
    """UC2-REST refuses the letter; the board gets as long as the bus allows."""

    async def scenario(bus: UC2RestBus, board: Board) -> None:
        board.on_home = board.says({"steppers": [{"axis": stepper, "pos": 0, "isDone": 1}]})
        await asyncio.wait_for(bus.ahome_axis(axis), 5)
        ((path, payload),) = board.posted
        (sent,) = payload["home"]["steppers"]
        assert path == "/home_act" and sent["stepperid"] == stepper and sent["timeout"] == 30_000
        assert board.stopped == []

    run(scenario)


def test_only_its_own_end_ends_a_homing() -> None:
    """Not that the command was taken, not that it goes on, not another axis."""

    async def scenario(bus: UC2RestBus, board: Board) -> None:
        homing = asyncio.create_task(bus.ahome_axis("X"))
        while not board.posted:
            await asyncio.sleep(0.01)
        for status in (HomingChanged("X", 1), HomingChanged("Y", 2)):
            bus._broker.publish(status)
            await asyncio.sleep(0.15)
            assert not homing.done()
        bus._broker.publish(HomingChanged("X", 2))
        await asyncio.wait_for(homing, 5)

    run(scenario)


def test_a_homing_that_fails_or_never_ends_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never ending, the axis is stopped."""
    monkeypatch.setattr(rest_bus, "HOMING_GRACE_S", 0.2)

    async def scenario(bus: UC2RestBus, board: Board) -> None:
        board.on_home = board.says({"stepperid": 1, "state": 3})
        with pytest.raises(RuntimeError, match="axis X failed"):
            await bus.ahome_axis("X")
        board.on_home = lambda: None
        with pytest.raises(TimeoutError, match="did not say"):
            await bus.ahome_axis("X")
        assert board.stopped == ["X"]

    run(scenario, home_timeout_s=0.1)


def test_a_cancelled_homing_stops_the_axis() -> None:
    """On the board, not only here."""

    async def scenario(bus: UC2RestBus, board: Board) -> None:
        homing = asyncio.create_task(bus.ahome_axis("X"))
        while not board.posted:
            await asyncio.sleep(0.01)
        homing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await homing
        assert board.stopped == ["X"]

    run(scenario)


def test_a_silent_board_has_no_position() -> None:
    """Not position 0."""

    async def scenario(bus: UC2RestBus, board: Board) -> None:
        board.steps[1] = 50
        assert await bus.aget_position("X") == 25
        board.answers = False
        with pytest.raises(RuntimeError, match="does not say where axis X is"):
            await bus.aget_position("X")

    run(scenario)


def test_a_move_counts_once_the_board_says_it_is_there() -> None:
    """Absolute and relative; else it is an error, the axis is stopped and no end is announced."""

    async def scenario(bus: UC2RestBus, board: Board) -> None:
        ends: list[float] = []
        bus._broker.publish = lambda event: (  # type: ignore[method-assign]
            ends.append(event.position) if isinstance(event, MotionDone) else None
        )
        assert await bus.amove_axis("X", 10, is_absolute=True) == 10
        assert await bus.amove_axis("X", 2.5) == 12.5
        assert ends == [10, 12.5] and board.stopped == []
        board.reaches = False
        with pytest.raises(RuntimeError, match=r"at 12.5, not at 40 .*No response"):
            await bus.amove_axis("X", 40, is_absolute=True)
        assert ends == [10, 12.5] and board.stopped == ["X"]

    run(scenario)
