"""What ``just simulate`` makes a twin of, and what it does not."""

import pytest
from newswitch.instrument.errors import SpecError
from newswitch.settings import load_settings

from optismall.simulate import described


def test_a_description_has_a_twin() -> None:
    """Its optics are traced from it."""
    assert described(load_settings("cam-test")).name == "cam-test"


def test_a_setup_from_a_report_has_none_yet() -> None:
    """It says where a camera looks and not how much light gets there, so no image can be rendered:
    said so, rather than failing while one is."""
    with pytest.raises(SpecError, match="no twin of a setup from an optikit report yet"):
        described(load_settings("frame-fluorescence-hik"))
