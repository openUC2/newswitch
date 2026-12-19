FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.8.3 /uv /usr/local/bin/uv

# pystackreg ships no aarch64 wheel and must compile its C++ extension on Raspberry Pi.
RUN apt-get update \
    && apt-get install --no-install-recommends --yes g++ git \
    && rm -rf /var/lib/apt/lists/*

ENV UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# Run as uid 1000, not root. The app writes arkitekt_agent.db (and cache files) into its CWD,
# which compose bind-mounts from the host - as root those land root-owned and the host user
# can no longer delete them. uid 1000 matches a typical Linux host user.
RUN useradd --uid 1000 --create-home app

# Built from the repository's root (compose: context ., dockerfile backend/Dockerfile): the
# backend in /app, and beside it optismall (the optics and the digital twin) in /optismall, where
# backend/pyproject.toml finds it (../optismall), and the configurations in /configs
# (newswitch.paths.CONFIGS_DIR): the instruments NEWSWITCH_CONFIG names, the users and the general one.
RUN mkdir /optismall /configs && chown app:app /optismall /configs
WORKDIR /app
RUN chown app:app /app
USER app

# Dependency layer, cached across source edits
COPY --chown=app:app backend/pyproject.toml backend/uv.lock ./
COPY --chown=app:app optismall /optismall
RUN uv sync --frozen --no-install-project --extra uc2 --extra mikro

COPY --chown=app:app configs /configs
COPY --chown=app:app backend .
RUN uv sync --frozen --extra uc2 --extra mikro

# Defaults matching the repo's root .env. compose overrides them per service, and
# `docker run -e BACKEND_PORT=...` works too - CMD/HEALTHCHECK below both read them.
# The fake microscope has no hardware: it runs on its twin (optismall.simulate:create). A rig's
# description runs as newswitch does: BACKEND_APP=main_fastapi:create.
ENV NEWSWITCH_CONFIG=configs/setups/fake-microscope/microscope.yml \
    BACKEND_APP=optismall.simulate:create \
    OPTISMALL_TWIN=everything \
    BACKEND_HOST=0.0.0.0 \
    BACKEND_PORT=8099

# Documentation only, and resolved at BUILD time - a runtime -e BACKEND_PORT still works,
# it just is not reflected here.
EXPOSE ${BACKEND_PORT}

# Either app is a factory, so --reload builds a fresh app on every edit.
# The source dir is bind-mounted by compose, so edits on the host reload the container.
# Per-message deflate off: the live view compresses its frames itself, and deflating them too takes a core and most of the
# frame rate.
# Via `sh -c` so $BACKEND_PORT is expanded instead of passed literally, and `exec` so
# uvicorn replaces the shell as PID 1 and still receives SIGTERM from `docker compose down`.
CMD ["sh", "-c", "exec uvicorn \"$BACKEND_APP\" --factory --ws-per-message-deflate false --host \"$BACKEND_HOST\" --port \"$BACKEND_PORT\" --reload"]

# python:slim has no curl, so probe with urllib instead
HEALTHCHECK --interval=5s --timeout=5s --retries=30 --start-period=30s \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:'+os.environ['BACKEND_PORT']+'/health', timeout=3).status == 200 else 1)"
