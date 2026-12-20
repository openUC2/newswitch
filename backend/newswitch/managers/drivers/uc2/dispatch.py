"""Dispatch of spontaneous UC2 hardware events into shared reactive states.

This is the §6.4 path: telemetry that belongs to no task (live positions,
e-stop, buttons, node discovery) is mirrored into states so the
frontend updates via JSON-patch without any polling. The apply function is
pure enough to unit-test without an arkitekt agent.
"""

from __future__ import annotations

import logging

from newswitch.managers.drivers.uc2.actuators import Stepper
from newswitch.managers.protocols.uc2 import UC2BusManager
from newswitch.managers.services.values import Values
from newswitch.models.uc2 import (
    BusError,
    ButtonPressed,
    EStopChanged,
    HomingChanged,
    MotionDone,
    NodeSeen,
    PositionUpdate,
    UC2Event,
)
from newswitch.states.uc2 import UC2State

logger = logging.getLogger(__name__)


#: `HomingChanged.status` of an axis that is homed.
_HOMED = 2


def _steppers(values: Values, axis: str) -> list[tuple[str, Stepper]]:
    """The moves the motor of `axis` drives, and their drivers."""
    return [
        (name, driver)
        for name, driver in values.drivers.items()
        if isinstance(driver, Stepper) and driver.config.axis == axis.upper()
    ]


def apply_uc2_event(event: UC2Event, values: Values, uc2_state: UC2State) -> None:
    """Apply one hardware event to the shared states."""
    if isinstance(event, (PositionUpdate, MotionDone)):
        for name, driver in _steppers(values, event.axis):
            values.stepped(name, driver.on_axis(event.position))
    elif isinstance(event, HomingChanged):
        # Whoever homed it: while it homes, and once that failed, its 0 is nowhere.
        for name, _ in _steppers(values, event.axis):
            (values.homed.add if event.status == _HOMED else values.homed.discard)(name)
    elif isinstance(event, EStopChanged):
        uc2_state.estop_active = event.active
    elif isinstance(event, NodeSeen):
        if event.node_id not in uc2_state.nodes_online:
            uc2_state.nodes_online = sorted(set(uc2_state.nodes_online) | {event.node_id})
    elif isinstance(event, BusError):
        uc2_state.last_error = event.message
    elif isinstance(event, ButtonPressed):
        # Button policy (e.g. snap on press) belongs to hooks; just log here.
        logger.info("UC2 button event: key=%s data=%s", event.key, event.data)


async def dispatch_uc2_events(bus: UC2BusManager, values: Values, uc2_state: UC2State) -> None:
    """Consume the bus event stream forever, mirroring it into states.

    It writes what moved while a move may hold ``motion``: a lock keeps
    two actions from commanding the stage at once, it does not guard the state,
    so the reported position streams in alongside a running move.
    """
    async for event in bus.subscribe():
        try:
            apply_uc2_event(event, values, uc2_state)
        except Exception:
            logger.exception("Failed to apply UC2 event %r", event)
