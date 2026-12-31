"""What a motor node says of its axes on the CAN bus, from serial protocol 3 of the firmware on.

A node reports an axis in one frame, when something changes and at least once a second: where it is,
its status, and the number of the command both belong to (uc2-esp32 ``main/src/motor/MotionReport.h``).
A host gives every command a number of its own (`FIRST_COMMAND` to `LAST_COMMAND`, written before
the command) and so knows its end from that of an earlier command, or of somebody else's.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

#: The version of the firmware's protocol this is, and the object each node says its own in. A node
#: without the object is older.
PROTOCOL = 3
NODE_PROTOCOL = 0x250B

#: Where the number of a command goes, before the command itself.
COMMAND_NUMBER = 0x200F
FIRST_COMMAND, LAST_COMMAND = 16, 254
#: What a node reports when the command was somebody else's (a gamepad's), and when there was none
#: since it started.
SOMEBODY_ELSE, RESTARTED = 0, 255

#: A node with one motor sends TPDO1; one with several a frame for each, marked as such.
_ONE_AXIS, _SEVERAL_AXES, _SEVERAL_AXES_MARK = 0x180, 0x480, 0x4D


class End(IntEnum):
    """How a command ended."""

    OPEN = 0
    REACHED = 1
    STOPPED = 2
    LIMIT = 3
    TIMEOUT = 4
    ERROR = 5


#: What went wrong, for each end but `End.REACHED`.
PROBLEMS = {
    End.STOPPED: "it was stopped",
    End.LIMIT: "an end switch blocks it",
    End.TIMEOUT: "no end switch was found in time",
    End.ERROR: "its board gave up",
}


@dataclass(frozen=True)
class AxisReport:
    """What a node says of one of its axes."""

    node: int
    sub: int
    """Which of the node's axes, from 0."""
    position: int
    """In steps."""
    moving: bool
    end: End
    """How `command` ended."""
    command: int
    """The number of the axis's newest command."""


def report_of(cob_id: int, data: bytes) -> AxisReport | None:
    """What the frame `data` on `cob_id` says of an axis; None when it is about none."""
    function, node = cob_id & 0x780, cob_id & 0x07F
    if function == _ONE_AXIS and len(data) >= 6:
        sub = 0
        position, status, command = struct.unpack_from("<iBB", data)
    elif function == _SEVERAL_AXES and len(data) == 8 and data[3] == _SEVERAL_AXES_MARK:
        sub, status, command, _, position = struct.unpack("<BBBBi", data)
    else:
        return None
    return AxisReport(
        node=node,
        sub=sub,
        position=position,
        moving=bool(status & 0x01),
        end=End(min((status >> 2) & 0x07, End.ERROR)),
        command=command,
    )
