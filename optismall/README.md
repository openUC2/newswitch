# optismall

newswitch's optics and its digital twin, kept out of newswitch.

newswitch runs a microscope from its description (`configs/setups/<name>/microscope.yml`)
and traces nothing. optismall does two things for it:

- **Predicts** what the optics do. It traces every light path to each detector with optiland: one
  per light and combination of swaps, at the wavelength that light arrives at. It finds what each
  variable changes by nudging it, and names each channel. It writes the
  result to `predictions.yml` beside the description, under the description's design hash.
  newswitch refuses to start without a fresh one.
- **Pretends to be the microscope** (the twin). It renders what a detector sees of a simulated
  sample, drives a virtual UC2 board, and moves what nothing wires. It hands these to newswitch's
  composition root as its `Parts`, for development and for the tests.

A setup from an optikit report (`setup.yaml`) is not traced: optikit has done that. Its twin renders
from the report's predictions, and makes up what the report leaves open (`twin/assumed.py`).

optismall imports newswitch: the description format (`newswitch.instrument.spec`), the protocols
it implements and the composition root it hands its parts to. newswitch never imports optismall.

## Commands

Run these at the repository root.

```sh
just predict                       # rewrite every instrument's predictions.yml
just predict johannes-frame        # one instrument's
just predict --check               # fail if any is missing or stale (CI)
just simulate fake-microscope      # newswitch's agent on the twin
just twin johannes-frame           # a rig's twin: its drivers on a virtual board, beside the rig
just debug-stream johannes-frame   # the twin, each camera streaming a test pattern
just check-instrument fake-microscope  # the whole loop: predicted, measured, true
just test-optismall                # optismall's own tests
```

Change a description, then run `just predict` and commit both files.

## How a twin runs

`optismall.twin.parts.twin_parts(instrument, mode, predictions)` gives the parts newswitch is built
with; `predictions` are a report's, and without them the optics are traced:

| mode | variables | UC2 board | detectors |
|---|---|---|---|
| `everything` | moved by the twin, at their speed | bare virtual bus | rendered |
| `virtual` | the wired drivers | virtual bus built like the board | rendered |
| `unwired` | the wired drivers on the real board; the twin moves the rest | real | the cameras, or rendered without any |

A twin's files are its own (`newswitch.settings.apart`): its agent database, images, cache and
calibration are named after its mode.

## Layout

| module | what it does |
|---|---|
| `tracing` | ray tracing (optiland) and spectral transfer: the only module that imports optiland |
| `compiler` | every light path traced into a `Configuration` (`Traced`), plus `influences` and `impacts` |
| `roles` | what each variable does, found by nudging |
| `naming`, `channel_names.yml` | channel names from what a light path does |
| `predictions`, `comments` | writes and checks `predictions.yml`, and what it says in words |
| `twin/` | simulator, simulated detectors, virtual UC2 bus, the twin's drivers, `truth.yml`, `parts`; `assumed`: what a report leaves open |
| `simulate` | newswitch's agent or FastAPI server on a twin |
| `check` | the whole loop on one instrument, with images |
