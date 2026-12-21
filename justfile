set shell := ["bash", "-uc"]

# Ports live in the root .env (committed defaults). dotenv-load exports them into every
# recipe, and env(...) makes them usable in the just expressions below. A variable already
# exported in the shell wins over the file, so `BACKEND_PORT=9000 just dev` works.
set dotenv-load := true

BACKEND_HOST := env("BACKEND_HOST", "0.0.0.0")
BACKEND_PORT := env("BACKEND_PORT", "8099")
FRONTEND_PORT := env("FRONTEND_PORT", "5173")
MIKRO_PORT := env("MIKRO_PORT", "6580")
# What FastAPI mode serves: newswitch as its description wires it; optismall.simulate:create is
# its twin (dev-fake).
BACKEND_APP := env("BACKEND_APP", "main_fastapi:create")
RUSTFS_PORT := env("RUSTFS_PORT", "6890")

BACKEND_HEALTH := "http://localhost:" + BACKEND_PORT + "/health"
MIKRO_GRAPHQL := "http://localhost:" + MIKRO_PORT + "/graphql"
# Where the backend finds the mikro stack: its token is the static one in deploy/mikro/mikro.yaml.
MIKRO_ENV := "MIKRO_URL=http://localhost:" + MIKRO_PORT + " MIKRO_DATALAYER_URL=http://localhost:" + RUSTFS_PORT + " MIKRO_TOKEN=newswitch-dev"

# List available recipes
default:
    @just --list

# ---------- setup ----------

# Install python + node dependencies, and activate the git hooks
install:
    cd backend && uv sync --all-extras --dev   # optismall (../optismall) comes with --dev
    cd frontend && yarn install --frozen-lockfile
    # Without this the commit-msg / pre-commit hooks never activate for a fresh clone.
    npx --yes lefthook install

# ---------- dev ----------
# Two modes, one app (backend/app.py: every action, state and blok, whatever the microscope has).
# Agent mode (agent), the standard one, is the arkitekt app alone: the arkitekt server provides
# mikro and shows the UI. FastAPI mode (dev*) serves it to the newswitch frontend and always runs
# with mikro: the stack in docker, started first, and nothing starts if it does not come up.
#
# --ws-per-message-deflate false: the live view compresses its frames itself; this compressing
# every one again on the event loop takes a core and most of the frame rate (uvicorn does so by default).

# Any instrument works: the frontend's hooks are generated from the committed schema export
# (just export-schemas), not this backend.
# FastAPI mode: mikro (docker), backend and frontend -> http://localhost:$FRONTEND_PORT
dev app=BACKEND_APP: mikro
    #!/usr/bin/env bash
    set -uo pipefail
    export {{MIKRO_ENV}}
    trap 'trap - EXIT; kill 0' EXIT INT TERM
    (cd backend && exec uv run uvicorn {{app}} --factory --ws-per-message-deflate false --host {{BACKEND_HOST}} --port {{BACKEND_PORT}} --reload --timeout-graceful-shutdown 3) &
    just wait-backend || echo "!! backend unreachable - the frontend will show it as offline" >&2
    echo "frontend -> http://localhost:{{FRONTEND_PORT}}"
    (cd frontend && exec yarn dev) &
    wait

# FastAPI mode on the fake microscope's twin (optismall): a simulated instrument, with hidden errors
dev-fake:
    NEWSWITCH_CONFIG=configs/fake-microscope/microscope.yml just dev optismall.simulate:create

# FastAPI mode, the backend alone: mikro (docker) and backend -> http://localhost:$BACKEND_PORT (hot-reloads on edit)
dev-backend: mikro
    cd backend && {{MIKRO_ENV}} uv run uvicorn main_fastapi:create --factory --ws-per-message-deflate false --host {{BACKEND_HOST}} --port {{BACKEND_PORT}} --reload --timeout-graceful-shutdown 3

# Binding, port and allowedHosts live in vite.config.ts, so no flags needed here.
# The frontend alone, for a backend `just dev-backend` runs -> http://localhost:$FRONTEND_PORT
dev-frontend:
    cd frontend && yarn dev

