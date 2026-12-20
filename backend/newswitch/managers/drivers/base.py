"""What a driver is, and which one a name means.

A driver is small: it takes a value somewhere and says where it got to. Which one a variable has is
what ``hardware.actuators.<name>.driver`` says; third parties add their own with `register_driver`.
What no driver reaches is held where it is set, as a part turned by hand (`newswitch.managers.drivers.held`);
a digital twin hands in drivers of its own (optismall).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from arkitekt import Task

from newswitch.instrument.errors import SpecError
from newswitch.instrument.options import (
    DriverOptions,
    OtherOptions,
    options_of,
    register_options,
)
from newswitch.instrument.records import read
from newswitch.instrument.spec import Variable

if TYPE_CHECKING:  # pragma: no cover
    from newswitch.managers.protocols.uc2 import UC2BusManager

#: Called with where a value got to, on its way.
Report = Callable[[Any], None]


class Driver(Protocol):
    """Takes one variable to a value."""

    def start(self, initial: Any) -> Any:  # noqa: ANN401 - whatever the variable holds
        """Where the variable is when it opens; it was described to start at `initial`."""
        ...

    def set(self, value: Any, report: Report, task: Task | None = None) -> None:  # noqa: ANN401
        """Take the variable to `value`, reporting where it got to, and return once it is there."""
        ...

    @classmethod
    def set_together(
        cls, targets: Iterable[tuple[Driver, Any, Report]], task: Task | None = None
    ) -> None:
        """Take several variables, all of this driver, to their values: at once, if it can."""
        ...


@runtime_checkable
class Homes(Protocol):
    """A driver that can find where its variable is by going to a reference (an endstop): what
    `Values.home` asks of it. A real board's does it on the board; a simulated one goes there."""

    def home(self, report: Report, task: Task | None = None) -> None:
        """Go to the reference, report where the variable then is, and return once it is there."""
        ...


@runtime_checkable
class Stops(Protocol):
    """A driver that can stop its variable where it is, while another call is still taking it
    somewhere: what `Values.stop` asks of it."""

    def stop(self) -> None:
        """Stop at once; the move under way returns where it stopped."""
        ...


@runtime_checkable
class CountsFrom(Protocol):
    """A driver whose motor counts from a zero of its own (its endstop, once homed), somewhere on
    the axis its variable is on."""

    stated_zero_um: float
    """Where its description takes that to be."""
    zero_um: float
    """Where it is: measured (`newswitch.calibration.axes`), or else as stated."""


#: Builds the driver of a variable no hardware reaches: from the variable, and where it is now.
Unwired = Callable[[Variable, Callable[[], Any]], Driver]


@dataclass(frozen=True)
class Context:
    """What a driver may need of the microscope it is built for."""

    bus: UC2BusManager | None = None
    """The bus of its board; None, when it has none."""


#: Builds a driver: from the variable it drives, the actuator's options, and what it may need.
Factory = Callable[[Variable, Any, Context], Driver]

_drivers: dict[str, Factory] = {}


def register_driver(
    name: str, factory: Factory, options: type[DriverOptions] = OtherOptions
) -> None:
    """Make a driver available as ``driver: name``. Its `factory` is handed an `options`: what its
    actuator states, checked when the description is read. Without one it takes anything, and its
    factory is handed an `OtherOptions`."""
    _drivers[name] = factory
    register_options(name, options)


def build_driver(name: str, variable: Variable, options: DriverOptions, context: Context) -> Driver:
    """The driver `name` of `variable`.

    Raises:
        SpecError: No driver has that name, or it refuses these options.
    """
    if name not in _drivers:
        raise SpecError(f"{variable.name}: no driver is called {name}: {sorted(_drivers)}")
    model = options_of(name)
    if not isinstance(options, model):  # registered after the description was read
        options = read(model, options.stated(), f"{variable.name}: driver {name}")
    try:
        return _drivers[name](variable, options, context)
    except TypeError as error:
        raise SpecError(f"{variable.name}: driver {name}: {error}") from error
