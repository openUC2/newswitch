"""What a UC2 board moves and lights: everything UC2 knows about a variable is in here."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from typing import Any

from arkitekt import Task
from koil import unkoil

from newswitch.instrument.options import (
    LaserConfig,
    LedArrayConfig,
    StepperConfig,
    TurretConfig,
    WheelConfig,
)
from newswitch.instrument.spec import Swap, Variable
from newswitch.managers.drivers.base import Context, Driver, Report, register_driver
from newswitch.managers.protocols.uc2 import UC2BusManager


class Stepper:
    """A move along one axis of the board, at the speed its variable states.

    The board counts from its own 0, the axis from the design's: `zero_um` is where the first is on
    the second, and nothing but this class knows of the board's count.
    """

    def __init__(self, bus: UC2BusManager, config: StepperConfig, speed: float | None) -> None:
        """A stepper on `bus`, moving at `speed` micrometres per second, or the board's own."""
        self.bus = bus
        self.config = config
        self.speed = speed
        self.stated_zero_um = config.zero_um
        self.zero_um = config.zero_um

    def on_axis(self, counted: float) -> float:
        """Where on the axis the board's `counted` micrometres are."""
        return self.zero_um + counted

    def start(self, initial: Any) -> Any:  # noqa: ANN401 - whatever the variable holds
        """Where the board says it is, once its first event comes; until then, what is described."""
        return initial

    def set(self, value: Any, report: Report, task: Task | None = None) -> None:  # noqa: ANN401
        """Move there, and return once it is."""
        type(self).set_together([(self, value, report)], task)

    @classmethod
    def set_together(
        cls, targets: Iterable[tuple[Driver, Any, Report]], task: Task | None = None
    ) -> None:
        """Move all of them at once. Cancelling stops them on the board: it propagates into the bus."""

        async def go() -> None:
            await asyncio.gather(
                *(
                    driver.bus.amove_axis(
                        driver.config.axis,
                        value - driver.zero_um,
                        is_absolute=True,
                        speed=driver.speed,
                    )
                    for driver, value, _ in targets
                )
            )

        targets = list(targets)
        unkoil(go)
        for _, value, report in targets:
            report(value)

    def home(self, report: Report, task: Task | None = None) -> None:
        """Home the axis on the board, and report where the board then says it is."""
        unkoil(self.bus.ahome_axis, self.config.axis)
        report(self.on_axis(unkoil(self.bus.aget_position, self.config.axis)))

    def stop(self) -> None:
        """Stop the axis on the board at once."""
        unkoil(self.bus.astop_axis, self.config.axis)


class _OneAtATime:
    """What has nothing to wait for together with others of its kind."""

    def start(self, initial: Any) -> Any:  # noqa: ANN401 - whatever the variable holds
        """It starts where it was described to."""
        return initial

    @classmethod
    def set_together(
        cls, targets: Iterable[tuple[Driver, Any, Report]], task: Task | None = None
    ) -> None:
        """One after the other."""
        for driver, value, report in targets:
            driver.set(value, report, task)


class Laser(_OneAtATime):
    """A source's power, as a share of the board's full scale."""

    def __init__(self, bus: UC2BusManager, config: LaserConfig, maximum: float) -> None:
        """A laser on `bus`, whose full scale is `maximum`, in its variable's unit."""
        self.bus = bus
        self.config = config
        self.maximum = maximum

    def start(self, initial: Any) -> Any:  # noqa: ANN401 - whatever the variable holds
        """Nothing turned it on yet, whatever it is described to start from."""
        return 0.0

    def set(self, value: Any, report: Report, task: Task | None = None) -> None:  # noqa: ANN401
        """Set its counts."""
        share = max(0.0, min(1.0, value / self.maximum))
        counts = round(share * self.config.pwm_max)
        if self.config.node is None:
            unkoil(self.bus.aset_laser, self.config.channel, counts)
        else:
            unkoil(self.bus.aset_laser, self.config.channel, counts, self.config.node)
        report(value)