# Agent mode: newswitch as an arkitekt app, and nothing else: no frontend, no mikro stack. It logs
# in to the arkitekt server fakts finds (--url / $FAKTS_URL), which provides mikro (and its
# storage), streams the cameras through lovekit and shows the agent's bloks. Needs the extra 'agent'.
#   NEWSWITCH_CONFIG=configs/fake-microscope/microscope.yml just agent --url <server>
# Agent mode (the standard one): the arkitekt app alone, with mikro from the server fakts finds
agent *args:
    cd backend && uv run --extra agent python app.py {{args}}

# ---------- the twin (optismall) ----------
# newswitch simulates nothing: optismall (../optismall) traces a description into the
# predictions.yml beside it, and is the digital twin newswitch runs on for development and tests.

#   just predict                  # every instrument and the reference microscope
#   just predict johannes-frame
#   just predict --check          # fail if one is missing or stale (CI)
# Rewrite the predictions.yml of the instruments named (default: all): after a description changes
predict *args:
    cd backend && uv run python -m optismall predict {{args}}

# Its files are its own (<name>.everything: database, images, cache, calibration).
# --mode virtual | unwired, --test-pattern; --force and --url <server> pass on to the agent.
#   just simulate fake-microscope --url <server>
# The agent on a description's twin (optismall): nothing real touched, everything simulated
simulate instrument *args:
    cd backend && uv run --extra agent python -m optismall simulate {{instrument}} {{args}}

# The whole loop on one instrument's twin: what it predicts, what images measure, what was true
check-instrument instrument:
    cd backend && uv run python -m optismall check {{instrument}}

# optismall's own tests (tracing, naming, roles, the twin), with the backend's virtual environment
test-optismall *args:
    cd backend && uv run pytest ../optismall/tests -k "not integration" {{args}}

# A rig's description run as its digital twin: its drivers on a virtual board, cameras rendered,
# nothing real touched (optismall, run virtual). It is its own device to the server
# (ARKITEKT_DEVICE_ID, unless set: <host>-<instrument>-twin) with its own mesh node (its state in
# backend/.arkitekt/state-<instrument>-twin: one node per state folder), so it runs beside the real
# rig rather than taking over its connection; the first start asks for a login.
#   just twin johannes-frame --url <server>
twin instrument *args:
    cd backend && ARKITEKT_DEVICE_ID="${ARKITEKT_DEVICE_ID:-$(hostname)-{{instrument}}-twin}" XDG_STATE_HOME="${XDG_STATE_HOME:-$PWD/.arkitekt/state-{{instrument}}-twin}" uv run --extra agent python -m optismall simulate {{instrument}} --mode virtual {{args}}

# The network tested, not the camera: any description, everything simulated, each camera's stream
# sending the time it sends and a frame number (optismall, --test-pattern), as its own device with
# its own mesh node too (<host>-<instrument>-debug).
#   just debug-stream johannes-frame --url <server>
debug-stream instrument *args:
    cd backend && ARKITEKT_DEVICE_ID="${ARKITEKT_DEVICE_ID:-$(hostname)-{{instrument}}-debug}" XDG_STATE_HOME="${XDG_STATE_HOME:-$PWD/.arkitekt/state-{{instrument}}-debug}" uv run --extra agent python -m optismall simulate {{instrument}} --test-pattern {{args}}

# newswitch's native module (backend/native, Rust): acquisitions streamed into mikro exposure by
# exposure, straight from the camera's ring. Needs a Rust toolchain (rustup, in ~/.cargo/bin).
native:
    cd backend && PATH="$HOME/.cargo/bin:$PATH" uv pip install --reinstall-package newswitch-native ./native

# The UC2 bus of the description NEWSWITCH_CONFIG names: what is on it, and its firmware.
# Talks to the port itself: stop whatever holds it (a server, ImSwitch) first. Needs the extra 'uc2'.
#   just uc2 scan | status | flash --dry-run | flash [--node 11] [--no-board] [--yes]
# The UC2 bus: scan it, compare its firmware with the description's, flash it
uc2 *args:
    cd backend && uv run --extra uc2 python -m newswitch.tools.uc2 {{args}}

