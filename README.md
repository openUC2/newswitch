# newswitch

ABSOLUTELY ALPHA

"Imswitch but new". This repo bears almost no resemblance to the original codebase, but aims to provide a
more web-stack-friendly, modern, and maintainable foundation for the same functionality.


## Quickstart

You need Python 3.11 or 3.12 with uv, Node 22+, Yarn 1.x and
[just](https://just.systems/man/en/). Run these commands from the repository root:

```bash
just install
just dev         # backend, then frontend: http://localhost:5473
```

`just dev` uses `backend/base_config.yaml`. Ports come from the root `.env`:
backend 8069, frontend 5473. To run with simulated devices, use
`NEWSWITCH_MODE=virtual just dev`.

### Start with a device YAML

```bash
NEWSWITCH_CONFIG=configs/machines/openuc2-first-cord-30059.yaml \
NEWSWITCH_MODE=hardware \
just dev
```

This starts both services. `uv` installs any missing Serial/CAN Python dependencies
before the backend starts; no separate `uv sync` is needed. Offline startup needs
those packages installed or cached. Camera packages and manufacturer SDKs are separate.

The YAML is validated before either service starts. A missing or invalid file
stops the command. Hardware connections are established afterwards; an HTTP health
check alone does not confirm they are connected.

The example is our Pi's four-axis Serial setup with one LED output. The mixed
Serial/CAN profile is `openuc2-first-cord-30059-mixed.yaml` in the same folder.
Adapt ports, addresses and calibration for other instruments. Paths in the YAML
refer to the machine running the backend, not the browser's computer.
See the [configuration examples](backend/configs/demos/README.md).

### Local microscope profiles

Sign in with a local administrator account and open **Account menu → Microscope
profiles**. Upload a device YAML (up to 1 MiB). Newswitch checks the device schema
and references before adding it. Give the profile a descriptive name. The selected
configuration continues to run until you choose **Activate**.

Finish experiments and stop the live view first. Activation restarts the backend,
rebuilds its device managers and reconnects the browser. The **Active** badge moves
once the new microscope agent is running. An invalid startup or a candidate that
takes more than 90 seconds to initialize causes a restart with the last confirmed
profile. Drivers that reconnect to absent hardware in the background still require
a physical connection check.

**Startup configuration** selects the site's normal device YAML again. The launcher
takes that YAML from `--config`, `NEWSWITCH_CONFIG` or the base settings. An uploaded
profile stays selected across service restarts. Administrators can rename a profile
and delete inactive uploads. Each microscope keeps its own library and selection.

The standard launchers (`just dev`, `just dev-backend`, Docker Compose and
`python main.py`) manage the restart. The default library is `data/profiles/`
relative to the backend's working directory, normally `backend/data/profiles/` on
the host. Set `NEWSWITCH_PROFILES_DIR` to choose another persistent directory.
Back up this directory and the site's startup YAML. The library stores original
uploads in SQLite and writes separate per-profile YAML files for runtime values.
For a virtual test, run `NEWSWITCH_MODE=virtual just dev` and upload one of
the files in [the example configurations](backend/configs/demos).

### Personal online profiles

With an openUC2 account linked to the microscope, open **Account menu →
Microscope profiles** as an administrator, or **Account menu → Online profiles**
as an operator. Choose **Connect to online profiles** if prompted. Upload a
device YAML to your account, rename it or delete it from the online list.

Administrators can choose **Save on this microscope** for offline use, or
**Save and activate** to save the file and open the usual microscope restart
confirmation. Downloading the same profile again reuses its local copy. A
local copy belongs to the microscope and keeps its name and contents when
someone renames or deletes the original online.

See the [profile service setup](deploy/profiles/README.md) to enable this feature.

### Start the backend separately

From `backend/`:

```bash
uv run --extra uc2 python main.py \
  --config configs/machines/openuc2-first-cord-30059.yaml \
  --mode hardware \
  --port 8069
```

`--config` selects the device YAML; relative paths resolve against `backend/`.
`--mode` accepts `hardware` or `virtual`. `--host` and `--port` set the listening
address and port. Explicit arguments override the corresponding environment
variables; otherwise the environment and base settings apply. Host and port not given
come from the root `.env`, as with `just`; a variable exported in the shell wins.

`main.py` prints, whatever `log_to_terminal` says, the files in use (base settings, the
device YAML read and the one saved on exit, the log file) and, once the backend listens, the
backend URL, the command that starts the frontend (`just dev-frontend` from the repository
root) with its URL, and how to stop both: the frontend with Ctrl+C in its terminal, the
backend with Ctrl+C **once**, then wait for `newswitch backend stopped`. A second Ctrl+C
aborts without saving the device configuration.

```bash
uv run python main.py --help
```

The same options work with `uv run --extra uc2 python -m newswitch.app`.
They belong to the Python entrypoint, not to uvicorn or `just dev`.

For this separate-start variant, run `just dev-frontend` in another terminal from
the repository root. If you change the backend port, pass it there too:
`BACKEND_PORT=9000 just dev-frontend`.

Run `just` to list the available recipes. See [Environment](#environment) for port
and frontend URL settings.

## The one rule: the backend comes up first

The frontend is **generated from the backend**. On every `vite dev` and `vite build`, the plugin at
`frontend/plugins/generate-app.ts` fetches three schema endpoints from a *running* backend —
`/schemas/implementations`, `/schemas/states`, `/schemas/locks` — and regenerates the typed hooks in
`frontend/src/apps/default/**` along with `frontend/blok.json`.

If the backend is **not** reachable, the codegen does **not** fail. It warns and silently falls back to
the committed generated files. 

> **If you start the frontend without the backend, you are developing against stale hooks and nothing will
> stop you.** `just dev` sequences the two and warns loudly if the backend never came up.

`frontend/blok.json` and `frontend/src/apps/default/**` are **committed on purpose**. Don't gitignore them.


## Common recipes

```bash
just install                 # install both halves + activate git hooks
just dev                     # both, correctly sequenced
just dev-backend             # backend only  -> :$BACKEND_PORT  (hot-reloads on edit)
just dev-frontend            # frontend only -> :$FRONTEND_PORT (backend must already be up)

just check                   # fmt-check + lint + types + tests
just fmt                     # ruff format + prettier, in place
just lint                    # ruff + eslint
just types                   # tsc against tsconfig.app.json
just test                    # pytest + vitest
just test-all                # also runs the backend integration tests
just drift-check             # is the committed codegen still in sync with the backend?

just build                   # frontend bundle + backend wheel/sdist
just clean                   # nuke .venv, node_modules, dist

just list-users               # list every account and its role (run on the appliance)
just reset-password user pw   # recovery: set a new password for an existing account
just create-admin user pw     # recovery: create a fresh admin account
```

### Codegen drift

Because the generator falls back silently, committed hooks can quietly diverge from the backend.
`just drift-check` (and the `codegen-drift` CI job) boots the backend, regenerates, and fails if the
result differs from what's committed. If it fails, run `just dev-backend`, then `cd frontend && yarn build`,
and commit the regenerated output.

### End-to-end tests with Playwright

The browser-based end-to-end tests cover authentication and user-management workflows. Playwright
starts a local backend and frontend with a disposable authentication database.

Install the Chromium browser once after installing the project dependencies:

```bash
cd frontend
yarn playwright install chromium
```

Run the tests from `frontend/`:

```bash
yarn e2e          # headless test run
yarn e2e:ui       # interactive Playwright UI
yarn e2e:headed   # run with a visible browser
yarn e2e:debug    # step through tests with the Playwright Inspector
yarn e2e:report   # open the HTML report from the latest run
```

To test openUC2 linking and sign-in, start Docker and run
`NEWSWITCH_E2E_KEYCLOAK=1 yarn e2e`. Playwright starts a temporary Keycloak
container on loopback port 8189 with a test realm and removes the container
when the run ends. The CI job enables this test. To run alongside a development
server, choose unused Newswitch ports with `BACKEND_PORT` and `FRONTEND_PORT`.

Tests live in `frontend/e2e/`, with shared helpers in `frontend/e2e/fixtures/`. Failed tests retain
screenshots, traces, and videos in `frontend/test-results/`; the HTML report is written to
`frontend/playwright-report/`. The CI workflow runs the same suite for backend or frontend changes
and uploads these diagnostics as an artifact when a run fails.

The E2E suite currently uses one shared disposable authentication database, so Playwright is
configured for a single worker and serial execution. See `frontend/playwright.config.ts` for the
complete runtime configuration.

### End-to-end test for camera

Cameras are driven through [uc2_cam_py](https://github.com/openUC2/UC2_cam_py) (extra `camera`).
This walkthrough tests the whole chain with its simulated camera, from loading the configuration
to the image in a debug window; no camera hardware and no frontend are needed.

**What happens on the way:**

1. `backend/base_config.yaml` is read. `camera_debug_window: true` asks for a window per camera,
   and `camera_recording_dir` sets where recordings go.
2. `NEWSWITCH_MODE=hardware NEWSWITCH_CONFIG=configs/camTest_config.yaml` overrides two settings:
   `use_virtual_microscope: false` (cameras are only used on real hardware) and the device file
   `configs/camTest_config.yaml`.
3. `config_io` validates that file, and `adapters.cameras()` finds the camera: a detector
   (`manufacturer: Simulated`) mapped by a `usb3-vision` controller.
4. `build_detector_manager()` creates the `UC2DetectorManager`, which calls
   `uc2_cam_py.create_camera(..., debug_window=True)`.
5. The debug window keeps the camera acquiring, so the window shows the live image from startup.

`camTest_config.yaml` also lists the first HikRobot USB3 camera found (slot 2). Without the MVS SDK
in the uc2_cam_py build, or without a connected camera, it is skipped with a warning
(`camera 'hik-cam' skipped: ...`) and only the simulated camera runs.

**Prerequisites:**

- Linux with a graphical session (X11, or Wayland with XWayland: `DISPLAY` must be set).
- Python 3.12 and a C++ compiler: uc2_cam_py is built from source.
- For HikRobot cameras only: the MVS SDK at the path `MVS_ROOT` names in `backend/pyproject.toml`
  (`[tool.uv] config-settings-package`, `/opt/MVS`). Without it uc2_cam_py builds with the
  simulated camera only, which is all this guide needs.
- The extra installed: `just install` (it syncs `--all-extras`) or `cd backend && uv sync --extra camera`.
  Check it with:

  ```bash
  cd backend && uv run python -c "import uc2_cam_py; print(uc2_cam_py.vendors())"
  ```

  It prints `['HikRobot', 'Simulated']` with the SDK, `['Simulated']` without.

**Steps** (paths are relative to `backend/`):

1. Validate the device file:

   ```bash
   uv run python -m newswitch.config_io configs/camTest_config.yaml
   ```

   It should list the controller and the detector `sim-cam` without errors.
2. Run the automated camera tests. They use the same simulated camera and never open a window:

   ```bash
   uv run pytest tests/test_uc2_detector.py tests/test_detector_selection.py tests/config_io/test_adapters.py
   ```

3. Start the backend with the camera configuration, from the repository root:

   ```bash
   NEWSWITCH_MODE=hardware NEWSWITCH_CONFIG=configs/camTest_config.yaml just dev-backend
   ```

4. A window **"uc2_cam_py debug - Simulated UC2-SIM SN SIM-0001"** opens. It shows a bright
   Gaussian spot that walks row by row over a 5 × 4 grid of the 640 × 480 sensor, 20 images per
   second. The terminal also prints `Initializing real hardware microscope managers`, followed
   by repeated `UC2 serial bus error ... reconnecting` warnings. Those come from stage and
   illumination looking for a UC2 board that is not there; they do not affect the camera.
5. Optional: run `just dev-frontend`. After login, the live view shows the same camera in the
   browser, next to the debug window.
6. Optional: record to disk. Call the action `start_live_view_and_save_to_disk` (there is no
   button yet; the frontend hook is `useStartLiveViewAndSaveToDisk`), e.g. with a token from
   `/auth/login`:

   ```bash
   TOKEN=$(curl -s -u <user>:<password> -X POST http://localhost:8069/auth/login \
     | python3 -c "import json, sys; print(json.load(sys.stdin)['token'])")
   curl -s -X POST http://localhost:8069/start_live_view_and_save_to_disk \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"args": {}, "cached": false, "log": true, "capture": false, "ephemeral": false}'
   ```

   The images are written as a `.uc2rb` file plus a `.json` sidecar to
   `backend/data/recordings/`, about 12 MB/s here, until `stop_live_view` (same call). A
   single saved snapshot: `capture_image_and_save_to_disk`.
7. Stop with Ctrl+C. The window closes and the runtime values are saved to
   `configs/camTest_config.persistent.yaml`; the main persistent file is not touched.

**Without frontend and `curl`:** the debug console starts the backend like `main.py` and drives
the detectors from the terminal (status, activate/deactivate, start/stop, exposure, gain, frame
rate, binning, ROI). It calls only the registered actions, as the frontend does:

```bash
cd backend
NEWSWITCH_MODE=hardware NEWSWITCH_CONFIG=configs/camTest_config.yaml BACKEND_PORT=8069 uv run -q python backend_cli.py
```

`BACKEND_PORT=8069` lets `just dev-frontend` connect at the same time (without it: 8099; unlike
`python main.py`, `backend_cli.py` does not read the root `.env`). The login is asked for, or taken from `NEWSWITCH_CLI_USER` /
`NEWSWITCH_CLI_PASSWORD`. Everything the backend itself prints goes to
`backend/data/backend_cli.log` (follow it with `tail -f`); `--verbose` shows it in the terminal
instead. `-q` keeps uv's own warnings out.

**A real camera:**

1. Copy the two camTest files and point the controller at the hardware: `protocol: gige-vision` or
   `usb3-vision`. In the detector, set the vendor as uc2_cam_py names it, e.g.
   `manufacturer: HikRobot`.
2. Select the camera with `serial_number` in its mapping entry. List the connected cameras with:

   ```bash
   uv run python -c "import uc2_cam_py; print(uc2_cam_py.list_devices())"
   ```

3. Remove the `vendor_options`; they are options of the simulated camera only.

Keys and options are described in `backend/configs/README.md`, section "Cameras".

**Troubleshooting:**

| Symptom | Cause |
| --- | --- |
| No window, and an error `debug_window=True: no X11 display available` | No display (headless session, or `DISPLAY` not set). The camera works anyway. |
| No window, and an error `this build has no X11 support` | uc2_cam_py was built without the X11 headers. Install `libX11-devel` (Fedora) or `libx11-dev` (Debian/Ubuntu), then `uv sync --extra camera --reinstall-package uc2-cam-py`. |
| Warning `uc2_cam_py cannot be imported`, virtual detector used | The extra is not installed, e.g. after a `uv sync` without `--extra camera` / `--all-extras`. |
| Warning `HikRobot cameras are not available`, `vendors()` only `['Simulated']` | uc2_cam_py was built without the MVS SDK: nothing usable at `MVS_ROOT` (`backend/pyproject.toml`). Install the SDK there, then `uv sync --all-extras --reinstall-package uc2-cam-py`. |
| No window and no warning | `use_virtual_microscope` is still `true`; check that `NEWSWITCH_CONFIG` reached the backend. |
| `camera_debug_window` should stay off | Set it to `false` in `backend/base_config.yaml`, e.g. on headless machines. |

### Commits

Commit messages must be [conventional](https://www.conventionalcommits.org/) — `feat:`, `fix:`, `chore:`,
etc. This is enforced by a commit-msg hook (installed by `just install`) because the release version and
changelog are derived from them: a malformed message means no release, or the wrong bump.

## Docker

```bash
just up          # docker compose up --build
just down
just down-hard   # ALSO drops the named volumes - see below
just logs
```

Compose is the one path with **no schema race**: the frontend's `depends_on` waits on a backend
healthcheck. The probe hits `/health`, which is public and needs no credentials; because uvicorn
serves nothing until startup completes, a healthy backend is also one whose schema endpoints answer.


## Authentication

The app sits behind a login backed by a small multi-user account store — several accounts, each with
one role (`admin`/`operator`/`viewer`/`analyst`). Accounts and sessions live in a SQLite file,
`backend/auth.db`, gitignored and created automatically on first run. See
[backend/docs/AUTH_DESIGN.md](backend/docs/AUTH_DESIGN.md) for the full design note (seeding, roles,
sessions, audit trail).

On a completely fresh clone, with no accounts yet, the backend seeds one `admin` account from the
legacy single-account file if present:

```bash
cp backend/auth.example.yaml backend/auth.yaml   # optional, then edit the password
```

With no `auth.yaml` and no `NEWSWITCH_AUTH_FILE` it seeds `admin`/`admin` and logs a warning, so a fresh
clone runs without setup — change that password once logged in. This seed only ever runs once, the
first time the account store is empty; `auth.yaml` is irrelevant again afterwards.

Once accounts exist, admins manage them from the UI (Account menu → Manage users) or the admin HTTP
API (`/auth/users`). For dev/debug work or a locked-out appliance where the web UI is unreachable, use
the recovery CLI (SSH or local shell only — it talks to the database directly, bypassing HTTP auth):

```bash
just list-users                       # every account and its role
just reset-password alice new-pass    # forgotten password: set a new one, revokes its sessions
just create-admin rescue rescue-pass  # every admin locked out: create a fresh one
```

### Optional Keycloak sign-in

Set these variables in the backend process environment to add **Sign in with
openUC2**. The local password form is available offline. The sign-in page only
enables online sign-in when the browser and the instrument backend can both
reach the provider. It rechecks while the sign-in page is open.

```env
NEWSWITCH_OIDC_ISSUER=http://localhost:8180/realms/openuc2
NEWSWITCH_OIDC_CLIENT_ID=newswitch
NEWSWITCH_OIDC_REDIRECT_URI=http://localhost:5173/login/keycloak/callback
```

For the local Keycloak stack, see [openUC2/auth-infrastructure](https://github.com/openUC2/auth-infrastructure).
Start Newswitch with `just dev` and open the frontend at the origin configured
in the callback URI. In deployment, use HTTPS and register the exact callback
URL in Keycloak. The backend needs to reach the issuer from its own network.
The web server needs to serve the frontend app at `/login/keycloak/callback`.

The client uses Authorization Code with PKCE (S256). An instrument admin
creates the local account and assigns its role in **Manage users**. The user
signs in locally, opens the account menu, and chooses **Link an openUC2
account**. After confirming their local password and signing in to openUC2,
they confirm the two account names. The link belongs to this instrument.
Admins can see and remove links in **Manage users**, including offline.

For recovery from the instrument shell, use the same `NEWSWITCH_AUTH_DB` as the
backend and the verified Keycloak user ID (the OIDC `sub`).

```bash
cd backend
uv run python -m newswitch.cli link-oidc alice http://localhost:8180/realms/openuc2 KEYCLOAK_USER_ID
uv run python -m newswitch.cli unlink-oidc alice http://localhost:8180/realms/openuc2
```

Both sign-in methods use the local user's role and session rules. Removing the
link revokes that account's active Newswitch sessions. Newswitch sign-out ends
the local session. The browser's Keycloak SSO session has its own lifetime.

### How it works

`POST /auth/login` takes HTTP Basic, checks the password (argon2) against `backend/auth.db`, and returns
a random, revocable session token — unlike the legacy single-account token, a restart does *not* log
everyone out, but `POST /auth/logout` (or a password change) revokes just that one session. The
frontend keeps the token in `localStorage` until logout.

The token then has to reach the backend over transports that carry credentials differently, because a
browser will only let you set headers on some of them:

| Channel | Carries the token as |
|---|---|
| `fetch` calls | `Authorization: Bearer <token>` |
| Websockets (`/ws`, `/stream/*`) | the first message after connect - a `WebSocket` cannot set headers |
| Images and zarr chunks | `?token=` - three.js' `TextureLoader` and zarrita cannot set headers either |

`/health`, `/auth/login` and `/schemas/*` stay public. `/schemas/*` has to be - the frontend's codegen
reads it at build time, before anyone could have logged in - and it exposes only the shape of the API,
no data and no control.

A rejected websocket closes with code **1008**, which the frontend treats as "log out", distinct from a
dropped connection it should retry.


## Environment

### Ports live in the root `.env`

Every port is defined **once**, in the committed root `.env` (defaults, not secrets):

```dotenv
BACKEND_HOST=0.0.0.0
BACKEND_PORT=8099
FRONTEND_PORT=5173
```

It propagates everywhere from there:

| Consumer | How it reads the file |
| --- | --- |
| `just` | `set dotenv-load` — exported into every recipe, and used for `wait-backend`'s health URL |
| `docker compose` | interpolation for the published ports, plus an `environment:` block so the value also reaches inside each container |
| `frontend/.env`, `.env.docker` | `${BACKEND_PORT:-8099}` in the URLs; an exported value wins, the fallback keeps a bare `yarn dev` working |
| `vite.config.ts` | `server.port` / `preview.port` from `FRONTEND_PORT` |
| backend | `newswitch.app:main` (`python main.py`) loads the file itself, exported values win; `backend/test.py` reads `os.environ`; the Dockerfile sets matching `ENV` defaults |
| CI | a "Load the ports from .env" step exports them into `$GITHUB_ENV` |

To change a port for one run, export it — a shell variable beats the file in all of the above:

```bash
BACKEND_PORT=9000 just dev      # backend, health check, codegen URLs and vite all follow
BACKEND_PORT=9000 just up       # same for compose (published port + container port)
```

To change it for good, edit the root `.env`. One caveat: `frontend/blok.json` records the schema URLs it
was generated from, ports included, so a *permanent* port change means regenerating and committing it.
An ad-hoc `BACKEND_PORT=... yarn dev` will dirty that file — `git checkout -- frontend/blok.json` after.
CI is unaffected: it reads the same `.env`.

### Frontend URLs

`frontend/.env` holds committed, non-secret **localhost defaults** whose ports interpolate the root `.env`.
To point at a different machine, create an untracked `frontend/.env.local` (it overrides `.env`, and is
gitignored):

```dotenv
VITE_BACKEND_URL=http://my-lab-box:${BACKEND_PORT:-8099}
VITE_WEBSOCKET_URL=ws://my-lab-box:${BACKEND_PORT:-8099}/ws
VITE_SCHEMA_IMPLEMENTATION_URL=http://my-lab-box:${BACKEND_PORT:-8099}/schemas/implementations
VITE_SCHEMA_STATES_URL=http://my-lab-box:${BACKEND_PORT:-8099}/schemas/states
VITE_SCHEMA_LOCKS_URL=http://my-lab-box:${BACKEND_PORT:-8099}/schemas/locks
```

Apart from `BACKEND_HOST` / `BACKEND_PORT`, the backend reads no `.env` — the rest is configured in
`backend/base_config.yaml`, read by `ImswitchConfig` (`backend/newswitch/app.py`).

## Releases

One version for the whole repo, one tag (`vX.Y.Z`), **GitHub Releases only**.

Pushing [conventional commits](https://www.conventionalcommits.org/) to `main` triggers
`.github/workflows/release.yml`, which runs semantic-release from the root `release.config.cjs`. It bumps
`backend/pyproject.toml` **and** `frontend/package.json` to the same version, rebuilds the frontend *after*

Preview what a release would do, without tagging or pushing:

```bash
just release-dry
```


A full local dry run also needs a `GITHUB_TOKEN` in the environment (the GitHub plugin verifies auth even
in `--dry-run`). In CI, both the URL and the token come from the Actions checkout automatically.

