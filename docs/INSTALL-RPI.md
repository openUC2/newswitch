# Installing newswitch on a Raspberry Pi 5 (container image)

newswitch runs on the Pi as one container: the image `ghcr.io/openuc2/newswitch` holds the
backend, the built frontend and the camera drivers of HikRobot, Daheng and ToupTek
([CAMERA-DRIVERS.md](CAMERA-DRIVERS.md)). It serves everything
on port **8069**: the user interface under `/newswitch/`, the HTTP API and the websockets.
This follows how ImSwitch is shipped (image built by GitHub Actions, pulled on the Pi).

Status: alpha. Open points of this install chain: [OpenPoints_installChain.md](../OpenPoints_installChain.md).

The commands below run on the Pi, over SSH. `<pi>` is its host name or IP address.

---

## 1. Requirements

- Raspberry Pi 5 (8 GB recommended) with a 64-bit OS based on Debian 13 "trixie":
  **openUC2 OS** (Docker included) or **Raspberry Pi OS Lite 64-bit**.
- Login user `pi` (uid 1000) with sudo rights, reachable over SSH.
- Internet access to `github.com` and `ghcr.io`.
- Free space on the SD card for the image (about 1 GB, twice that during an update;
  `docker system df` shows it).

```bash
ssh pi@<pi>          # ssh -Y pi@<pi> if you want the camera debug window (section 9)
```

## 2. Stop ImSwitch (and other newswitch installations)

Only one application may use the serial controller and the cameras.

```bash
# openUC2 OS: switch the ImSwitch deployment off (undo: enable-depl, then apply)
forklift plt disable-depl imswitch && forklift plt apply

# ImSwitch started with plain Docker instead:
docker ps                                    # name of the ImSwitch container
docker stop imswitch-server-1
docker update --restart=no imswitch-server-1 # so that it does not return after a reboot

# The native newswitch development setup (docs/PI-HARDWARE-DEVELOPMENT.md), if present:
systemctl --user stop newswitch-backend newswitch-frontend
```

## 3. Install Docker (Raspberry Pi OS only)

openUC2 OS already has Docker. On plain Raspberry Pi OS:

```bash
curl -fsSL https://get.docker.com | sudo sh
```

## 4. Get the deployment files and set up the host

The repository holds the compose file and the host setup script. Use a folder of its own;
`~/newswitch` may already be the native development checkout.

```bash
git clone --depth 1 --branch main https://github.com/openUC2/newswitch.git ~/newswitch-deploy
cd ~/newswitch-deploy
sudo bash docker/rpi-host-setup.sh
exit                 # log out and in again, so the new groups (docker, dialout, plugdev) apply
```

If `docker/rpi-host-setup.sh` is missing (`main` before the install chain is merged into it),
continue with section 4a.

`docker/rpi-host-setup.sh` makes the settings a container cannot make itself: udev rules for
HikRobot, Daheng and ToupTek cameras, network buffers for GigE cameras, the USB buffer memory for USB3 cameras
(`usbfs_memory_mb = 2000`), the groups of `pi`, and `xauth` for the debug window. Running it
again is harmless.

## 4a. Optional: deploy a branch other than `main`

To try a pull request, switch the clone to its branch and take the image of the pull request:

```bash
cd ~/newswitch-deploy
git remote set-branches --add origin <branch>
git fetch --depth 1 origin <branch>
git switch <branch>
```

In section 5, set `NEWSWITCH_IMAGE=ghcr.io/openuc2/newswitch:pr-<number>` (rebuilt with every push
to the branch) or `:sha-<commit>` (one fixed commit).

## 5. Configure

```bash
cd ~/newswitch-deploy
cp docker/.env.example docker/.env
nano docker/.env
```

- `NEWSWITCH_IMAGE`: which image to run. `ghcr.io/openuc2/newswitch:<version>` is a release,
  `:edge` the latest `main`, `:sha-<commit>` pins one commit, `:pr-<number>` is the build of a pull
  request. Available tags: <https://github.com/openUC2/newswitch/pkgs/container/newswitch>.
- `NEWSWITCH_CONFIG`: the instrument, a folder of `configs/` in the repository (they are in the
  image): `cam-test` is one simulated camera and needs no hardware, `hik-test` and `touptek-test`
  one USB3 camera without a UC2 board.

If the package is not public yet, log in to the registry once, with a GitHub token that has
the scope `read:packages`:

```bash
echo <token> | docker login ghcr.io -u <github-user> --password-stdin
```

## 6. Start

```bash
cd ~/newswitch-deploy
docker compose -f docker/docker-compose.yml pull
docker compose -f docker/docker-compose.yml up -d
docker compose -f docker/docker-compose.yml ps     # "healthy" after about 30 s
```

From now on newswitch starts by itself with every boot of the Pi (section 6a).

## 6a. Stopping, autostart and shutting down

