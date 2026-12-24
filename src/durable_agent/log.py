"""The append-only event log. It is the only record of a run.

Each event is one JSON line that carries the SHA-256 of the line before it, so a
changed or removed line in the middle is detected on the next read. Every append
is flushed to disk before the agent moves on. One process at a time may hold a log.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import time
from pathlib import Path

GENESIS = "0" * 64


class LogError(Exception):
    """The log is locked by another process, or its chain does not verify."""


def _digest(line: bytes) -> str:
    return hashlib.sha256(line).hexdigest()


def read_events(path: Path) -> tuple[list[dict], str, int]:
    """Return (events, hash of the last event line, number of torn lines skipped).

    A torn line is one a crash cut short: it does not parse. It is skipped, and the
    next event must still chain to the last good one. A good line that was edited
    breaks that chain and raises LogError.
    """
    events: list[dict] = []
    head = GENESIS
    torn = 0
    if not path.exists():
        return events, head, torn
    for line in path.read_bytes().split(b"\n"):
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            torn += 1
            continue
        if event.get("seq") != len(events) or event.get("prev") != head:
            raise LogError(f"log chain broken at line with seq {event.get('seq')!r}")
        events.append(event)
        head = _digest(line)
    return events, head, torn


class Log:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_fd = os.open(str(self.path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(self._lock_fd)
            raise LogError("another process is already working on this run") from exc
        self.events, self.head, self.torn = read_events(self.path)
        # A crash can leave a last line with no newline. End it, so the next event
        # starts on a line of its own. Nothing already written is changed.
        if self.path.exists():
            raw = self.path.read_bytes()
            if raw and not raw.endswith(b"\n"):
                self._write(b"\n")

    def _write(self, data: bytes) -> None:
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)

    def append(self, type_: str, data: dict) -> dict:
        event = {"seq": len(self.events), "ts": round(time.time(), 3), "type": type_,
                 "data": data, "prev": self.head}
        line = json.dumps(event, sort_keys=True, separators=(",", ":")).encode()
        self._write(line + b"\n")
        self.events.append(event)
        self.head = _digest(line)
        return event

    def close(self) -> None:
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None
