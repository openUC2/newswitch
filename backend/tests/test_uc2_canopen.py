"""Moving, homing and stopping over CAN, through uc2canopen's own code, against a motor board that
answers and reports as the firmware of serial protocol 3 does (python-can's virtual bus)."""

from __future__ import annotations

import asyncio
import struct
import threading
from collections.abc import Callable
from itertools import count
from types import SimpleNamespace
from typing import Any

import pytest

from newswitch.instrument.options import AxisHoming, UC2CanBusConfig
from newswitch.managers.drivers.uc2 import canopen_bus
from newswitch.managers.drivers.uc2.canopen_bus import UC2CanBus
from newswitch.managers.drivers.uc2.motion import AxisReport, End, report_of
from newswitch.models.uc2 import HomingChanged, MotionDone, PositionUpdate, UC2Event
from newswitch.states.uc2 import UC2State

can = pytest.importorskip("can")
pytest.importorskip("uc2canopen")

CHANNELS = count()
NO_SUCH_OBJECT = 0x06020000


class MotorBoard:
    """A node with one motor (or several, with `subs`): it takes a command with the number that was
    written before it, and reports position, status and that number."""

    def __init__(
        self, channel: str, node: int = 11, protocol: int | None = 3, subs: tuple[int, ...] = ()
    ) -> None:
        self.node, self.protocol, self.subs = node, protocol, subs
        self.written: list[tuple[int, int, int]] = []
        self.values: dict[tuple[int, int], int] = {}
        self.at = {
            sub: SimpleNamespace(position=0, end=1, moving=False, id=255) for sub in range(4)
        }
        self.seconds = 0.03
        """How long a move takes."""
        self.switch: int | None = None
        """Where an end switch stops the motor."""
        self.finds_switch = True
        self.starts = True
        """False: it confirms a command and does nothing."""
        self.reports = True
        self._runs: dict[int, threading.Timer] = {}
        self._lock = threading.RLock()
        self._bus = can.Bus(interface="virtual", channel=channel)
        self._notifier = can.Notifier(self._bus, [self._hear], timeout=0.05)
        self._over = threading.Event()
        self._ticks = threading.Thread(target=self._tick)
        self._ticks.start()

    def close(self) -> None:
        self._over.set()
        self._ticks.join()
        for run in self._runs.values():
            run.cancel()
        self._notifier.stop()
        self._bus.shutdown()

    def _tick(self) -> None:
        while not self._over.wait(0.1):  # the board: every 0.5 s
            for sub in self.subs or (0,):
                self.report(sub)

    def report(self, sub: int = 0) -> None:
        with self._lock:
            at = self.at[sub]
            status = at.moving | at.end << 2
            if self.subs:
                frame = 0x480, struct.pack("<BBBBi", sub, status, at.id, 0x4D, at.position)
            else:
                frame = 0x180, struct.pack("<iBB", at.position, status, at.id)
            if self.reports:
                self._send(*frame)

    def _send(self, function: int, data: bytes) -> None:
        self._bus.send(
            can.Message(arbitration_id=function + self.node, data=data, is_extended_id=False)
        )

    def _hear(self, message: Any) -> None:  # noqa: ANN401 - a can.Message
        if message.arbitration_id != 0x600 + self.node:
            return
        kind, index, sub = struct.unpack_from("<BHB", message.data)
        if kind == 0x40:
            answer = struct.pack("<BHBI", 0x80, index, sub, NO_SUCH_OBJECT)
            if index == 0x250B and self.protocol is not None:
                answer = struct.pack("<BHBI", 0x4F, index, sub, self.protocol)
            self._send(0x580, answer)
            return
        size = 4 - ((kind >> 2) & 3)
        value = int.from_bytes(message.data[4 : 4 + size], "little", signed=size == 4)
        with self._lock:
            self.written.append((index, sub, value))
            self.values[index, sub] = value
            self._send(0x580, struct.pack("<BHBI", 0x60, index, sub, 0))
            if index == 0x2003:
                for axis in range(4):
                    if value & 1 << (axis + 4):
                        self.command(axis, self.at[axis].position, 2, seconds=0)
                    elif value & 1 << axis:
                        relative = not self.values[0x2007, axis + 1]
                        start = self.at[axis].position if relative else 0
                        self.command(axis, start + self.values[0x2000, axis + 1], 1)
            elif index == 0x2010:
                self.command(sub - 1, 0, 1 if self.finds_switch else 4)

    def command(
        self,
        sub: int,
        target: int,
        end: int,
        seconds: float | None = None,
        number: int | None = None,
    ) -> None:
        """Start a command, which ends as `end` at `target`; `number`: somebody else's."""
        with self._lock:
            if not self.starts:
                return
            if sub in self._runs:
                self._runs[sub].cancel()
            at = self.at[sub]
            at.id = self.values.pop((0x200F, sub + 1), 0) if number is None else number
            at.moving, at.end = True, 0
            self.report(sub)
            if self.switch is not None and target > self.switch:
                target, end = self.switch, 3

            def over() -> None:
                with self._lock:
                    at.position, at.end, at.moving = target, end, False
                    self.report(sub)

            seconds = self.seconds if seconds is None else seconds
            self._runs[sub] = threading.Timer(seconds, over)
            self._runs[sub].start()