**Autostart.** Section 6 is only needed once. Afterwards newswitch comes up with every boot
of the Pi: Docker starts at boot (the default on openUC2 OS and after get.docker.com), and the
compose file sets `restart: always`, as ImSwitch's deployment does. This holds even after
`docker compose ... stop`: a stopped container is started again at the next boot.

```bash
cd ~/newswitch-deploy
C="docker compose -f docker/docker-compose.yml"
$C ps                                   # is it running?
```

| Goal | Commands | Runtime data (accounts, calibration, recordings) |
|---|---|---|
| Pause until the next boot | `$C stop`, back with `$C start` | kept |
| Off for good, also after reboots | `docker update --restart=no newswitch-prod-server-1` then `$C stop` | kept |
| Back on, with autostart | `docker update --restart=always newswitch-prod-server-1` then `$C start` | kept |
| Remove the container | `$C down` (the image stays; `$C up -d` creates a new one) | kept (section 8) |
| Remove the data as well | `$C down --volumes` | **lost** |

After `docker update --restart=no`, `$C up -d` alone does not bring the autostart back: compose
keeps the existing container as long as its configuration is unchanged. Use
`docker update --restart=always` as in the table.

**Before running something else on the hardware**, switch the container off for good:
for example newswitch natively for debugging (`just dev`, `docs/PI-HARDWARE-DEVELOPMENT.md`),
the camera tools of uc2_cam_py, or ImSwitch. Only one application may use the camera and the
serial controller. A plain `$C stop` is not enough, because the container comes back at the
next boot and then holds both again.

```bash
docker update --restart=no newswitch-prod-server-1
$C stop
# afterwards, back to the container: docker update --restart=always newswitch-prod-server-1 && $C start
```

**Stop cleanly.** When newswitch stops, it closes running camera recordings and switches off what
it switched on, such as a camera's cooling. `$C stop`, `$C down` and shutting the Pi down give it
time for that: Docker sends SIGTERM and waits 10 s before killing the process.

```bash
sudo poweroff            # shut the Pi down; newswitch is stopped cleanly first
```

## 7. Check

```bash
curl -s http://localhost:8069/health

# Camera driver in the image, and the cameras it finds
docker compose -f docker/docker-compose.yml exec server \
  python -c "import uc2_cam_py; print(uc2_cam_py.vendors()); print(uc2_cam_py.list_cameras())"
# expected: HikRobot, Daheng, ToupTek, Simulated and V4L2, plus one CameraInfo per connected camera

docker compose -f docker/docker-compose.yml logs -f              # terminal output
docker compose -f docker/docker-compose.yml exec server tail -f ../backend.log   # full log
```

In a browser on another computer: `http://<pi>:8069/` (it forwards to `/newswitch/`). Log in
with **admin / admin** and change the password right away (account menu).

## 7a. Optional: measure how fast camera images are written to disk

uc2_cam_py's example `Examples/MeasureSaveTime.py` records images from the first HikRobot
camera with the package's own disk writer. It prints the write time and readout time per
image, the frame interval, the disk throughput and the camera's data rate.

The script is not in the image (the package is installed without its examples). Fetch it from
the uc2_cam_py release the image is built with, and run it in a one-off container of the same
service, with the same devices and groups. Only one process can open the camera, so stop
newswitch for the measurement.

```bash
cd ~/newswitch-deploy
C="docker compose -f docker/docker-compose.yml"

# Create the folder yourself: one that Docker creates belongs to root
mkdir -p ~/newswitch-measure
# The script, of the uc2_cam_py release named in backend/pyproject.toml
tag=$(grep -oPm1 'UC2_cam_py/releases/download/\K[^/]+' backend/pyproject.toml)
curl -fsSL -o ~/newswitch-measure/MeasureSaveTime.py \
  "https://raw.githubusercontent.com/openUC2/UC2_cam_py/$tag/Examples/MeasureSaveTime.py"

$C stop                                   # frees the camera
$C run --rm --no-deps -v ~/newswitch-measure:/measure server \
  python /measure/MeasureSaveTime.py --output /measure/SampleData.uc2rb --images 1000
$C start
```

- The checkout and the image should be the same commit (section 4a), so that the script
  matches the uc2_cam_py in the image.
- It measures the disk that `--output` lies on: here the Pi's home folder, i.e. the SD card.
  For a USB drive or an NVMe disk, mount a folder on it instead, e.g.
  `-v /media/<drive>/measure:/measure`.
