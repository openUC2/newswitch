"""What ``just simulate`` makes a twin of."""

from newswitch.settings import load_settings

from optismall.simulate import described


def test_a_description_is_traced() -> None:
    """Nothing but its optics says what they do."""
    found = described(load_settings("cam-test"))
    assert found.instrument.name == "cam-test" and found.predictions is None


def test_a_setup_from_a_report_says_what_its_optics_do() -> None:
    """There is nothing to trace: optikit has, when it exported it."""
    found = described(load_settings("frame-fluorescence-hik"))
    assert found.instrument.name == "frame-fluorescence-hik" and found.predictions is not None