# What the CAN bus carries, decoded as it happens: what the Pi sends (->) and the nodes answer (<-).
# It only listens, so it runs beside the agent; the node names come from NEWSWITCH_CONFIG (or --config).
#   just canbus [--all] [--node Z] [--channel can0] [--config configs/johannes-frame]
# Watch the CAN bus: every command and answer, decoded (listens only)
canbus *args:
    cd backend && uv run --inexact --extra uc2 python -m newswitch.tools.canbus {{args}}

# What the agent declares, as `arkitekt plugin build` compiles it: no instrument is read
agent-inspect:
    cd backend && env -u NEWSWITCH_CONFIG uv run --extra agent arkitekt inspect all app --json

# It keeps running after `just dev` stops, and keeps its data; `just mikro-down` stops it.
# Start the mikro stack in docker (images and their metadata, for FastAPI mode) and wait for it
mikro:
    docker compose --profile mikro up -d mikro
    just wait-mikro

# Stop the mikro stack; its data stays in the mikro-db and mikro-rustfs volumes
mikro-down:
    docker compose --profile mikro stop mikro mikro-redis mikro-db rustfs

# Block until mikro's GraphQL endpoint answers
wait-mikro url=MIKRO_GRAPHQL:
    #!/usr/bin/env bash
    set -uo pipefail
    echo "waiting for mikro at {{url}} ..."
    for _ in $(seq 1 60); do
      if curl -sf "{{url}}" >/dev/null 2>&1; then echo "mikro is up"; exit 0; fi
      sleep 1
    done
    echo "mikro did not answer within 60s" >&2
    exit 1

# Block until the backend's schema endpoints answer
wait-backend url=BACKEND_HEALTH:
    #!/usr/bin/env bash
    set -uo pipefail
    echo "waiting for backend at {{url}} ..."
    for _ in $(seq 1 60); do
      if curl -sf "{{url}}" >/dev/null 2>&1; then echo "backend is up"; exit 0; fi
      sleep 1
    done
    echo "backend did not answer within 60s" >&2
    exit 1

# Vite's test mode skips backend schema codegen so an E2E run cannot dirty the committed
# generated frontend files. No mikro: the E2E specs cover login and accounts, and CI has no stack.
# The backend runs on its instrument's twin: CI has neither a board nor a camera.
# Isolated backend + frontend for Playwright (not a way to run newswitch)
dev-e2e:
    #!/usr/bin/env bash
    set -euo pipefail
    trap 'trap - EXIT; kill 0' EXIT INT TERM
    rm -f frontend/test-results/e2e-auth.db
    (cd backend && NEWSWITCH_AUTH_DB=../frontend/test-results/e2e-auth.db exec uv run uvicorn optismall.simulate:create --factory --ws-per-message-deflate false --host {{BACKEND_HOST}} --port {{BACKEND_PORT}}) &
    just wait-backend
    (cd frontend && exec yarn dev --mode test) &
    wait

# ---------- quality ----------

lint:
    cd backend && uv run ruff check .
    cd frontend && yarn lint

# Format everything in place
fmt:
    cd backend && uv run ruff format .
    cd frontend && yarn prettier --write "src/**/*.{ts,tsx,css}" "plugins/**/*.ts"

# Fail if anything is unformatted (used by CI / the pre-commit hook)
fmt-check:
    cd backend && uv run ruff format --check .
    cd frontend && yarn prettier --check "src/**/*.{ts,tsx,css}" "plugins/**/*.ts"

# NOTE: not `tsc --noEmit` - the root tsconfig is a solution config with `files: []`,
# so a non-build tsc there checks ZERO files and passes trivially.
types:
    cd frontend && yarn types

# Fast tests, both halves (no running server needed)
test: test-backend test-optismall test-frontend

test-backend:
    cd backend && uv run pytest -k "not integration"

