"""Where newswitch finds its files: ``backend/``, and the configurations beside it.

``configs/`` at the repository's root holds three kinds, a folder each: the microscopes
(``setups/<name>/``), who uses them (``users/<name>.yaml``, `newswitch.user_config`) and what holds
for every one of them (``general/config.yaml``, `newswitch.general_config`).
"""

from __future__ import annotations

from pathlib import Path

#: Where relative paths of the configurations start.
BACKEND_DIR = Path(__file__).parent.parent
#: The configurations, beside ``backend/`` at the repository's root.
CONFIGS_DIR = BACKEND_DIR.parent / "configs"
#: The microscopes, a folder each, and the views they share (``views/``).
SETUPS_DIR = CONFIGS_DIR / "setups"
#: The users, a file each.
USERS_DIR = CONFIGS_DIR / "users"
#: What holds whatever the microscope and whoever the user.
GENERAL_CONFIG_FILE = CONFIGS_DIR / "general" / "config.yaml"
