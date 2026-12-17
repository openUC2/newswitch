"""The newswitch blok catalog: what the frontend draws beyond the base catalog.

A blok is drawn with one catalog: the base catalog, which every renderer draws whole, or an
app catalog that extends it. ``newswitch-catalog.json`` is newswitch's app catalog: the
components the newswitch frontend draws that the base does not hold (the microscope's, the
stage's), written by the frontend (``cd frontend && yarn catalog:export``; its tests fail when
the file is stale). The backend adds nothing to it. A ``ui`` blok names it in its root,
``<Blok kind="agent" context="panel" catalog="newswitch">``.

The catalog is versioned (``NEWSWITCH_CATALOG_VERSION`` in the frontend, bumped on every
change): a UI names the one its bloks were written against as ``newswitch@<version>``
(`PublishedCatalog.id`).
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from arkitekt import App
from arkitekt_spec.declare.catalogs import Catalog, parse_ui_catalog
from pydantic import BaseModel, Field, StrictInt, ValidationError

#: Written by the frontend: ``cd frontend && yarn catalog:export``.
CATALOG_FILE = Path(__file__).parent / "newswitch-catalog.json"
CATALOG_NAME = "newswitch"


@dataclass(frozen=True)
class PublishedCatalog:
    """The catalog the frontend publishes, and its version."""

    catalog: Catalog
    version: int

    @property
    def id(self) -> str:
        """The catalog a UI names: ``newswitch@<version>``."""
        return f"{CATALOG_NAME}@{self.version}"


class _Versioned(BaseModel):
    """The version a published catalog states."""

    version: Annotated[StrictInt, Field(ge=1)]


def load_catalog(path: Path = CATALOG_FILE) -> PublishedCatalog:
    """Read the catalog the frontend published.

    Raises:
        ValueError: It is not the newswitch catalog, or has no version.
    """
    raw = json.loads(path.read_text(encoding="utf-8"))
    catalog = parse_ui_catalog(raw)  # validates it, but for the version, which is newswitch's
    if catalog.name != CATALOG_NAME:
        raise ValueError(f"{path.name} is the catalog {catalog.name!r}, not {CATALOG_NAME!r}")
    try:
        version = _Versioned.model_validate(raw).version
    except ValidationError as error:
        raise ValueError(
            f"{path.name} has no version: re-export it (yarn catalog:export)"
        ) from error
    return PublishedCatalog(catalog=catalog, version=version)


def declare_catalog(app: App, published: PublishedCatalog) -> None:
    """Declare the catalog the frontend publishes on `app`, as it is."""
    app.ui_catalog(
        CATALOG_NAME,
        components=list(published.catalog.components),
        operations=list(published.catalog.operations),
        description=published.catalog.description,
    )
