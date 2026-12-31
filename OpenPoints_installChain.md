# Open points: install chain (Docker image, GitHub Actions, Raspberry Pi)

One entry per open point: number, date logged, short description, detailed description.
Delete an entry once it is done; numbers are not reused. Next free number: **18**.
Entries that need a change in **another repository** say so in their heading
(`[OTHER REPO: <name>]`).

The chain itself: `Dockerfile`, `docker/`, `.github/workflows/build-container.yml`; how to
install it on a Pi: [docs/INSTALL-RPI.md](docs/INSTALL-RPI.md).

---

## 1 · 2026-11-17 · Licence of the camera drivers

uc2_cam_py's wheels, and with them this image, contain the libraries of HikRobot, Daheng and
ToupTek, and the driver packages are public release assets (`External/drivers.toml` of UC2_cam_py).
Decision 2026-12-19: all of it stays public for now; the manufacturers' terms are to be clarified
later. ImSwitch already ships such drivers the same way.

## 4 · 2026-11-17 · X11 for the camera debug window

`libx11-6` is in the image because uc2_cam_py's wheel is linked against it, for the window that
`camera_debug_window` in `backend/sys_config.yaml` switches on (off by default). Without it the
import fails, also when no window is wanted. Loading it only for the window would be a change in
UC2_cam_py. Only for the window are also `docker/docker-compose.x11.yml`, `xauth` in
`docker/rpi-host-setup.sh` and the section "Camera debug window" of `docs/INSTALL-RPI.md`.

## 7 · 2026-11-17 · Keep the pinned base images up to date

The `Dockerfile` pins `ghcr.io/astral-sh/uv:0.12.24-python3.12-trixie-slim`
by digest (reproducible builds). Nothing updates it: add Dependabot (`docker` ecosystem) or
updatecli. `node:22-slim` (frontend stage) is a floating tag; pin it too.

## 8 · 2026-11-17 · Device access of the container: USB cameras, GigE, CAN

`docker/docker-compose.yml` follows ImSwitch's Forklift compose (cgroup rules 188 and 166 for
USB serial, groups tty/dialout/video/plugdev) and adds `a 189:* rwm` for raw USB, which
HikRobot USB3 Vision cameras need. Verified on an amd64 host (2026-11-17, MV-CA023-10UM): the
container finds and opens the camera and grabs frames. On the Pi 5 (arm64, image `pr-11`,
2026-11-18) the container finds the camera too (`list_cameras()`), but no images reach the
frontend: that image had no `ffmpeg`, which encoded the live view then. The live view of today
needs none. Not covered yet:
- GigE cameras: discovery by broadcast needs `network_mode: host` (or macvlan), plus the
  sysctl settings of `docker/host/80-hikrobot-cameras.conf`;
- CAN over socketcan (`can0` of a CAN HAT lives in the host's network namespace): needs
  `network_mode: host`. CAN over a USB-CAN adapter (serial) already works through the cgroup
  rules.

## 10 · 2026-11-17 · Instrument of the lab Pi with its camera

The instruments of the openUC2 rigs leave the camera out where the old MVS SDK did not fit
uc2_cam_py. With the drivers in the wheel it can be added (see `configs/hik-test` and
`configs/touptek-test` for the camera entries).

## 13 · 2026-11-17 · [OTHER REPO: os-rpi] Forklift package for newswitch

2026-12-19: that branch runs the old image. For the new one it needs: no `command` and no
`NEWSWITCH_MODE` (the image starts newswitch itself), an instrument's name in `NEWSWITCH_CONFIG`,
the data folder mounted at `/opt/newswitch/backend/data`, the udev rules of Daheng and ToupTek, and
a version tag, which updatecli can follow.

2026-12-11: on the branch `newswitch` of os-rpi, with ImSwitch disabled there; the API answers
below `/newswitch/api` for it. Delete this entry once that branch is merged.

openUC2 OS deploys ImSwitch as `deployments/imswitch.pkg`; newswitch has no package yet. Add
`deployments/newswitch.pkg` modelled on it:
- `deployment.compose.yml` with the image pinned by tag and digest
  (`ghcr.io/openuc2/newswitch:sha-...@sha256:...`), the devices and groups of
  `docker/docker-compose.yml`, the data folders of #5 and a `volume-setup` service;
- features: HikRobot cameras (udev, sysctl, usbfs, see #14), `frontend` for the Caddy ingress
  under `/newswitch` (the image already serves the frontend there; the API paths behind the
  prefix still need a decision), firewall;
- `newswitch.deploy.yml` with `disabled: true` at first;
- updatecli for new images.
This replaces `docker/docker-compose.yml` and `docker/rpi-host-setup.sh` on openUC2 OS.

## 14 · 2026-11-17 · [OTHER REPO: os-rpi] Feature hikrobot-cameras on the level of MVS 5.1.1

The feature in `deployments/imswitch.pkg` carries the values of MVS 3.0.1 (its comments cite
`MVS-3.0.1_aarch64_20241128.deb`). MVS 5.1.1 additionally sets `usbfs_memory_mb = 2000`
(`set_usbfs_memory_size.sh`) for USB3 cameras. Update the feature (or a shared camera package
for ImSwitch and newswitch); `docker/host/` holds the values.

## 15 · 2026-11-17 · [OTHER REPO: os-rpi] ImSwitch and newswitch must not run at the same time

Only one application may own the serial controller (and the cameras). On openUC2 OS this is
manual today (`forklift plt disable-depl imswitch`, see `docs/INSTALL-RPI.md`). With a
newswitch package (#13) the two deployments should exclude each other.

## 16 · 2026-11-17 · [OTHER REPO: os-rpi / openUC2 docs] Documentation

- docs.openuc2.com has no installation guide for newswitch (nor a working one for ImSwitch);
  add one based on `docs/INSTALL-RPI.md` once #13 exists.
- `docs/PI-HARDWARE-DEVELOPMENT.md` (this repository) describes the native installation on
  the lab Pi (systemd user services); decide whether it stays as a developer setup or is
  replaced by the container.

## 17 · 2026-12-19 · The native part is not in the image

The extra `native` (`backend/native`, Rust) streams acquisitions into mikro while they run. The image
leaves it out, as it would need a Rust toolchain in the build; acquisitions are then written to mikro
at their end. A wheel of it, built as uc2_cam_py's is, would fit in.
