"""CANopen backend for the UC2 bus, built on the ``uc2canopen`` library.

Preferred transport for openUC2 hardware (faster and multi-node). Each
physical board is a CAN node; this adapter owns the axis/peripheral →
node-id map and the micrometer ↔ step conversion. The blocking
``uc2canopen`` client is driven through its asyncio facade
(``uc2canopen.aio.AsyncUC2Client``), which runs SDO transfers off-loop and
bridges heartbeats onto the event loop. What a motor node reports of its axes is
read here (`motion`): uc2canopen knows the reports of older firmware only.

Requires the optional dependency ``uc2canopen>=0.2.0`` (install the
``uc2`` extra).
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from newswitch.instrument.hardware import Firmware
from newswitch.instrument.options import AxisHoming, UC2CanBusConfig
from newswitch.managers.drivers.uc2 import canopen_sdo, motion
from newswitch.managers.drivers.uc2 import firmware as fw
from newswitch.managers.drivers.uc2.event_broker import UC2EventBroker
from newswitch.managers.drivers.uc2.motion import AxisReport, End
from newswitch.managers.drivers.uc2.replies import GalvoFlags, ObjectiveStatus, accept
from newswitch.models.uc2 import (
    BusError,
    HomingChanged,
    MotionDone,
    NodeSeen,
    PositionUpdate,
    UC2Event,
    UC2Node,
)
from newswitch.states.uc2 import UC2State

if TYPE_CHECKING:  # pragma: no cover
    from uc2canopen.aio import AsyncUC2Client

logger = logging.getLogger(__name__)


#: How long a node may take to start a command it was sent.
TAKEN_S = 2.0

#: How long a node may say nothing of an axis: it reports each at least once a second.
SILENT_S = 3.0

#: The polarity that has a node use the one it stored. (Any other it stores.)
STORED_POLARITY = 0xFF


class UC2CanBus:
    """UC2BusManager implementation speaking CANopen via uc2canopen."""

    state: UC2State
    keeps_firmware = True
    has_port_board = False

    def __init__(
        self,
        state: UC2State,
        config: UC2CanBusConfig | None = None,
        firmware: Firmware | None = None,
    ) -> None:
        """Initialize the CAN transport with shared bus state (no I/O yet)."""
        self.state = state
        self.config = config or UC2CanBusConfig()
        self.firmware = firmware
        self._broker = UC2EventBroker()
        self._client: AsyncUC2Client | None = None
        # What each axis, by its node and sub-axis, reported last, and when; who waits for more.
        self._reports: dict[tuple[int, int], AxisReport] = {}
        self._heard_at: dict[tuple[int, int], float] = {}
        self._waiting: defaultdict[tuple[int, int], list[asyncio.Queue[AxisReport]]] = defaultdict(
            list
        )
        # The number of the last command, and those of the stops sent since an axis was started.
        self._command = motion.LAST_COMMAND
        self._stops: dict[tuple[int, int], int] = {}
        # One command after the other to each node, and the protocol each speaks.
        self._sending: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._protocols: dict[int, int] = {}
        # When each axis's position was last passed on (`_due`).
        self._last_passed: dict[str, float] = {}
        self._connected = asyncio.Event()
        self._objective_slot = 1

    # -- mapping helpers ---------------------------------------------------------

    def node_for_axis(self, axis: str) -> int:
        """Return the CAN node id serving a stage axis."""
        nodes = {
            "X": self.config.node_x,
            "Y": self.config.node_y,
            "Z": self.config.node_z,
            "A": self.config.node_a,
        }
        return nodes[axis.upper()]

    def sub_for_axis(self, axis: str) -> int:
        """Return the sub-axis index of a stage axis on its node."""
        subs = {
            "X": self.config.sub_x,
            "Y": self.config.sub_y,
            "Z": self.config.sub_z,
            "A": self.config.sub_a,
        }
        return subs[axis.upper()]

    def axis_for_node(self, node_id: int, sub: int = 0) -> str | None:
        """Return the stage axis served by a CAN (node id, sub-axis), if any."""
        for axis in ("X", "Y", "Z", "A"):
            if self.node_for_axis(axis) == node_id and self.sub_for_axis(axis) == sub:
                return axis
        return None

    def scale_for_axis(self, axis: str) -> float:
        """Return steps-per-micrometer (steps-per-degree for A) of an axis."""
        scales = {
            "X": self.config.steps_per_um_x,
            "Y": self.config.steps_per_um_y,
            "Z": self.config.steps_per_um_z,
            "A": self.config.steps_per_deg_a,
        }
        return scales[axis.upper()]

    def to_steps(self, axis: str, value: float) -> int:
        """Convert micrometers (degrees for A) into hardware steps."""
        return round(value * self.scale_for_axis(axis))

    def to_units(self, axis: str, steps: float) -> float:
        """Convert hardware steps into micrometers (degrees for A)."""
        return steps / self.scale_for_axis(axis)

    def homing_for_axis(self, axis: str) -> AxisHoming:
        """How an axis homes: its own settings over the home_* defaults."""
        own = next(
            (how for name, how in self.config.homing.items() if name.upper() == axis.upper()),
            AxisHoming(),
        )
        return AxisHoming(
            direction=self.config.home_direction if own.direction is None else own.direction,
            speed=own.speed or self.config.home_speed_steps,
            timeout_ms=own.timeout_ms or self.config.home_timeout_ms,
            release=own.release,
            polarity=own.polarity,
        )

    # -- lifecycle ------------------------------------------------------------------

    async def abackground(self) -> None:
        """Keep the CAN link alive: connect, pump events, reconnect with backoff.

        Transport errors never kill the agent — they surface as `BusError`
        events + `UC2State.last_error`, and the link is retried with
        exponential backoff (capped) until the task is cancelled.
        """
        backoff = self.config.reconnect_backoff_initial_s
        while True:
            try:
                await self._connect_and_pump()
                backoff = (
                    self.config.reconnect_backoff_initial_s
                )  # normal exit (never happens today, pump is endless)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - whatever ended the link: it is said, and retried
                self.state.last_error = str(exc)
                self._broker.publish(BusError(message=str(exc)))
                logger.warning("UC2 CAN bus error: %s — reconnecting in %.0f s", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, self.config.reconnect_backoff_max_s)

    async def _connect_and_pump(self) -> None:
        """One connection lifetime: open the bus, translate events until failure."""
        try:
            from uc2canopen.aio import AsyncUC2Client, HeartbeatEvent
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "uc2canopen is not installed; install newswitch with the 'uc2' "
                "extra (uv pip install -e '.[uc2]') or pip install uc2canopen."
            ) from exc

        self._broker.bind_loop()
        client = await AsyncUC2Client.create(
            interface=self.config.interface,
            channel=self.config.channel,
            port=self.config.port,
            bitrate=self.config.bitrate,
            sdo_timeout=self.config.sdo_timeout,
        )
        self._client = client
        self._protocols.clear()
        loop = asyncio.get_running_loop()

        def heard(message: Any) -> None:  # noqa: ANN401 - a can.Message, on the notifier's thread
            report = motion.report_of(message.arbitration_id, bytes(message.data))
            if report is not None:
                with suppress(RuntimeError):  # the loop is closed: shutting down
                    loop.call_soon_threadsafe(self._heard, report)

        client.sync._notifier.add_listener(heard)
        self.state.connected = True
        self.state.transport = "canopen"
        self._connected.set()
        logger.info("UC2 CAN bus connected (%r)", client.sync)

        try:
            async for event in client.events():
                if isinstance(event, HeartbeatEvent):
                    if event.nmt_state == 0:  # it has started: with other firmware, maybe
                        self._protocols.pop(event.node_id, None)
                    if event.node_id not in self.state.nodes_online:
                        self.state.nodes_online = sorted(
                            set(self.state.nodes_online) | {event.node_id}
                        )
                    self._broker.publish(NodeSeen(node_id=event.node_id, nmt_state=event.nmt_state))
        finally:
            self.state.connected = False
            self._connected.clear()
            self._client = None
            await client.aclose()

    def _may_move(self, what: str) -> None:
        """Refuse a motion command when the board's motion is disabled (``allow_motion: false``).

        Raises:
            PermissionError: It is.
        """
        if not self.config.allow_motion:
            raise PermissionError(
                f"{what}: motion is disabled on this board (allow_motion: false); nothing was sent"
            )

    def _heard(self, report: AxisReport) -> None:
        """Take a node's report of an axis: to who waits for it, and as an event."""
        key = (report.node, report.sub)
        before = self._reports.get(key)
        self._reports[key] = report
        self._heard_at[key] = asyncio.get_running_loop().time()
        for reports in self._waiting[key]:
            reports.put_nowait(report)
        axis = self.axis_for_node(*key)
        if axis is None:
            return
        position = self.to_units(axis, report.position)
        if before is not None and before.moving and not report.moving:
            self._broker.publish(MotionDone(axis=axis, position=position))
        elif self._due(axis, report.moving):
            self._broker.publish(PositionUpdate(axis=axis, position=position))

    def _due(self, axis: str, running: bool) -> bool:
        """Whether a position report of a moving axis is passed on now: at most every
        `position_update_min_interval_s`. One of an axis at rest always is (it stopped there, or
        it changed while standing still)."""
        now = asyncio.get_running_loop().time()
        if (
            running
            and now - self._last_passed.get(axis, -1e9) < self.config.position_update_min_interval_s
        ):
            return False
        self._last_passed[axis] = now
        return True

    async def _require_client(self, timeout: float = 30.0) -> AsyncUC2Client:
        """Wait for the background connection and return the async client."""
        try:
            await asyncio.wait_for(self._connected.wait(), timeout=timeout)
        except TimeoutError:
            raise RuntimeError(
                "UC2 CAN bus is not connected — the background task is not "
                "running, or the CAN adapter/hardware is unreachable "
                f"(last error: {self.state.last_error or 'none'})."
            ) from None
        assert self._client is not None
        return self._client

    # -- stage ---------------------------------------------------------------------

    async def amove_axis(
        self,
        axis: str,
        target: float,
        is_absolute: bool = False,
        speed: float | None = None,
        acceleration: float | None = None,
    ) -> float:
        """Move one axis, and return where its node says it got to.

        Raises:
            RuntimeError: It did not get there: stopped, at an end switch, ... (`_run`).
        """
        self._may_move("amove_axis")
        speed_steps = int(abs((speed or self.config.default_speed) * self.scale_for_axis(axis)))
        end = await self._move(
            self.node_for_axis(axis),
            self.sub_for_axis(axis),
            f"axis {axis}",
            steps=self.to_steps(axis, target),
            speed=max(speed_steps, 1),
            acceleration=int(acceleration or 0),
            is_absolute=is_absolute,
        )
        return self.to_units(axis, end.position)

    async def _move(
        self,
        node: int,
        sub: int,
        what: str,
        steps: int,
        speed: int,
        acceleration: int = 0,
        is_absolute: bool = True,
    ) -> AxisReport:
        """Move a motor, and wait until it is there (`_run`)."""
        at = await self._report(node, sub)
        if is_absolute and not at.moving and at.position == steps:
            return at  # already there: saves the seven objects of a move, some 0.1 s

        async def start(client: AsyncUC2Client) -> None:
            await client.move(
                axis=sub,
                position=steps,
                speed=speed,
                acceleration=acceleration,
                is_absolute=is_absolute,
                node_id=node,
            )

        return await self._run(node, sub, what, start, self.config.move_timeout_s)

    async def _run(
        self,
        node: int,
        sub: int,
        what: str,
        start: Callable[[AsyncUC2Client], Awaitable[None]],
        timeout: float,
    ) -> AxisReport:
        """`start` a command on a motor, and wait for the report that says it got there.

        The command has a number of its own, which the node's reports then name: neither the end
        of an earlier command nor of somebody else's is taken for its own. Cancelled, overdue or
        not heard of, the motor is stopped.

        Raises:
            RuntimeError: It did not get there, its node's firmware is too old, or it is silent.
            TimeoutError: It is not over after `timeout` seconds.
        """
        client = await self._require_client()
        await self._report(node, sub)  # so that `_send` knows the number of its last command
        key = (node, sub)
        reports: asyncio.Queue[AxisReport] = asyncio.Queue()
        self._waiting[key].append(reports)
        try:
            async with asyncio.timeout(timeout):
                # Shielded: a command is sent as a whole, and stopped after.
                command = await asyncio.shield(self._send(client, key, start))
                report = await self._ended(key, command, reports)
        except BaseException as exc:
            with suppress(Exception):
                await asyncio.shield(self._stop(client, key))
            if isinstance(exc, TimeoutError):
                raise TimeoutError(f"{what}: not over after {timeout:g} s; stopped") from exc
            raise
        finally:
            self._waiting[key].remove(reports)
        if report.command not in (command, self._stops.get(key)):
            why = (
                "its board has started again"
                if report.command == motion.RESTARTED
                else "another command (a gamepad's, say) took it over"
            )
        elif report.end is not End.REACHED:
            why = motion.PROBLEMS[report.end]
        else:
            return report
        raise RuntimeError(f"{what} did not get there: {why}, at {report.position} steps")

    async def _send(
        self,
        client: AsyncUC2Client,
        key: tuple[int, int],
        start: Callable[[AsyncUC2Client], Awaitable[None]],
        is_stop: bool = False,
    ) -> int:
        """Send a command to a motor under a number none of its reports has yet: the number."""
        node, sub = key
        async with self._sending[node]:
            reported = self._reports.get(key)
            command = self._command
            while command == self._command or (reported and command == reported.command):
                command = motion.FIRST_COMMAND if command >= motion.LAST_COMMAND else command + 1
            self._command = command
            self._stops.pop(key, None)
            if is_stop:
                self._stops[key] = command
            await asyncio.to_thread(
                client.sync._sdo.write_u8, node, motion.COMMAND_NUMBER, sub + 1, command
            )
            await start(client)
        return command

    async def _stop(self, client: AsyncUC2Client, key: tuple[int, int]) -> None:
        """Stop a motor. What it was doing then ends as stopped, not as replaced (`_ended`)."""

        async def stop(client: AsyncUC2Client) -> None:
            await client.stop(axis=key[1], node_id=key[0])

        await self._send(client, key, stop, is_stop=True)

    async def _ended(
        self, key: tuple[int, int], command: int, reports: asyncio.Queue[AxisReport]
    ) -> AxisReport:
        """The report that ends `command`: its own, that of a stop, or one of another command.

        Raises:
            RuntimeError: The node reports nothing any more, or never started the command.
        """
        loop = asyncio.get_running_loop()
        sent, taken = loop.time(), False
        while True:
            try:
                report = await asyncio.wait_for(reports.get(), SILENT_S)
            except TimeoutError:
                raise RuntimeError(f"node {key[0]} reports nothing any more") from None
            if report.command in (command, self._stops.get(key)):
                taken = True
                if report.end is not End.OPEN:
                    return report
            elif taken:
                return report
            elif loop.time() - sent > TAKEN_S:
                raise RuntimeError(f"node {key[0]} did not start the command")

    async def _report(self, node: int, sub: int) -> AxisReport:
        """What a motor reported last; waited for, when that was a while ago.

        Raises:
            RuntimeError: It reports nothing, or its node's firmware is too old.
        """
        await self._require_protocol(await self._require_client(), node)
        key = (node, sub)
        now = asyncio.get_running_loop().time()
        if now - self._heard_at.get(key, -1e9) < SILENT_S:
            return self._reports[key]
        reports: asyncio.Queue[AxisReport] = asyncio.Queue()
        self._waiting[key].append(reports)
        try:
            return await asyncio.wait_for(reports.get(), SILENT_S)
        except TimeoutError:
            raise RuntimeError(
                f"node {node} reports no motor {sub}: is it on the bus, and a motor board?"
            ) from None
        finally:
            self._waiting[key].remove(reports)

    async def _require_protocol(self, client: AsyncUC2Client, node: int) -> None:
        """Refuse a node whose firmware speaks another protocol: it would move, but nobody here
        could tell when, or whether, it got there.

        Raises:
            RuntimeError: It does.
        """
        from uc2canopen.sdo import SdoError

        if node not in self._protocols:
            try:
                spoken = await asyncio.to_thread(
                    client.sync._sdo.read_u8, node, motion.NODE_PROTOCOL, 0
                )
            except SdoError as exc:
                if not exc.abort_code:  # no answer
                    raise
                spoken = motion.PROTOCOL - 1  # it has no such object
            self._protocols[node] = spoken
        spoken = self._protocols[node]
        if spoken != motion.PROTOCOL:
            raise RuntimeError(
                f"the firmware of node {node} is too {'old' if spoken < motion.PROTOCOL else 'new'}: "
                f"newswitch needs one with serial protocol {motion.PROTOCOL}; nothing was sent"
            )

    async def astop_axis(self, axis: str) -> None:
        """Stop one axis via the motor command word."""
        client = await self._require_client()
        await self._stop(client, (self.node_for_axis(axis), self.sub_for_axis(axis)))

    async def ahome_axis(self, axis: str) -> None:
        """Home one axis, as its homing settings say, and wait until it is.

        Raises:
            RuntimeError: It did not home: no end switch in time, stopped, ... (`_run`).
        """
        self._may_move("ahome_axis")
        self._broker.publish(HomingChanged(axis=axis.upper(), status=1))
        try:
            await self._home(
                self.node_for_axis(axis),
                self.sub_for_axis(axis),
                f"homing axis {axis}",
                self.homing_for_axis(axis),
            )
        except BaseException:
            self._broker.publish(HomingChanged(axis=axis.upper(), status=3))
            raise
        self._broker.publish(HomingChanged(axis=axis.upper(), status=2))

    async def _home(self, node: int, sub: int, what: str, homing: AxisHoming) -> AxisReport:
        """Home a motor, and wait until it is (`_run`)."""
        from uc2canopen.od import OD

        assert homing.timeout_ms is not None  # `homing_for_axis` fills it in
        timeout_ms = homing.timeout_ms
        polarity = STORED_POLARITY if homing.polarity is None else homing.polarity

        async def start(client: AsyncUC2Client) -> None:
            sdo = client.sync._sdo
            await asyncio.to_thread(
                sdo.write_u8, node, OD.HOMING_ENDSTOP_POLARITY, sub + 1, polarity
            )
            if homing.release is not None:
                await asyncio.to_thread(
                    sdo.write_i32, node, OD.HOMING_ENDSTOP_RELEASE, sub + 1, homing.release
                )
            await client.home(
                axis=sub,
                speed=homing.speed,
                direction=homing.direction,
                timeout_ms=timeout_ms,
                node_id=node,
            )

        return await self._run(node, sub, what, start, timeout_ms / 1000.0 + 10.0)

    async def aget_position(self, axis: str) -> float:
        """Where one axis is, as its node reported last."""
        report = await self._report(self.node_for_axis(axis), self.sub_for_axis(axis))
        return self.to_units(axis, report.position)

    # -- bus / fleet --------------------------------------------------------------

    async def ascan_nodes(self, timeout: float = 3.0) -> list[UC2Node]:
        """The online CAN nodes (heard for `timeout` seconds), each asked what it runs."""
        client = await self._require_client()
        ids = sorted(await client.scan_nodes(timeout=timeout))
        self.state.nodes_online = sorted(set(self.state.nodes_online) | set(ids))

        def identities() -> list[UC2Node]:
            attached = canopen_sdo.attach(client.sync, self.config.sdo_timeout)
            try:
                return [
                    fw.wanting(
                        fw.node_from_scan(canopen_sdo.read_identity(attached, can_id)),
                        self.firmware,
                    )
                    for can_id in ids
                ]
            finally:
                attached.detach()

        return await asyncio.to_thread(identities)

    async def aidentify(self) -> UC2Node | None:
        """None: on socketcan no board is on a port, only CAN nodes."""
        return None

    # -- firmware ----------------------------------------------------------------

    async def aflash_board(self, image: fw.FirmwareImage, report: fw.Report) -> None:
        """No board is on a port of a CAN bus: flash a master over its own USB (transport rest)."""
        raise RuntimeError(
            "a canopen bus has no board on a port: flash the master over its USB (transport: rest)"
        )

    async def aflash_node(self, can_id: int, image: fw.FirmwareImage, report: fw.Report) -> None:
        """Send `image` to a node's OTA over SDO; it reboots into it."""
        client = await self._require_client()
        loop = asyncio.get_running_loop()
        data = await asyncio.to_thread(image.path.read_bytes)

        def progress(percent: int) -> None:
            loop.call_soon_threadsafe(report, f"sending {image.path.name}", percent)

        def send() -> None:
            attached = canopen_sdo.attach(client.sync, max(self.config.sdo_timeout, 5.0))
            try:
                canopen_sdo.flash_node(attached, can_id, data, progress)
            finally:
                attached.detach()

        await asyncio.to_thread(send)
        self._protocols.pop(can_id, None)

    # -- objective changer ---------------------------------------------------------

    async def aobjective_move(self, slot: int) -> None:
        """Drive the objective motor node to the calibrated slot position."""
        self._may_move("aobjective_move")
        positions = self.config.objective_slot_positions_steps
        if not 1 <= slot <= len(positions):
            raise ValueError(f"Objective slot {slot} out of range 1..{len(positions)}")
        await self._move(
            self.config.objective_node,
            self.config.objective_sub,
            "the objective changer",
            steps=positions[slot - 1],
            speed=self.config.objective_speed_steps,
        )
        self._objective_slot = slot

    async def aobjective_home(self) -> None:
        """Home the objective motor node."""
        self._may_move("aobjective_home")
        await self._home(
            self.config.objective_node,
            self.config.objective_sub,
            "homing the objective changer",
            AxisHoming(
                direction=self.config.home_direction,
                speed=self.config.home_speed_steps,
                timeout_ms=self.config.home_timeout_ms,
            ),
        )
        self._objective_slot = 1

    async def aobjective_status(self) -> ObjectiveStatus:
        """Return the last commanded objective slot and node position."""
        report = await self._report(self.config.objective_node, self.config.objective_sub)
        return ObjectiveStatus(slot=self._objective_slot, position_steps=report.position)

    # -- illumination -----------------------------------------------------------------

    async def aset_laser(self, channel: int, value: int, node: int | None = None) -> None:
        """Set a laser PWM channel on `node`, by default the laser node (the illumination board's
        white LED is a laser channel of its own node)."""
        client = await self._require_client()
        node_id = self.config.node_laser if node is None else node
        await client.laser_set(channel=channel, pwm=value, node_id=node_id)

    async def aled_fill(self, r: int, g: int, b: int) -> None:
        """Fill the LED matrix on the LED node."""
        client = await self._require_client()
        await client.led_fill(r=r, g=g, b=b, node_id=self.config.node_led)

    async def aled_off(self) -> None:
        """Turn the LED matrix off."""
        client = await self._require_client()
        await client.led_off(node_id=self.config.node_led)

    # -- galvo -----------------------------------------------------------------------

    async def agalvo_goto(self, x: int, y: int) -> None:
        """Issue a galvo GOTO via the command-word doorbell."""
        client = await self._require_client()
        await client.galvo_goto(x=x, y=y, node_id=self.config.node_galvo)

    async def agalvo_raster(
        self,
        x_min: int,
        x_max: int,
        y_min: int,
        y_max: int,
        nx: int,
        ny: int,
        pixel_dwell_us: int = 1,
        trigger_mode: int = 1,
        bidirectional: bool = False,
    ) -> None:
        """Configure and start a raster scan on the galvo node."""
        client = await self._require_client()
        await client.galvo_raster_scan(
            node_id=self.config.node_galvo,
            x_min=x_min,
            x_max=x_max,
            y_min=y_min,
            y_max=y_max,
            nx=nx,
            ny=ny,
            sample_period_us=pixel_dwell_us,
            enable_trigger=trigger_mode,
            bidirectional=bidirectional,
        )

    async def agalvo_stop(self) -> None:
        """Stop the galvo scan (CMD_STOP doorbell, never writes 0)."""
        client = await self._require_client()
        await client.galvo_stop(node_id=self.config.node_galvo)

    async def agalvo_status(self) -> GalvoFlags:
        """Read decoded galvo status flags."""
        client = await self._require_client()
        status = await client.galvo_status(node_id=self.config.node_galvo)
        return accept(GalvoFlags, status) or GalvoFlags()

    # -- events -----------------------------------------------------------------------

    def subscribe(self) -> AsyncIterator[UC2Event]:
        """Yield typed UC2 events translated from CAN telemetry."""
        return self._broker.subscribe()
