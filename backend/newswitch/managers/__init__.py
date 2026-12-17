"""What runs the microscope: what its managers can do, and what does it.

- `protocols`: what each part (and each service) can do, and what `app.register_context` takes;
- `drivers`: what talks to hardware (the UC2 bus, its actuators, cameras);
- `services`: what every microscope has, whatever its hardware (values, optics, space,
  acquisition, files, cache, hooks, metadata, the expanse).

What measures how a microscope differs from its design is apart, in `newswitch.calibration`.
"""
