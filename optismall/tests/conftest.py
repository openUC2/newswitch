"""optismall's tests run beside newswitch's: its fixtures and helpers (``backend/tests/conftest.py``)
apply here too, and its instruments are newswitch's (``configs``).

Run from ``backend/`` (``just test-optismall``), whose virtual environment holds both.
"""

from tests.conftest import (  # noqa: F401 - pytest finds fixtures by their name here
    log_dir,
    microscope,
    settings,
    setup_folder,
    views_beside_copies,
    virtual_microscope_app,
)