class LedArray(_OneAtATime):
    """A source's power as the fill of a board's LED array: its color, scaled by the power's share
    of the full scale; none turns it off. On a CAN master the fill reaches the illumination board."""

    def __init__(self, bus: UC2BusManager, config: LedArrayConfig, maximum: float) -> None:
        """An LED array on `bus`, whose full scale is `maximum`, in its variable's unit."""
        self.bus = bus
        self.config = config
        self.maximum = maximum

    def start(self, initial: Any) -> Any:  # noqa: ANN401 - whatever the variable holds
        """Nothing turned it on yet, whatever it is described to start from."""
        return 0.0

    def set(self, value: Any, report: Report, task: Task | None = None) -> None:  # noqa: ANN401
        """Fill it, or turn it off."""
        share = max(0.0, min(1.0, value / self.maximum))
        if share == 0.0:
            unkoil(self.bus.aled_off)
        else:
            r, g, b = (round(share * c) for c in (self.config.r, self.config.g, self.config.b))
            unkoil(self.bus.aled_fill, r, g, b)
        report(value)


class Wheel(_OneAtATime):
    """A swap by moving an axis to the position of a slot."""

    def __init__(self, bus: UC2BusManager, config: WheelConfig) -> None:
        """A wheel on `bus`."""
        self.bus = bus
        self.config = config

    def set(self, value: Any, report: Report, task: Task | None = None) -> None:  # noqa: ANN401
        """Turn to the slot."""
        unkoil(
            self.bus.amove_axis, self.config.axis, self.config.positions[value], is_absolute=True
        )
        report(value)


class Turret(_OneAtATime):
    """A swap by the board's objective changer, which homes to its first slot."""

    def __init__(self, bus: UC2BusManager, first: Any = 1) -> None:  # noqa: ANN401 - a slot
        """A turret on `bus`, whose first slot is `first`."""
        self.bus = bus
        self.first = first

    def set(self, value: Any, report: Report, task: Task | None = None) -> None:  # noqa: ANN401
        """Change to the slot."""
        unkoil(self.bus.aobjective_move, value)
        report(value)

    def home(self, report: Report, task: Task | None = None) -> None:
        """Home the changer, which leaves it at its first slot."""
        unkoil(self.bus.aobjective_home)
        report(self.first)


def _bus(context: Context) -> UC2BusManager:
    """The board a driver goes through; a third party's driver may need none, these do."""
    if context.bus is None:
        raise TypeError("it needs a board in hardware.boards")
    return context.bus


def _stepper(variable: Variable, options: StepperConfig, context: Context) -> Driver:
    return Stepper(_bus(context), options, variable.speed)


def _laser(variable: Variable, options: LaserConfig, context: Context) -> Driver:
    if variable.max is None:
        raise TypeError("a laser's power needs a max: it is what the board's full scale means")
    return Laser(_bus(context), options, variable.max)


def _ledarray(variable: Variable, options: LedArrayConfig, context: Context) -> Driver:
    if variable.max is None:
        raise TypeError("an LED array's power needs a max: it is what a full fill means")
    return LedArray(_bus(context), options, variable.max)


def _wheel(variable: Variable, options: WheelConfig, context: Context) -> Driver:
    if sorted(options.positions) != sorted(variable.slots):
        raise TypeError(f"a wheel needs a position for each of the slots {sorted(variable.slots)}")
    return Wheel(_bus(context), options)


def _turret(variable: Variable, options: TurretConfig, context: Context) -> Driver:
    # Where each slot is, in steps, is the board's to know: the bus is built with them.
    if not isinstance(variable, Swap):
        raise TypeError("a turret swaps: its variable is a slot")
    if options.positions is not None and not hasattr(
        _bus(context).config, "objective_slot_positions_steps"
    ):
        raise TypeError("only a canopen board takes positions, this board's firmware keeps its own")
    return Turret(_bus(context), min(variable.slots))


register_driver("uc2.stepper", _stepper, StepperConfig)
register_driver("uc2.laser", _laser, LaserConfig)
register_driver("uc2.ledarray", _ledarray, LedArrayConfig)
register_driver("uc2.wheel", _wheel, WheelConfig)
register_driver("uc2.turret", _turret, TurretConfig)