test-frontend:
    cd frontend && yarn test

# Everything, including integration tests
test-all:
    cd backend && uv run pytest
    cd backend && uv run pytest ../optismall/tests
    cd frontend && yarn test

check: fmt-check lint types test

# ---------- accounts ----------

# List every account and its role (run on the appliance itself)
list-users:
    cd backend && uv run python -m newswitch.infra.accounts.cli list-users

# Recovery: set a new password for an existing account, e.g. after it's forgotten
reset-password username password:
    cd backend && uv run python -m newswitch.infra.accounts.cli reset-password {{username}} {{password}}

# Recovery: create a fresh admin account, e.g. if every admin got locked out
create-admin username password:
    cd backend && uv run python -m newswitch.infra.accounts.cli create-admin {{username}} {{password}}


# Write the schemas of a complete microscope (newswitch/reference/complete-microscope) into
# frontend/schemas/, which the frontend's codegen generates its typed hooks from.
export-schemas:
    cd backend && uv run python -m newswitch.infra.export_schemas

# Fail if the committed schema export or generated frontend code is stale.
drift-check: export-schemas
    #!/usr/bin/env bash
    set -euo pipefail
    cd frontend && yarn build >/dev/null
    cd ..
    paths="frontend/schemas frontend/src/apps"
    if ! git diff --quiet -- $paths; then
      echo "!! the schema export or the generated code is out of date:" >&2
      git diff --stat -- $paths >&2
      echo "!! commit the result of 'just drift-check' (it just regenerated both)" >&2
      exit 1
    fi
    echo "schema export and generated code match the backend"

# ---------- build ----------

# Frontend bundle + backend wheel/sdist
build:
    cd frontend && yarn build
    cd backend && uv build --out-dir dist

clean:
    rm -rf backend/.venv backend/dist backend/.pytest_cache backend/.ruff_cache
    rm -rf frontend/node_modules frontend/dist blok.zip
    find . -name __pycache__ -type d -prune -exec rm -rf {} +

# ---------- docker ----------

up:
    docker compose up --build

down:
    docker compose down

# Also drops the named venv / node_modules volumes (needed after a dependency change)
down-hard:
    docker compose down -v

logs:
    docker compose logs -f

# ---------- production image (Dockerfile, docker/docker-compose.yml) ----------

PROD_COMPOSE := "docker compose -f docker/docker-compose.yml"

# Build the production image for this machine's platform as newswitch:local
# (with a wheel in docker/wheels: that uc2_cam_py instead of the released one)
prod-build tag="newswitch:local":
    docker buildx build --load -t {{tag}} .

# Run the production image (settings: docker/.env, see docker/.env.example)
prod-up:
    {{PROD_COMPOSE}} up -d

prod-down:
    {{PROD_COMPOSE}} down

prod-logs:
    {{PROD_COMPOSE}} logs -f

# Take uc2_cam_py's newest release, or the one named (just update-camera 4.1.0): pyproject.toml and uv.lock
update-camera version="":
    #!/usr/bin/env bash
    set -euo pipefail
    version="{{version}}"
    if [[ -z "$version" ]]; then
        version="$(curl -fsSL https://api.github.com/repos/openUC2/UC2_cam_py/releases/latest \
            | python3 -c 'import json, sys; print(json.load(sys.stdin)["tag_name"].removeprefix("v"))')"
    fi
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "not a version: $version" >&2; exit 1; }
    sed -i -E "s#(UC2_cam_py/releases/download/)v[0-9.]+/uc2_cam_py-[0-9.]+-#\1v$version/uc2_cam_py-$version-#" backend/pyproject.toml
    cd backend && uv lock
    echo "uc2_cam_py $version"

# ---------- release ----------

# Dry-run the unified release locally (no push, no tag)
release-dry:
    npx -y \
      -p semantic-release@24 \
      -p @semantic-release/changelog \
      -p @semantic-release/exec \
      -p @semantic-release/git \
      -p @semantic-release/github \
      -p conventional-changelog-conventionalcommits \
      semantic-release --dry-run --no-ci
