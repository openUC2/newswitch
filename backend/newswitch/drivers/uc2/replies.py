"""What a UC2 board answers, as pydantic models: the keys of its firmware's JSON that are read here.

A board is asked over a serial line that also carries its log, by a firmware older or newer than
this: what it adds is passed over, what it leaves out has a default, and what makes no sense is
said and dropped (`accept`) rather than ending the link.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from typing import Annotated, Any, TypeVar

from pydantic import BeforeValidator, Field, ValidationError

from newswitch.instrument.errors import problems_of
from newswitch.instrument.records import Reply

logger = logging.getLogger(__name__)

#: Text, whatever type the firmware sent it as; none is "".
Text = Annotated[str, BeforeValidator(lambda value: "" if value is None else str(value))]
#: A flag, as C says one: 0 or not 0.
Flag = Annotated[bool, BeforeValidator(bool)]


class ScannedNode(Reply):
    """A node of the master's CAN scan (``/can_act {"scan": true}``), or the master itself. A node
    asked directly (`canopen_sdo.read_identity`) says the same of itself."""

    can_id: int = Field(alias="canId")
    kind: Text = Field(default="", alias="deviceTypeStr")
    status: Text = Field(default="", alias="statusStr")
    firmware: Text = Field(default="", alias="fwVersion")
    image: Text = Field(default="", alias="fwImage")
    build: Text = ""
    mac: Text = ""


class Scan(Reply):
    """What a scan found."""

    master: ScannedNode | None = None
    nodes: tuple[ScannedNode, ...] = ()


class BoardState(Reply):
    """What the board on the port says of itself (``/state_get``)."""

    name: Text = Field(default="", alias="identifier_name")
    version: Text = Field(default="", alias="identifier_version")
    id: Text = Field(default="", alias="identifier_id")
    image: Text = Field(default="", alias="identifier_image")
    date: Text = Field(default="", alias="identifier_date")
    pindef: Text = ""
    mac: Text = ""


class StepperPosition(Reply):
    """Where one motor says it is, in steps."""

    stepper: int = Field(default=-1, alias="stepperid")
    position: float | None = None


class Homed(Reply):
    """A homing that ended, or goes on."""

    axis: Text = ""
    is_homed: Flag | None = Field(default=None, alias="isHomed")
    state: Flag = False

    @property
    def done(self) -> bool:
        """Whether it ended."""
        return self.state if self.is_homed is None else self.is_homed


class EmergencyStop(Reply):
    """The emergency stop: pressed, unless it says it is not."""

    active: Flag = True


class GalvoFlags(Reply):
    """The galvo's status word, decoded."""

    raw: int = 0
    moving: Flag = False
    scan_active: Flag = False
    scan_complete: Flag = False
    error: Flag = False


class ObjectiveStatus(Reply):
    """Where the objective changer is."""

    slot: int | None = None
    homed: Flag | None = None
    position_steps: float | None = None


R = TypeVar("R", bound=Reply)


def accept(model: type[R], data: Any) -> R | None:  # noqa: ANN401 - whatever came over the line
    """`data` as a `model`; None, and a warning, when it is none."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        logger.warning(
            "a board's %s makes no sense: %s", model.__name__, "; ".join(problems_of(exc))
        )
        return None


def _mappings(reply: Any) -> Iterator[Mapping[str, Any]]:  # noqa: ANN401
    """The mappings of a reply: the one it is, or those of the list of them it is."""
    for found in reply if isinstance(reply, (list, tuple)) else [reply]:
        if isinstance(found, Mapping):
            yield found


def scan_of(reply: Any) -> Scan:  # noqa: ANN401
    """What a scan's reply says: a ``{"master": ..., "scan": [...]}``, or a list of replies holding
    one; nothing found, when there is none. A node that makes no sense is left out."""
    for found in _mappings(reply):
        if "scan" not in found:
            continue
        master = found.get("master")
        nodes = (accept(ScannedNode, node) for node in found["scan"] or ())
        return Scan(
            master=None if master is None else accept(ScannedNode, master),
            nodes=tuple(node for node in nodes if node is not None),
        )
    return Scan()


def board_state_of(reply: Any) -> BoardState | None:  # noqa: ANN401
    """What a ``/state_get`` reply says the board is; None if it says nothing of itself."""
    for found in _mappings(reply):
        state = found.get("state", found)
        if isinstance(state, Mapping) and any(str(k).startswith("identifier_") for k in state):
            return accept(BoardState, state)
    return None
