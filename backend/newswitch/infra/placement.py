"""Where the instrument stands in a room, and where its holders are put on it, as arkitekt knows it.

arkitekt (RFC-2) places an agent in a room by the box it takes (`App.footprint`), and a thing (a
holder, a plate) in one of its slots (`App.slot`): a workflow can then require what is in a slot
(``filled("johannes_frame.stage", "plate")``) or bring a thing there. A newswitch microscope's slots
are its samples' (`HolderSlot`): where a holder goes on it, and what seats there.

What a microscope has is its description's, known only when it starts: `declare_placement` is
called on the app's declaration then, before it is snapshotted (``app.py``'s `main`). An app
inspected without an instrument (``arkitekt inspect``) has no slots.
"""

from arkitekt import App, Extent, Pose, Seat

from newswitch.instrument.spec import Box, Instrument


def _extent(box: Box) -> Extent:
    return Extent(f"{box.x!r} mm", f"{box.y!r} mm", f"{box.z!r} mm")


def declare_placement(app: App, instrument: Instrument) -> list[str]:
    """Declare on `app` the box `instrument` takes and a slot for each of its samples' slots. The
    names of the slots declared."""
    if instrument.footprint is not None:
        app.footprint(_extent(instrument.footprint))
    for name, (_, slot) in instrument.slots().items():
        app.slot(
            name,
            pose=Pose(
                f"{slot.at.x!r} mm", f"{slot.at.y!r} mm", f"{slot.at.z!r} mm", turn=slot.turn
            ),
            fit=Seat(_extent(slot.seat), f"{slot.tolerance!r} mm"),
        )
    return list(instrument.slots())
