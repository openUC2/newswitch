"""What no hardware reaches: a part a person sets by hand (a filter wheel turned, a mirror
flipped). Its value is wherever it was last set, at once: newswitch cannot see it, and takes the
word of whoever set it. What a board's driver can do besides (`Homes`, `Stops`), these do at
once: a move homes to its reference, a swap to its first slot.

A digital twin hands in drivers of its own instead, which travel at the speed a move states
(optismall's ``twin.drivers``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from arkitekt import Task

from newswitch.instrument.spec import Variable
from newswitch.managers.drivers.base import Driver, Report


class Held:
    """A value that is wherever it is set, at once."""

    def start(self, initial: Any) -> Any:  # noqa: ANN401 - whatever the variable holds
        """It starts where it was described to."""
        return initial

    def set(self, value: Any, report: Report, task: Task | None = None) -> None:  # noqa: ANN401
        """There it is."""
        report(value)

    @classmethod
    def set_together(
        cls, targets: Iterable[tuple[Driver, Any, Report]], task: Task | None = None
    ) -> None:
        """One after the other: there is nothing to wait for."""
        for driver, value, report in targets:
            driver.set(value, report, task)


class HeldMove(Held):
    """A move set by hand: it homes to its reference, and nothing travels to be stopped."""

    def __init__(self, reference: float) -> None:
        """A move whose reference is `reference`."""
        self.reference = reference

    def home(self, report: Report, task: Task | None = None) -> None:
        """At its reference."""
        report(self.reference)

    def stop(self) -> None:
        """Nothing travels: there is nothing to stop."""


class HeldSwap(Held):
    """A swap set by hand: it homes to its first slot."""

    def __init__(self, first: Any) -> None:  # noqa: ANN401 - a slot
        """A swap whose reference is the slot `first`."""
        self.first = first

    def home(self, report: Report, task: Task | None = None) -> None:
        """In its first slot."""
        report(self.first)


def held(variable: Variable, current: Callable[[], Any]) -> Driver:
    """What holds `variable` where no hardware drives it: a move homes to 0 (or the end of its
    range nearest it), a swap to its first slot, anything else is just where it is set."""
    if variable.verb == "moves":
        low = -float("inf") if variable.min is None else variable.min
        high = float("inf") if variable.max is None else variable.max
        return HeldMove(max(low, min(high, 0.0)))
    if variable.verb == "swaps":
        return HeldSwap(min(variable.slots))
    return Held()
