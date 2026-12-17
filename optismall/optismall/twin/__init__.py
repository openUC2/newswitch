"""What pretends to be the microscope: the digital twin, handed to newswitch as its parts.

The simulator renders what the design says a detector sees (`simulator`), and what the real copy
hides from it (``truth.yml``, read only here: `truth`); the simulated detectors (`detector`), the
virtual UC2 board (`uc2_bus`) and the drivers of what nothing wires (`drivers`) stand in for the
hardware. `parts` hands them to newswitch's composition root (`newswitch.microscope.parts.Parts`).

Nothing here imports `newswitch.calibration`: the twin hides a deviation, the calibration measures
one, and they meet only in a test.
"""
