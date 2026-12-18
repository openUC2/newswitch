"""What each variable is for, found by nudging it: what the predictions' ``roles`` say.

Per detector and per sample it can see, from the state nearest where the instrument starts in which
it sees that sample: each variable nudged (a swap to each of its other slots, anything else by a
part of its range), traced again, and what changed for that detector noted. newswitch reads the
result (`newswitch.instrument.roles.Roles`).
"""

from __future__ import annotations

from collections.abc import Mapping

from newswitch.instrument.roles import Roles, start_seeing
from newswitch.instrument.spec import Instrument

from optismall.compiler import changes_between, nudge_of, traced_or_dark


def find_roles(instrument: Instrument) -> Mapping[tuple[str, str], Mapping[str, frozenset[str]]]:
    """By detector and sample, then by variable: what changing it changes."""
    table: dict[tuple[str, str], dict[str, frozenset[str]]] = {}
    for detector in instrument.detectors():
        for sample in instrument.samples_of(detector):
            state = start_seeing(instrument, detector, sample)
            before = traced_or_dark(instrument, detector, state)
            row: dict[str, frozenset[str]] = {}
            for name, variable in instrument.variables.items():
                if variable.verb == "swaps":
                    nudges = [slot for slot in variable.slots if slot != state[name]]
                else:
                    nudges = [state[name] + nudge_of(variable)]
                changes: set[str] = set()
                for nudge in nudges:
                    changes |= set(
                        changes_between(instrument, detector, state, before, {**state, name: nudge})
                    )
                row[name] = frozenset(changes)
            table[detector, sample] = row
    return table


def roles_of(instrument: Instrument) -> Roles:
    """What the variables of `instrument` are for, found now."""
    return Roles(instrument, find_roles(instrument))
