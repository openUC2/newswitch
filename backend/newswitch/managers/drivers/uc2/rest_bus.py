"""JSON-over-serial backend for the UC2 bus, built on the ``uc2rest`` library.

Drop-in alternative to the CANopen transport for single-board (ESP32 master)
setups. The mature, blocking ``uc2rest`` client is reused as-is through its
asyncio facade (``uc2rest.aio.AsyncUC2Client``): blocking verbs run off-loop,
and the firmware's pattern-keyed serial events (``steppers``, ``home``,
``emergency``, ``message``) are translated into the shared typed event model.

Requires the optional dependency ``uc2-rest`` (install the ``uc2`` extra).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import TYPE_CHECKING

from newswitch.instrument.hardware import Firmware
from newswitch.instrument.options import UC2RestBusConfig
from newswitch.logging_setup import log_prints, route_to_root
from newswitch.managers.drivers.uc2 import firmware as fw
from newswitch.managers.drivers.uc2.event_broker import UC2EventBroker
from newswitch.managers.drivers.uc2.replies import (
    STEPPER_ID_TO_AXIS,
    EmergencyStop,
    GalvoFlags,
    ObjectiveStatus,
    StepperPosition,
    accept,
    homings_of,
    positions_of,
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

logger = logging.getLogger(__name__)

#: How long a board may take beyond an axis' own homing timeout to say how it ended.
HOMING_GRACE_S = 10.0
#: How long a board may take to say where its motors are.
POSITION_TIMEOUT_S = 1.0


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
        self._connected = asyncio.Event()
        self._last_position_publish: dict[str, float] = {}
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
        try:
            yield port
        finally:
            self._may_connect.set()

    def _publish_position_throttled(self, axis: str, position: float) -> None:
        """Publish a PositionUpdate, rate-limited per axis."""
        now = asyncio.get_running_loop().time()
        last = self._last_position_publish.get(axis, 0.0)
        if now - last >= self.config.position_update_min_interval_s:
            self._last_position_publish[axis] = now
            self._broker.publish(PositionUpdate(axis=axis, position=position))

    async def _connect_and_pump(self) -> None:
        """One connection lifetime: open the serial link, translate events until failure."""
        try:
            from uc2rest.aio import (
                AsyncUC2Client,
                EmergencyEvent,
                HomeEvent,
                MessageEvent,
                SteppersEvent,
            )
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "uc2rest is not installed; install newswitch with the 'uc2' "
                "extra (uv pip install -e '.[uc2]') or pip install uc2-rest."
            ) from exc

        self._broker.bind_loop()
        # uc2rest prints while it builds the client, and attaches a DEBUG handler of its own
        # to its logger every time (its records would bypass our levels and repeat). What it
        # logs before the handler is taken away still reaches the terminal.
        try:
            with log_prints(logger, logging.DEBUG):
                client = await AsyncUC2Client.create(
                    serialport=self.config.serialport,
                    baudrate=self.config.baudrate,
                    identity=self.config.identity,
                    device_id=self.config.device_id,
                    requireMaster=self.config.require_master,
                )
        finally:
            route_to_root("uc2rest.logger", "uc2rest.mserial")
        if not client.is_connected:
            # uc2rest degrades to a MockSerial dummy when no board answers;
            # treat that as a connection failure so the backoff loop keeps
            # retrying until the hardware (re)appears.
            await client.aclose()
            raise RuntimeError(
                "no UC2 board answered on the serial port "
                f"(port={self.config.serialport or 'auto'}, "
                f"baud={self.config.baudrate}) — got the mock fallback"
            )

        self._client = client
        self._port = getattr(getattr(client.sync, "serial", None), "serialport", None) or self._port
        self.state.connected = True
        self.state.transport = "rest"
        try:
            info = await client.get_firmware_info()
            self.state.firmware = str(info) if info else ""
        except Exception:  # firmware info is best-effort
            logger.debug("Could not read firmware info", exc_info=True)
        self._connected.set()
        logger.info("UC2 serial bus connected (port=%s)", self.config.serialport)

        try:
            async for event in client.events():
                if isinstance(event, SteppersEvent):
                    for stepper in event.steppers:
                        found = accept(StepperPosition, stepper)
                        axis = None if found is None else STEPPER_ID_TO_AXIS.get(found.stepper)
                        if found is not None and found.position is not None and axis is not None:
                            self._publish_position_throttled(
                                axis, self.to_units(axis, found.position)
                            )
                elif isinstance(event, HomeEvent):
                    for homed in homings_of(event.data):
                        if homed.letter is not None:
                            self._broker.publish(
                                HomingChanged(axis=homed.letter, status=homed.phase)
                            )
                elif isinstance(event, EmergencyEvent):
                    # One that makes no sense counts as pressed.
                    active = (accept(EmergencyStop, event.data) or EmergencyStop()).active
                    self.state.estop_active = active
                    self._broker.publish(EStopChanged(active=active))
                elif isinstance(event, MessageEvent):
                    self._broker.publish(
                        ButtonPressed(
                            key=str(event.key) if event.key is not None else None, data=event.data
                        )
                    )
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

    async def _require_client(self, timeout: float = 30.0) -> AsyncUC2Client:
        """Wait for the background connection and return the async client."""
        try:
            await asyncio.wait_for(self._connected.wait(), timeout=timeout)
        except TimeoutError:
            raise RuntimeError(
                "UC2 serial bus is not connected — the background task is not "
                "running, or no UC2 board answered on the serial port "
                f"(last error: {self.state.last_error or 'none'})."
            ) from None
        assert self._client is not None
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
        """Move one axis; the firmware-blocking wait runs in a worker thread.

        Raises:
            RuntimeError: The board does not say where the axis is, or says it is not where it was
                sent: it is stopped.
        """
        self._may_move("amove_axis")
        client = await self._require_client()
        speed_steps = int(abs((speed or self.config.default_speed) * self.scale_for_axis(axis)))
        expected = target if is_absolute else await self.aget_position(axis) + target
        answer = await client.move_axis(
            axis=axis.upper(),
            steps=self.to_steps(axis, target),
            speed=max(speed_steps, 1),
            acceleration=int(acceleration) if acceleration else None,
            is_absolute=is_absolute,
            is_blocking=True,
            timeout=self.config.move_timeout_s,
        )
        # UC2-REST returns the same way when the board went silent: what counts is where it is.
        position = await self.aget_position(axis)
        if abs(position - expected) > 1 / abs(self.scale_for_axis(axis)):
            await client.stop(axis=axis.upper())
            raise RuntimeError(
                f"axis {axis} is at {position:g}, not at {expected:g} where it was sent"
                + (f" ({answer})" if isinstance(answer, str) else "")
            )
        self._broker.publish(MotionDone(axis=axis.upper(), position=position))
        return position

    async def astop_axis(self, axis: str) -> None:
        """Stop one axis."""
        client = await self._require_client()
        await client.stop(axis=axis.upper())

    async def ahome_axis(self, axis: str) -> None:
        """Home one axis, and wait until the board says it is done: that it took the command, which
        ends UC2-REST's own wait, is not that. Cancelled or overdue, the axis is stopped.

        Raises:
            RuntimeError: The board says the homing failed.
            TimeoutError: It does not say how it ended.
        """
        self._may_move("ahome_axis")
        client = await self._require_client()
        stepper = next(i for i, name in STEPPER_ID_TO_AXIS.items() if name == axis.upper())
        allowed = self.config.home_timeout_s

        async def ended() -> int:
            async for event in self._broker.subscribe():
                if (
                    isinstance(event, HomingChanged)
                    and event.axis == axis.upper()
                    and event.status in (2, 3)
                ):
                    return event.status
            raise RuntimeError("the board's messages ended")

        end = asyncio.ensure_future(ended())
        await asyncio.sleep(0)  # it listens before the command goes out
        try:
            async with asyncio.timeout(allowed + HOMING_GRACE_S):
                # Not `client.home_axis`: it hands on the letter, where UC2-REST needs the number.
                await client.call(
                    client.sync.home.home,
                    axis=stepper,
                    isBlocking=False,
                    endstoptimeout=int(allowed * 1000),
                )
                status = await end
        except (asyncio.CancelledError, TimeoutError) as exc:
            await asyncio.shield(client.stop(axis=axis.upper()))
            if isinstance(exc, TimeoutError):
                raise TimeoutError(
                    f"axis {axis}: the board did not say within {allowed:g} s that it is homed"
                ) from exc
            raise
        finally:
            end.cancel()
        if status == 3:
            raise RuntimeError(f"Homing axis {axis} failed")

    async def aget_position(self, axis: str) -> float:
        """Where the board says one axis is.

        Asked here, not through UC2-REST's ``get_position``: that one says 0 for every axis when
        the board does not answer.

        Raises:
            RuntimeError: It does not say.
        """
        client = await self._require_client()
        answer = await client.call(
            client.sync.post_json,
            "/motor_get",
            {"task": "/motor_get", "position": True},
            getReturn=True,
            nResponses=1,
            timeout=POSITION_TIMEOUT_S,
        )
        steps = positions_of(answer).get(axis.upper())
        if steps is None:
            raise RuntimeError(f"the board does not say where axis {axis} is")
        return self.to_units(axis, steps)

    # -- bus / fleet --------------------------------------------------------------

    async def ascan_nodes(self, timeout: float = 3.0) -> list[UC2Node]:
        """Ask the master to scan the CAN bus (``/can_act {"scan": true}``): each node it reaches,
        as it identifies itself."""
        client = await self._require_client()
        reply = await client.call(lambda: client.sync.can.scan(timeout=max(timeout, 3.0)))
        nodes = sorted(
            (fw.wanting(fw.node_from_scan(node), self.firmware) for node in scan_of(reply).nodes),
            key=lambda node: node.can_id,
        )
        self.state.nodes_online = sorted(
            set(self.state.nodes_online) | {node.can_id for node in nodes}
        )
        return nodes

    async def aidentify(self) -> UC2Node | None:
        """The board on the port, from its ``/state_get``."""
        client = await self._require_client()
        reply = await client.call(lambda: client.sync.state.get_state(timeout=3))
        board = fw.board_from_state(reply)
        return None if board is None else fw.wanting(board, self.firmware, board=True)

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

        done = await client.call(
            lambda: client.sync.canota.start_can_streaming_ota_blocking(
                can_id=can_id,
                firmware_path=str(image.path),
                progress_callback=progress,
                status_callback=status,
            )
        )
        if not done:
            raise RuntimeError(
                f"CAN OTA of node {can_id} failed: {'; '.join(problems) or 'no reply'}"
            )

    # -- objective changer ---------------------------------------------------------

    async def aobjective_move(self, slot: int) -> None:
        """Move the objective slider to a slot via the firmware objective module."""
        self._may_move("aobjective_move")
        client = await self._require_client()
        await client.objective_move(slot=slot, is_blocking=True)

    async def aobjective_home(self) -> None:
        """Home the objective slider."""
        self._may_move("aobjective_home")
        client = await self._require_client()
        await client.objective_home(is_blocking=True)

    async def aobjective_status(self) -> ObjectiveStatus:
        """Read the objective slider status from the firmware."""
        client = await self._require_client()
        return accept(ObjectiveStatus, await client.objective_status()) or ObjectiveStatus()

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
