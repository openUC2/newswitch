"""newswitch: a microscope, described by its optical elements, served through arkitekt.

Start at ``backend/main.py`` (how it is built and served: ``app.py``, the arkitekt agent, or
``main_fastapi.py``). The code is in two halves: the microscope, and `infra`, which serves it.
`infra` may import the microscope; the microscope never imports `infra` (``tests/test_layering.py``).

The microscope:

- `settings`: how it runs: the microscope ``NEWSWITCH_CONFIG`` names, for the user ``NEWSWITCH_USER``
  names (`user_config`), with what holds for all of them (`general_config`);
- `instrument`: the description (`microscope.yml`), what follows from it, how it reaches hardware;
- `microscope`: the parts it has (`parts`) and the app registry they fill (`registry`);
- `actions`, `routines`: what the app offers, per part;
- `models`, `states`: the values exchanged and the states published;
- `managers`: what runs it: `managers.protocols` (what each part and each service can do, and where
  detectors send frames, `FrameSink`), implemented by `managers.drivers` (the hardware: UC2,
  cameras) and `managers.services` (what every microscope shares: values, optics, space,
  acquisition, hooks, io, cache, metadata, expanse);
- `calibration`: what measures how this copy differs from its design;
- `tools`: compiling an instrument, exporting schemas;
- `reference`: the complete microscope (every part) the tests run on.

What serves it, `infra`:

- `infra.accounts`: users and auth (and their recovery from a shell, `infra.accounts.cli`);
- `infra.http`: what ``main_fastapi.py`` serves beside the agent (live view, files, cache);
- `infra.streaming`: the `FrameSink`s (websocket live view; `lovekit` for the agent);
- `infra.mikro`: where acquisitions are stored (mikro, or nowhere);
- `infra.ui`: the bloks the frontend and Orkestrator show, checked against their catalogs.
"""
