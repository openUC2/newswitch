# Camera drivers: from the manufacturer to the microscope

newswitch installs no camera SDK. The libraries of HikRobot, Daheng and ToupTek are inside the
Python package [uc2_cam_py](https://github.com/openUC2/UC2_cam_py), which newswitch installs as a
ready-built wheel (extra `camera`).

```mermaid
flowchart TB
  subgraph mirror["Driver packages (GitHub release assets of openUC2)"]
    hik["HikRobot MVS 5.1.1"]
    dah["Daheng Galaxy 2.4"]
    tou["ToupTek Toupcam 60"]
  end
  subgraph cam["UC2_cam_py"]
    list["External/drivers.toml<br>URL + SHA-256 of each package"]
    wheels["GitHub Actions: wheels<br>build on arm64 and x86_64, test"]
    rel["Release vX.Y.Z<br>uc2_cam_py-…-aarch64.whl<br>uc2_cam_py-…-x86_64.whl"]
  end
  subgraph ns["newswitch"]
    lock["backend/pyproject.toml + uv.lock<br>wheel URL + SHA-256"]
    img["GitHub Actions: build-container<br>uv sync --extra camera"]
    ghcr["ghcr.io/openuc2/newswitch:X.Y.Z"]
  end
  subgraph pi["Raspberry Pi"]
    pallet["os-rpi pallet<br>image version, udev rules, USB memory"]
    subgraph ctr["newswitch container"]
      be["backend"]
      wk["uc2_cam_worker_touptek<br>one process per camera"]
      so["_touptek/…/libtoupcam.so<br>inside the wheel"]
    end
    usb["USB camera"]
  end
  hik & dah & tou --> wheels
  list --> wheels
  wheels -- "tag vX.Y.Z" --> rel
  rel -- "update-camera: pull request" --> lock
  lock --> img --> ghcr
  ghcr -- "updatecli: pull request" --> pallet --> ctr
  be <-- "images in shared memory" --> wk
  wk -- loads --> so
  wk <-- "/dev/bus/usb" --> usb
  rel -. "uv pip install …whl: debugging without a container" .-> pi
```

## What runs where

| Step | Where | Started by |
|---|---|---|
| Host a driver package | release assets, listed in `External/drivers.toml` of UC2_cam_py | by hand, once per driver version |
| Build and test the wheels, publish them | UC2_cam_py, workflow `wheels` | pushing a tag `vX.Y.Z` |
| Take the new wheels | here, workflow `update-camera` (or `just update-camera`) | daily, or by hand: opens a pull request |
| Build the image | here, workflow `build-container` | every pull request, `main`, and every release |
| Take the new image | os-rpi, updatecli | weekly: opens a pull request |

## At runtime

- The backend never loads a manufacturer's library. uc2_cam_py starts one process per camera
  (`uc2_cam_worker_mvs`, `_daheng`, `_touptek`), which loads the copy in its own package. A driver
  that crashes takes down its camera only, and the drivers cannot get in each other's way. A driver
  installed on the host or in `/opt` is not used.
- Of the system, the wheel needs `libx11-6` and, for Daheng, `libgomp1`. It runs on Linux with
  glibc 2.36 or newer: Debian 12 and 13, Raspberry Pi OS, Ubuntu 24.04.
- The host must let the container at the camera: the udev rule of its USB vendor, enough memory for
  USB transfers, and the devices passed through (`docker/docker-compose.yml`).
- Daheng on a Raspberry Pi 5 needs the kernel with 4 KB pages (`kernel=kernel8.img` in
  `/boot/firmware/config.txt`): its ARM library does not load with the default of 16 KB.

## Debugging

```bash
# Which drivers are in the image, and which cameras are found
docker compose -f docker/docker-compose.yml exec server \
  python -c "import uc2_cam_py as u; print(u.__version__, u.vendors(), *u.list_cameras(), sep='\n')"

# The same package on the Raspberry Pi itself, without a container
uv venv --python 3.12 && uv pip install https://github.com/openUC2/UC2_cam_py/releases/download/v<X.Y.Z>/<wheel>
.venv/bin/uc2_cam_py          # pick a camera and show it live

# A change to uc2_cam_py that is not released: docker/wheels/README.md
```

Only one program can have a camera: stop newswitch before opening it elsewhere.
