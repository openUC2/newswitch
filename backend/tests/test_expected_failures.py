"""Every description in ``configs/expected-failures/refused`` stops a server, for its reason.

Each file is a working microscope but for one mistake, and says what must be said about it in its
``# expected:`` lines. A new way of being refused is one more file. Each is started on its twin,
with what it wires real (run ``unwired``); one that says ``# run: real`` is started as a real run.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from optismall.twin.parts import twin_parts

from newswitch.instrument import spec
from newswitch.instrument.predictions import Predictions
from newswitch.microscope.parts import Parts, build_microscope
from tests.conftest import run_settings

#: What the optics do, for a real run of none of them: each is refused before it is asked.
NO_PREDICTIONS = Predictions(design="", generator="", configurations=())

REFUSED = sorted((Path(__file__).parents[2] / "configs/expected-failures/refused").glob("*.yml"))


def expected_of(path: Path) -> list[str]:
    """What a file says must be said about it."""
    return re.findall(r"^# expected: (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)


def test_there_are_some() -> None:
    """Or the test below would pass by having nothing to do."""
    assert REFUSED


@pytest.mark.parametrize("path", REFUSED, ids=lambda path: path.stem)
def test_it_is_refused(path: Path, tmp_path: Path) -> None:
    """Whether by parsing it or by starting what it describes."""
    expected = expected_of(path)
    assert expected, f"{path.name} says nothing about why it is refused"
    with pytest.raises(spec.SpecError) as info:
        instrument = spec.load(path)
        real = "# run: real" in path.read_text(encoding="utf-8")
        parts = Parts(predictions=NO_PREDICTIONS) if real else twin_parts(instrument, "unwired")
        build_microscope(run_settings(tmp_path), instrument, parts)
    for finding in expected:
        assert finding in str(info.value)
