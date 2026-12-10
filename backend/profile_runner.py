"""Supervise the single microscope process through a local profile change."""

import fcntl
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
from types import FrameType

SWITCH_PROFILE = 75
START_TIMEOUT = 90
MAIN = Path(__file__).with_name("main.py")


def run(argv: list[str]) -> int:
    """Let one worker release the devices before launching its replacement."""
    root = Path(os.environ.get("NEWSWITCH_PROFILES_DIR", "data/profiles")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "instance.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(f"Another microscope backend already uses {root}")
        return supervise(argv, root, lock.fileno())


def supervise(argv: list[str], root: Path, lock_fd: int) -> int:
    """Retry the last confirmed profile once if a candidate fails to initialize."""
    mode = "resume"
    stopping = False
    child: subprocess.Popen | None = None

    def stop(signum: int, frame: FrameType | None) -> None:
        nonlocal stopping
        previous_stop = stopping
        stopping = True
        if child and child.poll() is None:
            child.send_signal(signal.SIGINT if previous_stop else signum)

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, stop)

    while not stopping:
        read_fd, write_fd = os.pipe()
        try:
            child = subprocess.Popen(
                [sys.executable, str(MAIN), *argv],
                env={
                    **os.environ,
                    "NEWSWITCH_PROFILES_DIR": str(root),
                    "_NEWSWITCH_PROFILE_BOOT": mode,
                    "_NEWSWITCH_READY_FD": str(write_fd),
                    "_NEWSWITCH_SUPERVISOR_PID": str(os.getpid()),
                },
                pass_fds=(write_fd, lock_fd),
                start_new_session=True,
            )
        finally:
            os.close(write_fd)
        ready = False
        with os.fdopen(read_fd, "rb") as pipe:
            if stopping:
                child.terminate()
            if mode == "try":
                deadline = time.monotonic() + START_TIMEOUT
                while not stopping and time.monotonic() < deadline:
                    if select.select([pipe], [], [], 0.5)[0]:
                        ready = pipe.read(1) == b"1"
                        break
                if not ready and child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        child.kill()
            # Keep the read end open until exit, including on the initial boot.
            result = child.wait()
        if stopping:
            return 0
        if result == SWITCH_PROFILE:
            mode = "try"
        elif mode == "try" and not ready:
            mode = "recover"
        else:
            return result if result >= 0 else 128 - result
    return 0
