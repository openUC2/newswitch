"""newswitch served by FastAPI, to the newswitch frontend (the steps: `main`).

    NEWSWITCH_CONFIG=configs/fake-microscope/microscope.yml just dev
    uv run uvicorn main_fastapi:create --factory --reload

The agent (``app.py``) is the standard way to run newswitch; this serves the same microscope to the
newswitch frontend instead of Orkestrator. `create_fastapi_registry` registers it: the global
microscope registry the agent includes too (`newswitch.microscope.registry.app`: every part, whatever
the instrument has), a
`FrameBroadcaster` as the detectors' `FrameSink` (the websocket live view streams from it), and the
description's ``ui`` bloks checked against the frontend's catalog. Those are the instrument's own,
as this app is not compiled into a release. `create_app` serves that registry through
arkitekt-fastapi, with auth, accounts, live view, files and the cache beside it. There is no
module-level app: uvicorn calls `create` (``--factory``), on every reload again.
"""

import logging
import os
from pathlib import Path

import uvicorn
from arkitekt import App
from arkitekt_fastapi import configure_fastapi
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from newswitch.infra.accounts.auth import (
    Authenticator,
    AuthMiddleware,
    default_authenticator,
    make_expand_user_from_request,
)
from newswitch.infra.accounts.auth import router as auth_router
from newswitch.infra.accounts.routes import router as users_router
from newswitch.infra.http.cache import router as cache_router
from newswitch.infra.http.files import router as files_router
from newswitch.infra.http.frontend import frontend_dir_from_env, mount_frontend
from newswitch.infra.http.liveview import router as liveview_router
from newswitch.infra.mikro.connection import MikroConnection
from newswitch.infra.mikro.none import NoDatasetStore
from newswitch.infra.streaming import FrameBroadcaster
from newswitch.infra.ui import declare_ui
from newswitch.instrument.spec import Instrument
from newswitch.logging_setup import setup_logging
from newswitch.managers.protocols.dataset_store import DatasetStore
from newswitch.managers.protocols.frame_sink import FrameSink
from newswitch.microscope import registry
from newswitch.microscope.parts import Parts
from newswitch.microscope.run import Run
from newswitch.settings import Settings, load_settings

logger = logging.getLogger(__name__)


async def provide_frame_broadcaster(run: Run) -> FrameSink:
    """Startup: the detectors stream to a broadcaster, which the live view encodes."""
    return FrameBroadcaster()


async def provide_no_dataset_store(run: Run) -> DatasetStore:
    """Startup: no mikro is configured, so an acquisition says so instead of starting."""
    return NoDatasetStore()


def create_fastapi_registry(instrument: Instrument | None, with_mikro: bool = False) -> App:
    """Step 3: the registry for the newswitch frontend, with the ``ui`` bloks of `instrument`.

    Args:
        instrument: Whose ``ui`` bloks to declare; None: none. What is registered besides does
            not depend on it.
        with_mikro: Provide the client of the run's mikro. Nothing provides one here, as arkitekt
            does in agent mode.
    """
    app = App(registry.IDENTIFIER, registry.VERSION, app_context=Run)
    app.include(registry.app)  # the microscope: every part
    app.register_startup(provide_frame_broadcaster)
    if with_mikro:
        from newswitch.infra.mikro import app as mikro_app  # needs the extra mikro

        app.include(mikro_app.app)
    else:
        app.register_startup(provide_no_dataset_store)
    declare_ui(app, instrument)
    return app


def create_app(
    config: Settings,
    authenticator: Authenticator | None = None,
    parts: Parts | None = None,
    frontend_dir: Path | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application.

    Args:
        config: The app context handed to every registered function.
        parts: What a digital twin hands in instead of what the description wires (optismall's
            ``just simulate``); None: all of it real.
        authenticator: Overrides the credentials file. Tests pass
            `AllowAllAuthenticator()`; production leaves this unset. Injected as an
            argument rather than read from the environment so that authentication
            cannot be switched off by a stray variable on a deployed machine.
        frontend_dir: The built frontend to serve under ``/newswitch/`` (`infra.http.frontend`).
            None: the folder ``NEWSWITCH_FRONTEND_DIR`` names, as in the container image; unset,
            no frontend is served.

    Raises:
        FileNotFoundError: The frontend's folder holds no ``index.html``.
    """

    fastapi = FastAPI(
        title="Virtual Microscope API",  # TODO: should we load this from config?
        description="Integrated virtual microscope controller with protocol-based managers based on arkitekt",
        version="2.0.0",
    )

    authenticator = authenticator or default_authenticator()
    fastapi.state.authenticator = authenticator

    # Middleware order is load-bearing. `add_middleware` PREPENDS, so the LAST call
    # here ends up OUTERMOST: auth is added first and CORS wraps it. Reversed, a 401
    # would leave without CORS headers and the browser at :5173 would report an opaque
    # CORS failure instead of the 401 that tells the app to send the user to /login.
    fastapi.add_middleware(AuthMiddleware, authenticator=authenticator)

    # Add CORS middleware
    # bceause CORS sucks
    fastapi.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        # Auth travels in an Authorization header or a query parameter, never a
        # cookie, so credentialed CORS is not needed - and without it the wildcard
        # origin above can be sent literally instead of being echoed back.
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # The registry this app serves: created here, everything registered on it, with the
    # views of the instrument
    run = Run.of(config, MikroConnection.from_env(), parts)
    served = create_fastapi_registry(run.instrument, with_mikro=run.mikro is not None)

    # Serve everything registered (actions, states, contexts, hooks, bloks)
    configure_fastapi(
        app=fastapi,
        app_registry=served.registry,
        expand_user_from_request=make_expand_user_from_request(authenticator),
        app_context=run,
        db_file=config.db_path,
    )

    # Mount the public auth + health routes
    fastapi.include_router(auth_router)

    # Mount account/role/audit management routes (admin-only except /auth/me)
    fastapi.include_router(users_router)

    # The live view, the files and the cache of the running agent
    fastapi.include_router(liveview_router, prefix="/stream")
    fastapi.include_router(files_router)
    fastapi.include_router(cache_router)

    # The built frontend, from the same origin as the API (container image only). Last: its
    # middleware must be the outermost.
    frontend_dir = frontend_dir or frontend_dir_from_env()
    if frontend_dir is not None:
        mount_frontend(fastapi, frontend_dir)

    return fastapi


def create() -> FastAPI:
    """Steps 1-4: the uvicorn factory (``uvicorn main_fastapi:create --factory``).

    Logging is configured here, as ``sys_config.yaml`` says, not in `create_app`: tests build
    their apps with that, and write no log files.
    """
    setup_logging()
    return create_app(load_settings())


def main() -> None:
    """Main entry point to run the FastAPI server.

    Host and port come from BACKEND_HOST / BACKEND_PORT (the repo's root .env, which
    `just` and docker compose export), so they stay defined in exactly one place.
    """
    uvicorn.run(
        create(),
        host=os.environ.get("BACKEND_HOST", "0.0.0.0"),
        port=int(os.environ.get("BACKEND_PORT", "8099")),
        # The live view compresses its frames itself: deflating every one again on the event
        # loop takes a core and most of the frame rate.
        ws_per_message_deflate=False,
    )


if __name__ == "__main__":
    main()
