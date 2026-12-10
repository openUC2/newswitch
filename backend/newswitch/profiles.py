"""Local microscope profile library and durable startup selection."""

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from typing import Iterator
from uuid import uuid4

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent, ScalarEvent

from newswitch.config_io import ConfigError, parse_tree

DEFAULT = "default"
MAX_BYTES = 1024 * 1024


class ProfileConflict(ValueError):
    """The operation conflicts with the active profile or a switch in progress."""


def _check_yaml_size(text: str) -> None:
    """Bound the expanded size before converting aliases to ordinary Python trees."""
    # A completed anchor costs the size of its subtree each time it is referenced.
    sizes: dict[str, int] = {}
    containers: list[tuple[str | None, int]] = []
    total = 0
    for event in YAML(typ="safe").parse(text):
        if isinstance(event, CollectionStartEvent):
            if len(containers) >= 64:
                raise ConfigError("YAML nesting is too deep")
            containers.append((event.anchor, total))
            total += 1
        elif isinstance(event, CollectionEndEvent):
            anchor, start = containers.pop()
            if anchor:
                sizes[anchor] = total - start
        elif isinstance(event, ScalarEvent):
            if event.anchor:
                sizes[event.anchor] = 1
            total += 1
        elif isinstance(event, AliasEvent):
            if event.anchor not in sizes or any(a == event.anchor for a, _ in containers):
                raise ConfigError("Unknown or recursive YAML alias")
            total += sizes[event.anchor]
        if total > 250_000:
            raise ConfigError("Expanded YAML is too large")


def validate_yaml(raw: bytes) -> None:
    """Check uploaded text with the same device schema and references used at boot."""
    if len(raw) > MAX_BYTES:
        raise ConfigError("Maximum profile size is 1 MiB")
    try:
        text = raw.decode("utf-8-sig")
        _check_yaml_size(text)
        parse_tree(YAML(typ="rt").load(text), "Profile")
    except (UnicodeError, YAMLError) as exc:
        raise ConfigError(f"Invalid YAML: {exc}") from exc


class ProfileStore:
    """Store names and original YAML together. Only the worker materializes boot files."""

    def __init__(self, root: Path) -> None:
        """Open this microscope's durable library."""
        self.root = root
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS profiles "
                "(id TEXT PRIMARY KEY, name TEXT NOT NULL, yaml BLOB NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS selection "
                "(id INTEGER PRIMARY KEY, active TEXT NOT NULL, pending TEXT, failed TEXT)"
            )
            db.execute("""CREATE TABLE IF NOT EXISTS downloads (
                source TEXT NOT NULL, remote_id TEXT NOT NULL, local_id TEXT NOT NULL
                REFERENCES profiles(id) ON DELETE CASCADE, PRIMARY KEY (source, remote_id))""")
            db.execute("INSERT OR IGNORE INTO selection VALUES (1, ?, NULL, NULL)", (DEFAULT,))

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Serialize checks and updates, including concurrent HTTP requests."""
        with closing(sqlite3.connect(self.root / "profiles.db")) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def snapshot(self) -> dict:
        """List profiles and return their selection in the same snapshot."""
        with self.transaction() as db:
            state = dict(db.execute("SELECT active, pending, failed FROM selection").fetchone())
            state["profiles"] = [
                dict(row)
                for row in db.execute(
                    "SELECT id, name FROM profiles ORDER BY name COLLATE NOCASE, id"
                )
            ]
            return state

    def read_yaml(self, profile: str) -> str:
        """Read the original upload without generating runtime files."""
        with self.transaction() as db:
            row = db.execute("SELECT yaml FROM profiles WHERE id=?", (profile,)).fetchone()
        if row is None:
            raise KeyError(profile)
        return row[0].decode("utf-8")

    def add(self, name: str, raw: bytes) -> str:
        """Validate first, then save an immutable original under a server-generated ID."""
        validate_yaml(raw)
        profile = uuid4().hex
        with self.transaction() as db:
            db.execute("INSERT INTO profiles VALUES (?, ?, ?)", (profile, name, raw))
        return profile

    def import_online(self, source: str, remote_id: str, name: str, raw: bytes) -> str:
        """Save an immutable remote original once, retaining later local name changes."""
        validate_yaml(raw)
        with self.transaction() as db:
            existing = db.execute(
                "SELECT local_id FROM downloads WHERE source=? AND remote_id=?", (source, remote_id)
            ).fetchone()
            if existing:
                return existing["local_id"]
            profile = uuid4().hex
            db.execute("INSERT INTO profiles VALUES (?, ?, ?)", (profile, name, raw))
            db.execute("INSERT INTO downloads VALUES (?, ?, ?)", (source, remote_id, profile))
            return profile

    def rename(self, profile: str, name: str) -> None:
        """Change a display name without changing the boot configuration."""
        with self.transaction() as db:
            if not db.execute("UPDATE profiles SET name=? WHERE id=?", (name, profile)).rowcount:
                raise KeyError(profile)

    def remove(self, profile: str) -> None:
        """Remove an inactive profile and its generated runtime files."""
        with self.transaction() as db:
            state = db.execute("SELECT active, pending FROM selection").fetchone()
            if profile == DEFAULT or profile in tuple(state):
                raise ProfileConflict("The default, active and pending profiles are protected")
            if not db.execute("DELETE FROM profiles WHERE id=?", (profile,)).rowcount:
                raise KeyError(profile)
            db.execute("UPDATE selection SET failed=NULL WHERE failed=?", (profile,))
            for suffix in (".yaml", ".persistent.yaml", ".persistent.yaml.bak"):
                (self.root / (profile + suffix)).unlink(missing_ok=True)

    def select(self, profile: str) -> None:
        """Queue one change while retaining the last working selection."""
        with self.transaction() as db:
            active, pending = db.execute("SELECT active, pending FROM selection").fetchone()
            if pending is not None or active == profile:
                raise ProfileConflict("A switch is pending or this profile is already active")
            if (
                profile != DEFAULT
                and not db.execute("SELECT 1 FROM profiles WHERE id=?", (profile,)).fetchone()
            ):
                raise KeyError(profile)
            db.execute("UPDATE selection SET pending=?, failed=NULL", (profile,))

    def validate_active(self) -> bool:
        """Check the selected upload, returning False when the site configuration is selected."""
        with self.transaction() as db:
            row = db.execute(
                "SELECT yaml FROM profiles JOIN selection ON profiles.id=selection.active"
            ).fetchone()
        if row is None:
            return False
        validate_yaml(row["yaml"])
        return True

    def boot(self, mode: str) -> Path | None:
        """Prepare the candidate, or recover the confirmed selection after an interruption."""
        with self.transaction() as db:
            active, pending = db.execute("SELECT active, pending FROM selection").fetchone()
            profile = active
            if pending is not None:
                if mode == "try":
                    profile = pending
                else:
                    db.execute("UPDATE selection SET failed=pending, pending=NULL")
            if profile == DEFAULT:
                return None
            raw = db.execute("SELECT yaml FROM profiles WHERE id=?", (profile,)).fetchone()[0]
            target = self.root / (profile + ".yaml")
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(raw)
            tmp.replace(target)
            return target

    def confirm(self) -> None:
        """Promote a candidate only after its worker and microscope agent are ready."""
        with self.transaction() as db:
            db.execute(
                "UPDATE selection SET active=pending, pending=NULL WHERE pending IS NOT NULL"
            )
