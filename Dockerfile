# syntax=docker/dockerfile:1
#
# Production image of newswitch: backend and built frontend in one image, served on one port
# (8069), as ImSwitch does it. Built for linux/arm64 (Raspberry Pi 5) and linux/amd64 by
# .github/workflows/build-container.yml; locally the same way:
#   just prod-build            (or: docker buildx build --load -t newswitch:local .)
# Run it with docker/docker-compose.yml (docs/INSTALL-RPI.md).
#
# No camera SDK is installed and nothing is compiled: the extra "camera" is uc2_cam_py's wheel
# from its GitHub release, which holds the libraries of HikRobot, Daheng and ToupTek. Where they
# come from: docs/CAMERA-DRIVERS.md.
#
# The development setup is separate: docker-compose.yml in the repository root
# (backend/Dockerfile, frontend/Dockerfile, bind-mounted sources).
#
# An update downloads only the layers that changed, so they are ordered by how rarely they do:
# system, Python environment, frontend, instruments and backend.

# Python 3.12, as backend/pyproject.toml requires; update tag and digest together.
ARG BASE_IMAGE=ghcr.io/astral-sh/uv:0.12.24-python3.12-trixie-slim@sha256:c45e18882c3b26a1631ac8b64537a2213e301b752edaa2471d32226090ccaafe
ARG NODE_IMAGE=node:22-slim

# ---------- manifests: what the Python environment depends on ----------
FROM ${BASE_IMAGE} AS manifests
COPY backend/pyproject.toml backend/uv.lock /manifests/
# Without newswitch's own version, which changes with every release: the environment below then
# stays the same layer, and a Raspberry Pi does not download it again.
RUN sed -i '0,/^version = .*/s//version = "0"/' /manifests/pyproject.toml \
    && sed -i '/^name = "newswitch"$/{n;s/^version = .*/version = "0"/}' /manifests/uv.lock

# ---------- builder: the Python environment ----------
FROM ${BASE_IMAGE} AS builder
# git: UC2-REST is installed from its repository
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
# The venv lives at its final path: venvs cannot be moved, the runtime stage copies it as is.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/newswitch/venv
WORKDIR /manifests
COPY --from=manifests /manifests ./
# A wheel of uc2_cam_py in docker/wheels replaces the released one (docker/wheels/README.md).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=docker/wheels,target=/wheels \
    set -eu; \
    local_wheel="$(find /wheels -name "uc2_cam_py-*-cp312-*_$(uname -m).whl")"; \
    uv sync --frozen --no-install-project --extra uc2 --extra agent --extra camera \
        ${local_wheel:+--no-install-package uc2-cam-py}; \
    if [ -n "$local_wheel" ]; then \
        VIRTUAL_ENV="$UV_PROJECT_ENVIRONMENT" uv pip install --no-deps "$local_wheel"; \
    fi

# ---------- version: newswitch's metadata alone, which tells its version ----------
FROM builder AS version
COPY backend/pyproject.toml backend/README.md /src/
COPY backend/newswitch/__init__.py /src/newswitch/
RUN uv pip install --no-deps --target /metadata /src && rm -rf /metadata/newswitch

# ---------- frontend: the bundle, built once on the build machine (platform-independent) ----------
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS frontend
WORKDIR /app
COPY frontend/package.json frontend/yarn.lock ./
RUN --mount=type=cache,target=/usr/local/share/.cache/yarn \
    yarn install --frozen-lockfile --non-interactive
COPY frontend/ ./
# The hooks are generated from the committed schema export (frontend/schemas), as in CI.
# --mode container: base /newswitch/ and same-origin backend URLs (frontend/.env.container).
RUN yarn build --mode container

# ---------- runtime ----------
FROM ${BASE_IMAGE} AS runtime
# What uc2_cam_py's wheel needs of the system: X11 (its preview window; linked, so also without
# one) and OpenMP (Daheng).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libx11-6 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
# User pi (uid 1000) and the Raspberry Pi OS hardware groups, as in ImSwitch's image, so that
# file ownership and device permissions match the host. docker-compose.yml adds the device
# groups (tty, dialout, video, plugdev).
RUN groupadd --system --gid 1000 pi \
    && groupadd --system --gid 989 spi \
    && groupadd --system --gid 988 i2c \
    && groupadd --system --gid 986 gpio \
    && useradd --system --gid 1000 --uid 1000 --create-home pi \
    && install -d -o pi -g pi /opt/newswitch /opt/newswitch/backend /opt/newswitch/backend/data
COPY --from=builder /opt/newswitch/venv /opt/newswitch/venv
# Fail the build if a driver is missing or does not load. Not Daheng's on a kernel with 16 KB
# pages (a Raspberry Pi 5 that builds this image itself), where it cannot load.
RUN ["/opt/newswitch/venv/bin/python", "-c", "\
import os, subprocess, sys, uc2_cam_py as u;\
from uc2_cam_py import _process;\
print('uc2_cam_py', u.__version__, u.vendors());\
skip = {'Daheng'} if os.sysconf('SC_PAGE_SIZE') != 4096 else set();\
bad = [v for v in ('HikRobot', 'Daheng', 'ToupTek') if v not in u.vendors() or v not in skip\
 and subprocess.run([_process.worker_path(v), '--sdk-path']).returncode];\
sys.exit(f'camera driver missing or not loading: {bad}' if bad else 0)"]
COPY --from=frontend /app/dist /opt/newswitch/frontend/dist
COPY --from=version /metadata /opt/newswitch/metadata
COPY configs /opt/newswitch/configs
COPY backend/main.py backend/main_fastapi.py backend/app.py backend/sys_config.yaml \
     backend/auth.example.yaml /opt/newswitch/backend/
COPY backend/newswitch /opt/newswitch/backend/newswitch
# The default instrument is one simulated camera: the image runs without any hardware.
ENV PATH="/opt/newswitch/venv/bin:$PATH" \
    PYTHONPATH=/opt/newswitch/metadata \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NEWSWITCH_FRONTEND_DIR=/opt/newswitch/frontend/dist \
    NEWSWITCH_AUTH_DB=/opt/newswitch/backend/data/auth.db \
    NEWSWITCH_CONFIG=cam-test \
    BACKEND_HOST=0.0.0.0 \
    BACKEND_PORT=8069
# What has to survive an update is below backend/data, which docker-compose.yml mounts: the
# accounts, and of what a microscope.yml names its calibration and its recordings (relative to
# backend/) and the agent's database (relative to the working directory, hence this one).
WORKDIR /opt/newswitch/backend/data
USER pi
EXPOSE 8069
# FastAPI mode, which serves the frontend, as `just dev-backend` starts it. As an arkitekt agent:
# docker run ... python ../main.py arkitekt
# exec: uvicorn is PID 1 and receives SIGTERM from `docker stop`; the open live views are cut
# after 3 s, so that the shutdown finishes before Docker's 10 s are over.
CMD ["sh", "-c", "exec uvicorn main_fastapi:create --factory --app-dir /opt/newswitch/backend --ws-per-message-deflate false --timeout-graceful-shutdown 3 --host \"$BACKEND_HOST\" --port \"$BACKEND_PORT\""]
# python:slim has no curl, so probe with urllib
HEALTHCHECK --interval=10s --timeout=5s --retries=30 --start-period=30s \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:'+os.environ['BACKEND_PORT']+'/health', timeout=3).status == 200 else 1)"
