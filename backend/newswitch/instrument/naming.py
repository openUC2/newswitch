"""What a channel is called: what optismall named it from its light path, apart from the others.

Each channel's name and description come with the predictions (`newswitch.instrument.predictions`:
optismall names what a light path does by ``channel_names.yml``). Two channels named alike are set
apart here, by what the predictions say sets them apart, in its order: the swaps that make each (as
a run reads them), its detector, its source.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from newswitch.instrument.predict import Channel


def apart(
    named: Sequence[tuple[str, str]],
    channels: Sequence[Channel],
    apart_by: Sequence[str],
    swap_label: Callable[[str, Any], str],
) -> list[tuple[str, str]]:
    """`named` (each of `channels`' name and description), names that would be alike made apart by
    what `apart_by` says, in its order, until they differ."""
    names = [name for name, _ in named]
    for part in apart_by:
        alike = {name for name in names if names.count(name) > 1}
        if not alike:
            break
        for index, channel in enumerate(channels):
            if names[index] not in alike:
                continue
            extra = (
                " · ".join(swap_label(name, slot) for name, slot in channel.swaps.items())
                if part == "swaps"
                else getattr(channel, part)
            )
            if extra:
                names[index] = f"{names[index]} · {extra}"
    return [(name, description) for name, (_, description) in zip(names, named)]
