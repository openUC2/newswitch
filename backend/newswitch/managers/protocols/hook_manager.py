"""
Detector Manager Protocol

Defines the protocol for detector/camera control and associated state.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional, Protocol, Type, runtime_checkable

from newswitch.managers.protocols.base import Manager
from newswitch.managers.protocols.optics import OpticsManager
from newswitch.models.hooks import Hook

from .detector import DetectorManager
from .io import IOManager

if TYPE_CHECKING:
    from newswitch.managers.services.values import Values


@dataclass
class HookContext:
    """Context provided to hooks for access to managers and services.

    A manager is None when the microscope lacks that device (see `newswitch.microscope.parts`).
    """

    values: Optional["Values"]
    detector_manager: Optional[DetectorManager]
    io_manager: IOManager
    optics_manager: OpticsManager


class UnsupportedHook(Exception):
    """A hook that cannot run here: no handler for it, or not at that point of an acquisition."""


class HookHandler(Protocol):
    """Protocol for hook implementations."""

    def __call__(self, hook: Hook, context: HookContext) -> None:
        """Execute the hook."""
        ...


@runtime_checkable
class HookManager(Manager, Protocol):
    """Runs the hooks an acquisition asks for, with the handlers registered for them."""

    def register_hook(self, hook: Type[Hook], hook_handler: HookHandler) -> None:
        """Register a hook implementation.

        The hook can be an instance or a class. If a class is provided, the
        manager attempts to instantiate it with the HookContext. If that fails,
        it falls back to a no-arg constructor and calls initialize if present.
        """

    def check(self, hooks: list[Hook], level: str) -> None:
        """Refuse hooks that cannot run (at `level`: m, t, p or z), before anything moves."""
        ...

    def execute(self, hook: Hook) -> None:
        """Run one hook; one without a handler is refused (`UnsupportedHook`)."""
        ...

    def execute_all(self, hooks: list[Hook]) -> None:
        """Run hooks in order."""
        ...