- The writes land in the page cache first. With few images (the script's default is 100)
  the throughput shows the speed of the memory, not of the disk; 1000 images or more show
  the sustained speed.
- Further options: `--frame-rate`, `--buffer-size`, `--simulated` (no camera needed), `--help`.
  `--debug-window` also needs the X11 override of section 9
  (`$C -f docker/docker-compose.x11.yml run ...`).
- The recording stays in `~/newswitch-measure` (`SampleData.uc2rb` plus `.json`, about 2.2 MiB
  per image at 1920 x 1200 Mono8). Delete it afterwards.

## 8. Updating

```bash
cd ~/newswitch-deploy
git pull --ff-only          # compose file and scripts
docker compose -f docker/docker-compose.yml pull
docker compose -f docker/docker-compose.yml up -d
docker image prune -f       # remove the old image
```

Accounts, the agent's history, calibration and recordings survive: they are in the Docker volume
`newswitch-prod_data`, mounted at `/opt/newswitch/backend/data`. The log (`backend.log`) is not,
and starts anew. To back the data up:

```bash
docker run --rm -v newswitch-prod_data:/data:ro -v ~:/backup alpine tar czf /backup/newswitch-data.tar.gz -C /data .
```

## 9. Camera debug window (optional, X11)

uc2_cam_py can show each camera's newest image in a window of its own (`camera_debug_window: true`
in `backend/sys_config.yaml`; mount a changed copy over `/opt/newswitch/backend/sys_config.yaml`).
The container needs an X server for that. This is meant for debugging.

```bash
ssh -Y pi@<pi>                 # X11 forwarding: the window opens on your computer
echo $DISPLAY                  # e.g. localhost:10.0
cd ~/newswitch-deploy
docker compose -f docker/docker-compose.yml -f docker/docker-compose.x11.yml up -d
```

The override uses host networking (the SSH forwarding listens on the Pi's localhost) and
passes your X cookie into the container. The backend then listens on port 8069 of the Pi
directly. Without a display only an error is logged and everything else works. Back to
normal: `docker compose -f docker/docker-compose.yml up -d`.

On a Pi with its own desktop, start the same command from a terminal of the desktop session.

## 10. Building the image on the Pi (optional)

Normally GitHub Actions builds the image. To build a local checkout on the Pi instead (a few
minutes; nothing is compiled):

```bash
cd ~/newswitch-deploy
docker build -t newswitch:local .
echo "NEWSWITCH_IMAGE=newswitch:local" >> docker/.env
docker compose -f docker/docker-compose.yml up -d
```

With a uc2_cam_py that is not released: [docker/wheels/README.md](../docker/wheels/README.md).

## 11. Back to ImSwitch

```bash
cd ~/newswitch-deploy
docker compose -f docker/docker-compose.yml down
forklift plt enable-depl imswitch && forklift plt apply      # openUC2 OS
# or, plain Docker: docker update --restart=always imswitch-server-1 && docker start imswitch-server-1
```

## 12. Troubleshooting

| Symptom | Check |
|---|---|
| Container restarts, `unhealthy` | `docker compose -f docker/docker-compose.yml logs`: an unknown or invalid instrument (`NEWSWITCH_CONFIG`) stops the start with a message. |
| UI not reachable from another computer | `curl http://localhost:8069/health` on the Pi. If that works, the firewall blocks the port (openUC2 OS: firewalld, e.g. `sudo firewall-cmd --zone=nm-shared --add-port=8069/tcp`). |
| Serial controller not found | `ls -l /dev/serial/by-id/` on the Pi; the path must match the instrument's `microscope.yml`. Is ImSwitch still running (section 2)? |
| `list_cameras()` does not find the camera | `lsusb` (HikRobot `2bdf`, Daheng `2ba2`, ToupTek `0547` or `04b4`); `ls -l /dev/bus/usb/*/*` (the camera's node must be `crw-rw-rw-`, set by the udev rules of section 4); `cat /sys/module/usbcore/parameters/usbfs_memory_mb` must be 2000. |
| The log says a camera was "left out" | It follows why: not connected, in use by another program (ImSwitch?), or no permission. |
| No Daheng camera on a Raspberry Pi 5 | Its driver needs the kernel with 4 KB pages: `kernel=kernel8.img` under `[all]` in `/boot/firmware/config.txt`, then reboot. `getconf PAGESIZE` must say 4096. |

---

## For maintainers: how images are published

- `.github/workflows/build-container.yml` builds `linux/amd64` (runner `ubuntu-24.04`) and
  `linux/arm64` (native runner `ubuntu-24.04-arm`) and pushes `ghcr.io/openuc2/newswitch`
  with the tags of ImSwitch: `edge` (push to `main`), `sha-<commit>`, `pr-<number>`
  (pull requests from this repository), `beta` / `stable` (branches of these names), and
  `X.Y.Z` (tags `vX.Y.Z`).
- `X.Y.Z` is built when semantic-release publishes a version: `release.yml` starts the workflow.
- The camera drivers come in uc2_cam_py's wheel, see [CAMERA-DRIVERS.md](CAMERA-DRIVERS.md).
- The layer cache is in the registry (`buildcache-amd64`, `buildcache-arm64`), as ImSwitch's.
- The package `ghcr.io/openuc2/newswitch` is public: a Pi pulls it without `docker login`
  (whether that may stay so: licence question in OpenPoints_installChain.md #1).
- To try a change before merging, open a pull request: its image is `:pr-<number>`.
