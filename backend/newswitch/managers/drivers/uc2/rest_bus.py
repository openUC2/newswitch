"""JSON-over-serial backend for the UC2 bus, built on the ``uc2rest`` library.

Drop-in alternative to the CANopen transport for single-board (ESP32 master)
setups. The blocking ``uc2rest`` client is reused as-is through its asyncio
facade (``uc2rest.aio.AsyncUC2Client``): blocking verbs run off-loop, and the
events of the board (``position``, ``estop``, ``gpio``, ``message``) are translated into
the shared typed event model. The firmware and ``uc2rest`` both speak serial
protocol 3 (uc2-esp32 ``DOCS/SERIAL_PROTOCOL.md``).

Requires the optional dependency ``uc2-rest`` (install the ``uc2`` extra).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager, suppress
from typing import TYPE_CHECKING, Any

from newswitch.instrument.hardware import Firmware
from newswitch.instrument.options import UC2RestBusConfig
from newswitch.managers.drivers.uc2 import firmware as fw
from newswitch.managers.drivers.uc2.event_broker import UC2EventBroker
from newswitch.managers.drivers.uc2.replies import (
    STEPPER_ID_TO_AXIS,
    EmergencyStop,
    GalvoFlags,
    ObjectiveStatus,
    StepperPosition,
    accept,
    scan_of,
)
from newswitch.models.uc2 import (
    BusError,
    ButtonPressed,
    EStopChanged,
    HomingChanged,
    MotionDone,
    PositionUpdate,
    UC2Event,
    UC2Node,
)
from newswitch.states.uc2 import UC2State

if TYPE_CHECKING:  # pragma: no cover
    from uc2rest.aio import AsyncUC2Client
    from uc2rest.motor import Move

logger = logging.getLogger(__name__)

#: The number UC2-REST has for each axis.
AXIS_TO_STEPPER_ID = {axis: stepper for stepper, axis in STEPPER_ID_TO_AXIS.items()}

#: How often to look whether the board is still there.
LINK_CHECK_S = 1.0

#: What each end of a motion but ``reached`` means.
PROBLEMS = {
    "stopped": "it was stopped",
    "limit": "an end switch blocks it",
    "replaced": "another command (a gamepad's, say) took it over",
    "timeout": "no end switch was found in time",
}


class UC2RestBus:
    """UC2BusManager implementation speaking the UC2-REST serial JSON protocol."""

    state: UC2State
    keeps_firmware = True
    has_port_board = True

    def __init__(
        self,
        state: UC2State,
        config: UC2RestBusConfig | None = None,
        firmware: Firmware | None = None,
    ) -> None:
        """Initialize the serial transport with shared bus state (no I/O yet)."""
        self.state = state
        self.config = config or UC2RestBusConfig()
        self.firmware = firmware
        self._broker = UC2EventBroker()
        self._client: AsyncUC2Client | None = None
        self._answered = asyncio.Event()  # by a board: connected to, or too old for that
        self._outdated: UC2Node | None = None  # that board, which can only be flashed
        self._steps: dict[str, float] = {}  # where each axis was when the board was asked last
        self._moving = 0  # how many motions run
        self._follower: asyncio.Task[None] | None = None  # asks for positions while they do
        self._updating = False  # a CAN node is sent an image: UC2-REST has the port for itself
        self._objective_slot = 1
        self._port: str | None = None  # the port the board answered on
        self._may_connect = asyncio.Event()  # cleared while the port is lent out (flashing)
        self._may_connect.set()
        self._pump: asyncio.Task[None] | None = None

    # -- mapping helpers -----------------------------------------------------------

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

    # -- lifecycle -------------------------------------------------------------------

    async def abackground(self) -> None:
        """Keep the serial link alive: connect, pump events, reconnect with backoff.

        Transport errors never kill the agent — they surface as `BusError`
        events + `UC2State.last_error`, and the link is retried with
        exponential backoff (capped) until the task is cancelled.
        """
        backoff = self.config.reconnect_backoff_initial_s
        while True:
            await self._may_connect.wait()
            self._pump = asyncio.ensure_future(self._connect_and_pump())
            try:
                await self._pump
                backoff = self.config.reconnect_backoff_initial_s
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    self._pump.cancel()
                    raise
                # The pump alone was cancelled: the port is lent out (`_port_lent`).
            except Exception as exc:  # noqa: BLE001 - whatever ended the link: it is said, and retried
                self.state.last_error = str(exc)
                self._broker.publish(BusError(message=str(exc)))
                logger.warning("UC2 serial bus error: %s — reconnecting in %.0f s", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, self.config.reconnect_backoff_max_s)

    @asynccontextmanager
    async def _port_lent(self) -> AsyncIterator[str]:
        """The port, closed for as long as someone else (esptool) has it; reconnected after."""
        port = self._port or self.config.serialport
        if not port:
            raise RuntimeError("the board's port is not known: connect first, or set the port")
        self._may_connect.clear()
        if self._pump is not None and not self._pump.done():
            self._pump.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._pump
        self._answered.clear()
        self._outdated = None
        try:
            yield port
        finally:
            self._may_connect.set()

    def _publish_steps(self, steps: dict[int, float | None]) -> None:
        """Publish where the board says its axes are, those that are elsewhere than before."""
        for stepper, at in steps.items():
            axis = STEPPER_ID_TO_AXIS.get(stepper)
            if axis is not None and at is not None and self._steps.get(axis) != at:
                self._steps[axis] = at
                self._broker.publish(PositionUpdate(axis=axis, position=self.to_units(axis, at)))

    @asynccontextmanager
    async def _followed(self, client: AsyncUC2Client) -> AsyncIterator[None]:
        """While a motion runs, ask the board where its axes are: it does not say so by itself."""

        async def follow() -> None:
            while self._moving:
                await asyncio.sleep(self.config.position_update_min_interval_s)
                try:
                    steps = await client.get_positions()
                except Exception as exc:  # noqa: BLE001 - the motion itself says what is wrong
                    logger.debug("no positions: %s", exc)
                    continue
                if self._moving:  # else they may be from before the end
                    self._publish_steps(steps)

        self._moving += 1
        if self._follower is None or self._follower.done():
            self._follower = asyncio.ensure_future(follow())
        try:
            yield
        finally:
            self._moving -= 1

    async def _connect_and_pump(self) -> None:
        """One connection lifetime: open the serial link, translate events until failure."""
        try:
            from uc2rest import FirmwareMismatch
            from uc2rest.aio import AsyncUC2Client
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "uc2rest is not installed, or older than serial protocol 3; install newswitch "
                "with the 'uc2' extra (uv pip install -e '.[uc2]')."
            ) from exc

        self._broker.bind_loop()
        try:
            client = await AsyncUC2Client.create(
                serialport=self.config.serialport,
                baudrate=self.config.baudrate,
                device_id=self.config.device_id,
                requireMaster=self.config.require_master,
            )
        except FirmwareMismatch as exc:
            # It can still be flashed: where it is, and what it runs, is known.
            self._port = exc.port
            self._outdated = self._board_of(exc.info) or UC2Node(can_id=1, status="connected")
            self.state.board = self._outdated
            self.state.last_error = (
                f"the firmware of the board on {exc.port} ({exc.info.get('firmware') or 'unknown'}) "
                "does not speak serial protocol 3, which newswitch needs: flash it (just uc2 flash)"
            )
            self._answered.set()
            raise RuntimeError(self.state.last_error) from exc

        self._client = client
        self._outdated = None
        self._port = client.sync.serial.serialport or self._port
        self.state.connected = True
        self.state.transport = "rest"
        self.state.firmware = str(client.sync.serial.info.get("firmware") or "")
        self._answered.set()
        logger.info("UC2 serial bus connected (port=%s)", self._port)
        for node in client.sync.outdated_nodes:
            self.state.last_error = (
                f"the firmware of node {node['canId']} does not speak serial protocol 3: the board "
                "moves none of its motors. Flash it (just uc2 flash)"
            )
            self._broker.publish(BusError(message=self.state.last_error))

        async def translate() -> None:
            self._publish_steps(client.sync.motor.position)
            async for event in client.events():
                self._translate(event)

        events = asyncio.ensure_future(translate())
        try:
            while not events.done():
                await asyncio.wait([events], timeout=LINK_CHECK_S)
                if not client.is_connected and not self._updating:  # UC2-REST does not reconnect
                    raise RuntimeError(f"the connection to the board on {self._port} is gone")
            events.result()
        finally:
            events.cancel()
            self.state.connected = False
            self._answered.clear()
            self._client = None
            self._steps.clear()
            await client.aclose()

    def _translate(self, event: dict[str, Any]) -> None:
        """Publish what the board says unasked."""
        match event["event"]:
            case "position":
                found = accept(StepperPosition, event)
                if found is not None:
                    self._publish_steps({found.stepper: found.position})
            case "estop" | "gpio":
                # One that makes no sense counts as pressed.
                active = (accept(EmergencyStop, event) or EmergencyStop()).active
                if active != self.state.estop_active:  # else another input of the node changed
                    self.state.estop_active = active
                    self._broker.publish(EStopChanged(active=active))
            case "message":
                key = event.get("key")
                self._broker.publish(
                    ButtonPressed(key=None if key is None else str(key), data=event.get("data"))
                )

    def _board_of(self, reply: Any) -> UC2Node | None:  # noqa: ANN401 - whatever it answered
        """The board on the port, from what it says of itself."""
        board = fw.board_from_state(reply)
        return None if board is None else fw.wanting(board, self.firmware, board=True)

    def _may_move(self, what: str) -> None:
        """Refuse a motion command when the board's motion is disabled (``allow_motion: false``).

        Raises:
            PermissionError: It is.
        """
        if not self.config.allow_motion:
            raise PermissionError(
                f"{what}: motion is disabled on this board (allow_motion: false); nothing was sent"
            )

    async def _board_answers(self, timeout: float = 30.0) -> None:
        """Wait until the background task has found a board, be its firmware too old.

        Raises:
            RuntimeError: It has not.
        """
        try:
            await asyncio.wait_for(self._answered.wait(), timeout=timeout)
        except TimeoutError:
            raise RuntimeError(
                "UC2 serial bus is not connected — the background task is not "
                "running, or no UC2 board answered on the serial port "
                f"(last error: {self.state.last_error or 'none'})."
            ) from None

    async def _require_client(self, timeout: float = 30.0) -> AsyncUC2Client:
        """Wait for the background connection and return the async client."""
        await self._board_answers(timeout)
        if self._client is None:
            raise RuntimeError(self.state.last_error)  # that its firmware is too old
        return self._client

    # -- stage -----------------------------------------------------------------------

    async def amove_axis(
        self,
        axis: str,
        target: float,
        is_absolute: bool = False,
        speed: float | None = None,
        acceleration: float | None = None,
    ) -> float:
        """Move one axis, and return where the board says it got to.

        Raises:
            RuntimeError: It did not get there: stopped, at an end switch, ... (`_moved`).
        """
        self._may_move("amove_axis")
        client = await self._require_client()
        speed_steps = int(abs((speed or self.config.default_speed) * self.scale_for_axis(axis)))
        return await self._moved(
            client,
            axis,
            f"axis {axis}",
            client.move_axis(
                axis=axis.upper(),
                steps=self.to_steps(axis, target),
                speed=max(speed_steps, 1),
                acceleration=int(acceleration) if acceleration else None,
                is_absolute=is_absolute,
                timeout=self.config.move_timeout_s,
            ),
        )

    async def _moved(
        self, client: AsyncUC2Client, axis: str, what: str, motion: Awaitable[Move]
    ) -> float:
        """Where `axis` is after a `motion`. Cancelled or overdue, it is stopped.

        Raises:
            RuntimeError: The board says that it did not get there.
            TimeoutError: It is not over after its timeout.
            uc2rest.UC2Error: The board refused the motion, or does not answer any more.
        """
        async with self._followed(client):
            try:
                move = await motion
            except TimeoutError:
                await client.stop(axis=axis.upper())
                raise
        stepper = AXIS_TO_STEPPER_ID[axis.upper()]
        steps = move.positions.get(stepper)
        if steps is not None:
            self._steps[axis.upper()] = steps
            self._broker.publish(MotionDone(axis=axis.upper(), position=self.to_units(axis, steps)))
        if move.end != "reached":
            why = PROBLEMS.get(move.end) or move.result.get("message") or "its board gave up"
            where = "" if steps is None else f", at {steps:g} steps"
            raise RuntimeError(f"{what} did not get there: {why}{where}")
        return self.to_units(axis, steps)

    async def astop_axis(self, axis: str) -> None:
        """Stop one axis."""
        client = await self._require_client()
        await client.stop(axis=axis.upper())

    async def ahome_axis(self, axis: str) -> None:
        """Home one axis, as its homing settings say, and wait until it is.

        Raises:
            RuntimeError: It did not home: no end switch in time, stopped, ... (`_moved`).
        """
        self._may_move("ahome_axis")
        client = await self._require_client()
        homing = self.config.homing_for_axis(axis)
        assert homing.timeout_ms is not None  # `BusOptions.homing_for_axis` fills it in
        self._broker.publish(HomingChanged(axis=axis.upper(), status=1))
        try:
            await self._moved(
                client,
                axis,
                f"homing axis {axis}",
                client.home_axis(
                    axis=axis.upper(),
                    speed=homing.speed,
                    direction=homing.direction,
                    timeout=homing.timeout_ms / 1000,
                    polarity=homing.polarity,  # None: as the motor's board has it
                    offset=homing.release or 0,
                ),
            )
        except BaseException:
            self._broker.publish(HomingChanged(axis=axis.upper(), status=3))
            raise
        self._broker.publish(HomingChanged(axis=axis.upper(), status=2))

    async def aget_position(self, axis: str) -> float:
        """Where the board says one axis is.

        Raises:
            RuntimeError: It does not know: the motor's own board reports nothing.
        """
        client = await self._require_client()
        at = (await client.call(client.sync.motor.state)).get(AXIS_TO_STEPPER_ID[axis.upper()])
        if at is None or at.position is None or not at.fresh:
            raise RuntimeError(f"the board does not say where axis {axis} is")
        return self.to_units(axis, at.position)

    # -- bus / fleet --------------------------------------------------------------

    async def ascan_nodes(self, timeout: float = 3.0) -> list[UC2Node]:
        """Ask the master to scan the CAN bus (``/can_act {"scan": true}``): each node it reaches,
        as it identifies itself."""
        await self._board_answers()
        if self._outdated is not None:
            return []  # it is flashed first, then they can be asked
        client = await self._require_client()
        reply = await client.call(lambda: client.sync.can.scan(timeout=max(timeout, 10.0)))
        nodes = sorted(
            (fw.wanting(fw.node_from_scan(node), self.firmware) for node in scan_of(reply).nodes),
            key=lambda node: node.can_id,
        )
        self.state.nodes_online = sorted(
            set(self.state.nodes_online) | {node.can_id for node in nodes}
        )
        return nodes

    async def aidentify(self) -> UC2Node | None:
        """The board on the port, from its ``/state_get``; one that is too old, too."""
        await self._board_answers()
        if self._outdated is not None:
            return self._outdated
        client = await self._require_client()
        return self._board_of(await client.get_firmware_info())

    # -- firmware ------------------------------------------------------------------

    async def aflash_board(self, image: fw.FirmwareImage, report: fw.Report) -> None:
        """Close the port, write `image` with esptool, and reconnect (the board resets)."""
        async with self._port_lent() as port:
            await fw.esptool_flash(port, image, report)
        await self._require_client(timeout=60.0)

    async def aflash_node(self, can_id: int, image: fw.FirmwareImage, report: fw.Report) -> None:
        """Stream `image` through the master to a CAN node (UC2-REST's CAN OTA). The node writes it
        to its free slot and reboots into it."""
        client = await self._require_client()
        loop = asyncio.get_running_loop()
        problems: list[str] = []

        def progress(chunk: int, chunks: int, sent: int, speed_kbps: float) -> None:
            percent = int(chunk / max(chunks, 1) * 100)
            loop.call_soon_threadsafe(report, f"sending {image.path.name}", percent)

        def status(message: str, ok: bool) -> None:
            if not ok:
                problems.append(message)
            logger.info("CAN OTA node %s: %s", can_id, message)

        self._updating = True
        try:
            done = await client.call(
                lambda: client.sync.canota.start_can_streaming_ota_blocking(
                    can_id=can_id,
                    firmware_path=str(image.path),
                    progress_callback=progress,
                    status_callback=status,
                )
            )
        finally:
            self._updating = False
        if not done:
            raise RuntimeError(
                f"CAN OTA of node {can_id} failed: {'; '.join(problems) or 'no reply'}"
            )

    # -- objective changer ---------------------------------------------------------

    async def aobjective_move(self, slot: int) -> None:
        """Drive axis A to the position of the slot."""
        self._may_move("aobjective_move")
        positions = self.config.objective_slot_positions_steps
        if not 1 <= slot <= len(positions):
            raise ValueError(f"Objective slot {slot} out of range 1..{len(positions)}")
        client = await self._require_client()
        await self._moved(
            client,
            "A",
            "the objective changer",
            client.move_axis(
                axis="A",
                steps=positions[slot - 1],
                speed=self.config.objective_speed_steps,
                is_absolute=True,
                timeout=self.config.move_timeout_s,
            ),
        )
        self._objective_slot = slot

    async def aobjective_home(self) -> None:
        """Home axis A: as its homing settings say, else to the side and at the speed that UC2-REST
        homes an objective changer."""
        self._may_move("aobjective_home")
        if any(name.upper() == "A" for name in self.config.homing):
            await self.ahome_axis("A")
        else:
            client = await self._require_client()
            changer = client.sync.objective
            await self._moved(
                client,
                "A",
                "homing the objective changer",
                # Not its home(): that sends a polarity, and the board would keep it.
                client.home_axis(axis="A", speed=changer.speed, direction=changer.direction),
            )
        self._objective_slot = 1

    async def aobjective_status(self) -> ObjectiveStatus:
        """The slot it was last sent to, and where axis A is."""
        at = await self.aget_position("A")
        return ObjectiveStatus(slot=self._objective_slot, position_steps=self.to_steps("A", at))

    # -- illumination -------------------------------------------------------------------

    async def aset_laser(self, channel: int, value: int, node: int | None = None) -> None:
        """Set a laser/LED PWM channel; the master routes it to its node (`node` is not needed)."""
        client = await self._require_client()
        await client.set_laser(channel=channel, value=value)

    async def aled_fill(self, r: int, g: int, b: int) -> None:
        """Fill the LED matrix with one colour."""
        client = await self._require_client()
        await client.led_fill(r=r, g=g, b=b)

    async def aled_off(self) -> None:
        """Turn the LED matrix off."""
        client = await self._require_client()
        await client.led_off()

    # -- galvo -------------------------------------------------------------------------

    async def agalvo_goto(self, x: int, y: int) -> None:
        """Move the galvo to an absolute XY position."""
        client = await self._require_client()
        await client.galvo_goto(x=x, y=y)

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
        """Configure and start a raster scan via /galvo_act."""
        client = await self._require_client()
        await client.galvo_scan(
            nx=nx,
            ny=ny,
            x_min=x_min,
            x_max=x_max,
            y_min=y_min,
            y_max=y_max,
        )

    async def agalvo_stop(self) -> None:
        """Stop the galvo scan (stop code, qid-echo handled by uc2rest)."""
        client = await self._require_client()
        await client.galvo_stop()

    async def agalvo_status(self) -> GalvoFlags:
        """Read the galvo status."""
        client = await self._require_client()
        return accept(GalvoFlags, await client.galvo_status()) or GalvoFlags()

    # -- events -----------------------------------------------------------------------

    def subscribe(self) -> AsyncIterator[UC2Event]:
        """Yield typed UC2 events translated from serial telemetry."""
        return self._broker.subscribe()
