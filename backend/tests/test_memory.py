"""What memory is available, and an acquisition that would not fit."""

import sys

import numpy as np
import pytest

from newswitch.memory import available_memory
from newswitch.routines.acquire import _check_memory


def test_linux_says_what_is_available() -> None:
    """Some, in bytes; elsewhere it is not known."""
    available = available_memory()
    if sys.platform == "linux":
        assert available is not None and available > 1024**2
    else:
        assert available is None


def test_what_would_not_fit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Where the memory available is known; where it is not, nothing is refused."""
    images = [np.zeros(1000, dtype=np.uint16)]
    monkeypatch.setitem(_check_memory.__globals__, "available_memory", lambda: 1999)
    with pytest.raises(ValueError, match="are available"):
        _check_memory(images)
    monkeypatch.setitem(_check_memory.__globals__, "available_memory", lambda: 2000)
    _check_memory(images)
    monkeypatch.setitem(_check_memory.__globals__, "available_memory", lambda: None)
    _check_memory(images)