@pytest.fixture
def connected(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Runs a scenario with a connected bus of 2 steps per um and its board."""

    def run(
        scenario: Callable[[UC2CanBus, MotorBoard, list[UC2Event]], Any],
        config: dict[str, Any] | None = None,
        **board: Any,  # noqa: ANN401 - of `MotorBoard`
    ) -> None:
        channel = f"uc2-{next(CHANNELS)}"
        real = can.interface.Bus
        monkeypatch.setattr(
            can.interface, "Bus", lambda **_: real(interface="virtual", channel=channel)
        )

        async def go() -> None:
            motors = MotorBoard(channel, **board)
            options = {"steps_per_um_x": 2, "sdo_timeout": 0.5, **(config or {})}
            bus = UC2CanBus(UC2State(), UC2CanBusConfig(interface="socketcan", **options))
            events: list[UC2Event] = []
            publish = bus._broker.publish
            monkeypatch.setattr(
                bus._broker, "publish", lambda event: (events.append(event), publish(event))
            )
            link = asyncio.create_task(bus.abackground())
            try:
                async with asyncio.timeout(20):
                    await scenario(bus, motors, events)
            finally:
                link.cancel()
                await asyncio.gather(link, return_exceptions=True)
                await asyncio.to_thread(motors.close)

        asyncio.run(go())

    return run


def test_what_a_node_reports() -> None:
    """One motor's report, one of several, and what is neither."""
    one = report_of(0x18B, struct.pack("<iBB", -5, 0x01, 17))
    assert one == AxisReport(node=11, sub=0, position=-5, moving=True, end=End.OPEN, command=17)
    # Of a node's third motor: at its target, homed, the plus side locked; and the bit that toggles
    several = report_of(0x48B, struct.pack("<BBBBi", 2, 0x80 | 0x20 | 0x02 | 1 << 2, 18, 0x4D, 9))
    assert several == AxisReport(11, 2, 9, False, End.REACHED, 18)
    assert report_of(0x48B, bytes(8)) is None  # a TPDO4 of something else
    assert report_of(0x70B, bytes(1)) is None


def test_a_move_ends_where_its_node_says(connected: Callable[..., None]) -> None:
    """Absolute and relative, each under a number of its own that is written before the command."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        assert await bus.amove_axis("X", 10, is_absolute=True) == 10
        assert await bus.amove_axis("X", -2.5) == 7.5
        assert await bus.aget_position("X") == 7.5
        objects = [index for index, _, _ in board.written]
        assert objects.count(0x2003) == 2 and objects.index(0x200F) < objects.index(0x2003)
        numbers = [value for index, _, value in board.written if index == 0x200F]
        assert len(set(numbers)) == 2 and all(16 <= number <= 254 for number in numbers)
        assert [e.position for e in events if isinstance(e, MotionDone)] == [10, 7.5]
        assert PositionUpdate("X", 0) in events  # where it was found

    connected(scenario)


def test_a_move_to_where_an_axis_rests_sends_nothing(connected: Callable[..., None]) -> None:
    """Of a tile's axes, those the tile does not change."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        board.at[0].position = 20
        await bus.amove_axis("X", 12, is_absolute=True)
        board.written.clear()
        assert await bus.amove_axis("X", 12, is_absolute=True) == 12
        assert board.written == []

    connected(scenario)


def test_an_end_switch_ends_a_move_as_an_error(connected: Callable[..., None]) -> None:
    """The axis stands still, but not where it was sent."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        board.switch = 15
        with pytest.raises(RuntimeError, match="axis X .*end switch.* at 15 steps"):
            await bus.amove_axis("X", 10, is_absolute=True)
        assert await bus.aget_position("X") == 7.5

    connected(scenario)


def test_a_stopped_move_is_an_error(connected: Callable[..., None]) -> None:
    """Stopped through this bus; the next move is not taken for stopped too."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        board.seconds = 30
        move = asyncio.create_task(bus.amove_axis("X", 10, is_absolute=True))
        while not board.at[0].moving:
            await asyncio.sleep(0.01)
        await bus.astop_axis("X")
        with pytest.raises(RuntimeError, match="stopped"):
            await move
        board.seconds = 0.03
        assert await bus.amove_axis("X", 10, is_absolute=True) == 10

    connected(scenario)


def test_a_cancelled_move_stops_the_axis(connected: Callable[..., None]) -> None:
    """Also one cancelled while it is being sent: the stop comes after the start."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        board.seconds = 30
        await bus.aget_position("X")
        for until in (0x2000, 0x2003):
            board.written.clear()
            move = asyncio.create_task(bus.amove_axis("X", 10, is_absolute=True))
            while until not in [index for index, _, _ in board.written]:
                await asyncio.sleep(0.001)
            move.cancel()
            with pytest.raises(asyncio.CancelledError):
                await move
            words = [value for index, _, value in board.written if index == 0x2003]
            assert words == [0x01, 0x10]

    connected(scenario)


def test_somebody_else_takes_an_axis_over(connected: Callable[..., None]) -> None:
    """A gamepad: the move is an error, and what the gamepad does goes on."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        board.seconds = 30
        move = asyncio.create_task(bus.amove_axis("X", 10, is_absolute=True))
        while not board.at[0].moving:
            await asyncio.sleep(0.01)
        board.command(0, -400, 1, number=0)
        with pytest.raises(RuntimeError, match="another command"):
            await move
        assert 0x10 not in [value for index, _, value in board.written if index == 0x2003]

    connected(scenario)


@pytest.mark.parametrize(
    ("fault", "problem"),
    [("starts", "did not start the command"), ("reports", "reports nothing any more")],
)
def test_a_node_that_goes_silent_is_an_error(
    connected: Callable[..., None], monkeypatch: pytest.MonkeyPatch, fault: str, problem: str
) -> None:
    """Said at once, not after the timeout of a move; and the axis is stopped."""
    monkeypatch.setattr(canopen_bus, "TAKEN_S", 0.3)

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        await bus.aget_position("X")
        monkeypatch.setattr(canopen_bus, "SILENT_S", 0.5)
        setattr(board, fault, False)
        with pytest.raises(RuntimeError, match=problem):
            await bus.amove_axis("X", 10, is_absolute=True)
        assert (0x2003, 0, 0x10) in board.written

    connected(scenario)


@pytest.mark.parametrize(("protocol", "word"), [(None, "old"), (4, "new")])
def test_a_node_of_another_protocol_is_not_moved(
    connected: Callable[..., None], protocol: int | None, word: str
) -> None:
    """It says so, instead of a move that seems never to end."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        for refused in (bus.amove_axis("X", 1), bus.ahome_axis("X"), bus.aget_position("X")):
            with pytest.raises(RuntimeError, match=f"firmware of node 11 is too {word}"):
                await refused
        assert board.written == []

    connected(scenario, protocol=protocol)


def test_an_axis_homes_and_is_at_0(connected: Callable[..., None]) -> None:
    """As its settings say, with the polarity the node stored where they say none; and again,
    though the node still reports the end of the first one."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        await bus.amove_axis("X", 10, is_absolute=True)
        for _ in range(2):
            events.clear()
            board.written.clear()
            await bus.ahome_axis("X")
            assert await bus.aget_position("X") == 0
            told = [event for event in events if isinstance(event, HomingChanged)]
            assert told == [HomingChanged("X", 1), HomingChanged("X", 2)]
            sent = {index: value for index, _, value in board.written}
            assert [sent[index] for index in range(0x2011, 0x2016)] == [900, 1, 20000, -7, 0xFF]
            assert board.written[-1] == (0x2010, 1, 1)

    connected(scenario, {"homing": {"X": AxisHoming(direction=1, speed=900, release=-7)}})


def test_a_homing_that_finds_no_switch_is_an_error(connected: Callable[..., None]) -> None:
    """The node says so."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        board.finds_switch = False
        with pytest.raises(RuntimeError, match="homing axis X .*no end switch"):
            await bus.ahome_axis("X")
        assert HomingChanged("X", 3) in events

    connected(scenario)


def test_the_objective_changer_homes_and_changes(connected: Callable[..., None]) -> None:
    """On a board with several motors: its fourth, and it is heard."""

    async def scenario(bus: UC2CanBus, board: MotorBoard, events: list[UC2Event]) -> None:
        await bus.aobjective_home()
        await bus.aobjective_move(2)
        status = await bus.aobjective_status()
        assert status.slot == 2 and status.position_steps == 700
        assert (0x2003, 0, 0x08) in board.written

    options = {"objective_node": 11, "objective_sub": 3, "objective_slot_positions_steps": (0, 700)}
    connected(scenario, options, subs=(1, 3))
