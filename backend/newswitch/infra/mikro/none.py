"""The store of a server that has none."""

from collections.abc import Mapping
from typing import Any

from newswitch.managers.protocols.dataset_store import AcquiredRecord
from newswitch.models.acquisition import AcquiredDataset


class NoDatasetStore:
    """Refuses an acquisition before it starts, and says what is missing."""

    MESSAGE = (
        "An acquisition is stored in mikro, and this server has none: "
        "set MIKRO_URL, MIKRO_DATALAYER_URL and MIKRO_TOKEN (just dev-mikro)"
    )

    def check(self) -> None:
        """Always refuses."""
        raise RuntimeError(self.MESSAGE)

    def state(self) -> Mapping[str, Any]:
        """Never reached: `check` refuses first."""
        raise RuntimeError(self.MESSAGE)

    def publish(self, acquired: AcquiredRecord) -> AcquiredDataset:
        """Never reached: `check` refuses first."""
        raise RuntimeError(self.MESSAGE)
