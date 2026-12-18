"""What every microscope has: files, hooks, the expanse, calibration, light paths."""

from arkitekt import App

from newswitch.actions import core
from newswitch.calibration.states import CalibrationState
from newswitch.managers.protocols.cache import CacheManager
from newswitch.managers.protocols.calibration import CalibrationManager
from newswitch.managers.protocols.dataset_store import DatasetStore
from newswitch.managers.protocols.expanse import ExpanseManager
from newswitch.managers.protocols.frame_sink import FrameSink
from newswitch.managers.protocols.hook_manager import HookManager
from newswitch.managers.protocols.io import IOManager
from newswitch.managers.protocols.metadata import MetadataManager
from newswitch.managers.protocols.optics import OpticsManager
from newswitch.managers.services.space import SpaceManager
from newswitch.microscope import locks
from newswitch.microscope.apps import models
from newswitch.microscope.run import Run
from newswitch.microscope.startup import provide_core
from newswitch.states.expanse import ExpanseState
from newswitch.states.hooks import HookState
from newswitch.states.io import IOState
from newswitch.states.optics import OpticsState
from newswitch.states.space import SpaceState

app = App("newswitch", app_context=Run)
app.include(models.app)

app.register_state(IOState, name="io", required_locks=[locks.IO])
app.register_state(HookState, name="hook", required_locks=[locks.HOOKS])
app.register_state(ExpanseState, name="expanse", required_locks=[locks.EXPANSE])
app.register_state(CalibrationState, name="calibration")
app.register_state(OpticsState, name="optics")
app.register_state(SpaceState, name="space")
app.register_context(IOManager, locks=[locks.IO])
app.register_context(HookManager, locks=[locks.HOOKS])
app.register_context(ExpanseManager, locks=[locks.EXPANSE])
app.register_context(CalibrationManager)
app.register_context(OpticsManager)
app.register_context(MetadataManager)
app.register_context(SpaceManager)
app.register_context(CacheManager, locks=[locks.CACHE])
app.register_context(FrameSink)  # provided by the entrypoint
app.register_context(DatasetStore)  # provided by the entrypoint
app.register_startup(provide_core)
app.register_action(core.clear_expanse)
