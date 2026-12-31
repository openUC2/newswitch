# Handover: newswitch on the FRAME

Written on 2026-12-31 for the next working session. Goal: **the FRAME runs with newswitch, with camera, stage,
objectives and LED, from a configuration in `configs/`.** Branch `feat/protocol-3`, pull request #15 (draft).
The same FRAME also runs with ImSwitch; that work is finished separately (openUC2/ImSwitch#350).

## 1. Decided

On 2026-12-31:

- Work on in pull request #15 until the FRAME is usable with the right configuration
- Pull request #12 (container, uc2_cam_py 4.0.1) is merged, release v2.2.0
- **Yes** to the change and the release of `UC2_cam_py` for color HikRobot cameras (task 2)
- A start file with the configuration written into it, `main2.py`, not tracked by git (task 3)
- Moves with newswitch belong to this session. **Ask before the first one:** the go-ahead of 2026-12-31 was for ImSwitch

## 2. What works

Tried on the FRAME on 2026-12-31, reading only (motion locked, light off):

- newswitch connects to the main board over USB and shows its positions: X 62,919.4, Y 43,624.7, Z 0 µm. That is
  ImSwitch's position plus its stage offset.
- The board says which objective is in the beam (20x), and newswitch shows it.
- One picture, and a live view of 1,288 pictures of 3072 × 2048 in 43 s: 30 per second.

On the simulated twin, in the browser: light on, Z by 1 µm, change to the 4x.

**Not tried on the FRAME: moves, homing, objective change, LED.** Tests: 1324 pass, all checks of #15 were green at
`25fdc68`.

What the branch brings, beside serial protocol 3: positions as the board tells them by itself, `clear_z_um` of
`uc2.turret` (Z goes down before the turret turns, and up again after), the event `ObjectiveInPlace`, `main.py --config`,
`.vscode/launch.json`, and `configs/frame-berry-muscle/`.

## 3. Tasks, in this order

1. **Merge `main` into the branch.** Since #12 only `backend/uv.lock` conflicts. Take `main`'s file, then
   `uv lock --upgrade-package uc2-rest`; `pyproject.toml` asks for `uc2-rest>=0.3.0`. Check that nothing else in the
   lock file changes.
2. **Color for HikRobot cameras in `UC2_cam_py`.** 4.0.1 refuses every option for them
   (`TypeError: unexpected options for HikRobot: pixel_format, white_balance`, `hikrobot.py`, `_create_backend`).
   So `configs/johannes-frame` does not start with it, and the camera of this FRAME (MV-CS060-10UC-PRO) delivers raw
   BayerRG8: a gray picture with the pattern of the color filter.
   - Add `pixel_format` and `white_balance` the way `daheng.py` handles its options (`_OPTION_TYPES`, then through
     the worker process). The camera side is `core/src/HikCamera.cpp`, `CamWorker.cpp` and `bindings/hik_py.cpp`.
   - The camera debayers by itself with `RGB8`. ImSwitch has working code for all of it, white balance included:
     `imswitch/imcontrol/model/interfaces/hikcamera.py`.
   - Set the pixel format before the pictures start. The camera answers `0x80000106` to most settings while it runs.
   - `johannes-frame/microscope.yml` says which values it expects (`pixel_format: RGB8`, fixed white balance).
   - Then a release, and the new version in `backend/pyproject.toml`.
3. **`backend/main2.py`**: the configuration as constants at the top, for a start with one click in the debugger.
   Not tracked: put it into `.gitignore`, and an example into the README. `main.main()` takes the arguments as a list:

   ```python
   """My start file: python main2.py"""
   import main

   CONFIG = "configs/frame-berry-muscle"  # or a path to a microscope.yml
   MODE = "fastapi"                       # or "arkitekt"

   if __name__ == "__main__":
       main.main([MODE, "--config", CONFIG])
   ```

4. **First motion on the FRAME** (ask first, section 4). `allow_motion: true` in `configs/frame-berry-muscle`, then one
   after the other: X and Y by 1 mm and back; home X, Y and Z; 20x to 4x and back with Z at 0; LED on briefly. Compare
   each with what ImSwitch shows for the same place.
5. **Values of the configuration that are guesses:** `max_power` and the steps of the LED. The LED is laser channel 4 of
   the main board, `pwm_max: 1023`.
6. **Not possible yet:** the overview camera (V4L2) and the LED strip (node 31). A description has no way to name them.
7. **Protection of the lenses.** ImSwitch refuses a Z above 10,243 µm, 500 µm beyond the focus of the 20x, and follows the
   tilt of the slide. newswitch only has the fixed end of travel, 10,240 µm.

## 4. Rules on the microscope

- Ask before homing, before Z moves of more than a few µm, before an objective change, before light, and before flashing.
- Look at a picture of the overview camera before every motion: hands, slides. The sample holder is used by others too.
- A refused move is the answer. Never switch a limit off to get past it.
- One program at a time has the serial port and the camera: close ImSwitch first, and the other way round.
- +Z goes towards the sample, homing Z ends at 0. The turret turns only with Z at 0.
- Never set DTR or RTS when opening `/dev/ttyUSB0`: the main board would restart.
- State on 2026-12-31: tissue slides in positions 2 and 3, calibration slides in 1 and 4. In focus on the
  slide in position 3 (ImSwitch's autofocus, nine places): 4x at Z 7,307 to 7,328 µm, 20x at 10,078 to 10,115 µm. The 20x
  has 1 mm of working distance. On the calibration slide in position 1 it is in focus at 9,850 µm and would touch the
  board at about 10,850 µm.

## 5. How to run it on this Pi

```bash
cd /home/pi/newswitch/backend
P=/home/pi/.cache/newswitch-venv/bin/python                    # Python 3.12, without the Rust part
$P main.py fastapi --config configs/frame-berry-muscle         # the real microscope
NEWSWITCH_CONFIG=configs/frame-berry-muscle $P -m uvicorn optismall.simulate:create --factory   # its twin
$P -m pytest -q tests/test_uc2_serial.py                       # tests; the whole suite takes 12 minutes here
$P -m ruff check . && $P -m ruff format --check . && $P -m optismall predict --check
```

The page: `/home/pi/.cache/nsw-ui/frontend` is a copy of `frontend/` with its packages, node 22 is in
`/home/pi/.cache/nsw-ui/node`. The Pi has 8 GB: one heavy job at a time, no parallel builds.

## 6. Things that cost time

- The arguments of a task go under `{"args": {...}}` in the API. A finished task is gone from `/tasks` at once.
- The board tells a position by itself only when something moves. newswitch therefore asks once, before the connection
  counts as made, and listens from before that question on. Otherwise an emergency stop at that moment is lost.
- `tests/test_api.py::test_assign_and_get_result` failed once on Windows (`Transport not connected`) and passed when
  repeated: a race in the test client of arkitekt, not in this branch.
- `optismall/tests/test_simulated_detector.py` has a time limit of 0.5 s that slow macOS machines miss.
- Commits have one author: no co-author lines.
