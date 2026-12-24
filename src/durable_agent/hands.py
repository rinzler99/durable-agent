"""Runs each tool call in a separate, stripped-down process.

The model's loop (brain.py) holds the API key and the log. The tools get neither:
the child process starts with an empty environment, the workspace as its working
folder, a time limit and resource limits. A tool that hangs or dies becomes an
error result, not a dead agent.
"""

from __future__ import annotations

import json
import os
import resource
import signal
import subprocess
import sys
from pathlib import Path

TOOLBOX = Path(__file__).with_name("toolbox.py")
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
MAX_OUTPUT = 64_000


def _limits() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))              # seconds of CPU
    resource.setrlimit(resource.RLIMIT_FSIZE, (1_000_000,) * 2)  # bytes per file written
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


class Hands:
    def __init__(self, workspace: Path, state_dir: Path, timeout: float = 10.0):
        # Absolute, because the tool process starts in a different folder.
        self.workspace = Path(workspace).resolve()
        self.state_dir = Path(state_dir).resolve()
        self.timeout = timeout

    def spawn(self, argv: list[str], payload: str) -> tuple[int | None, str]:
        """Run argv in the sandboxed process. Returns (exit code or None on timeout, stdout)."""
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, cwd=self.workspace, env=CLEAN_ENV,
                                start_new_session=True, preexec_fn=_limits, text=True)
        try:
            out, _ = proc.communicate(payload, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            return None, ""
        return proc.returncode, out[:MAX_OUTPUT]

    def run(self, name: str, args: object, key: str, scope: dict) -> dict:
        payload = json.dumps({"name": name, "args": args, "key": key, "scope": scope,
                              "workspace": str(self.workspace), "state_dir": str(self.state_dir)})
        code, out = self.spawn([sys.executable, "-I", str(TOOLBOX)], payload)
        if code is None:
            return {"ok": False, "error": "tool timed out"}
        try:
            result = json.loads(out)
            if code == 0 and isinstance(result, dict) and "ok" in result:
                return result
        except ValueError:
            pass
        return {"ok": False, "error": "tool failed"}
