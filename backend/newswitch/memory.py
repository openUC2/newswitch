"""How much memory is available, for what keeps images there until they are stored."""

from __future__ import annotations


def available_memory() -> int | None:
    """The bytes of memory available now without swapping (Linux's ``MemAvailable``: free, and
    what the page cache would give back); None where the system does not say (macOS, Windows)."""
    try:
        with open("/proc/meminfo", encoding="utf-8") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None
