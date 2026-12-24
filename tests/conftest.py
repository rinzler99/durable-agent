import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from durable_agent import brain
from durable_agent.hands import Hands
from durable_agent.log import Log
from durable_agent.model import Scripted

ROOT = Path(__file__).resolve().parents[1]
HAPPY = ROOT / "scripted" / "happy_path.json"


def cli(run_dir, *args, crash_at=None):
    """Run the agent as a separate process, optionally told to die at a crash point."""
    env = {k: v for k, v in os.environ.items() if k != "CRASH_AT"}
    if crash_at is not None:
        env["CRASH_AT"] = str(crash_at)
    return subprocess.run([sys.executable, "-m", "durable_agent.cli", "run", str(run_dir), *args],
                          env=env, capture_output=True, text=True, timeout=60)


def start_args(script=HAPPY, ticket="tickets/t1.txt"):
    return ["--ticket", ticket, "--customer", "C1", "--model", f"scripted:{script}"]


def ledger(run_dir):
    path = Path(run_dir) / "state" / "ledger.jsonl"
    if not path.exists():
        return []
    return [(e["order_id"], e["cents"]) for e in map(json.loads, path.read_text().splitlines())]


class Run:
    """A run driven inside the test process by a list of scripted model replies."""

    def __init__(self, tmp_path):
        self.dir = tmp_path
        for name in ("workspace", "state"):
            shutil.copytree(ROOT / "seed" / name, tmp_path / name)
        self.hands = Hands(tmp_path / "workspace", tmp_path / "state")

    def play(self, replies, customer="C1"):
        script = self.dir / "script.json"
        script.write_text(json.dumps(replies))
        log = Log(self.dir / "log.jsonl")
        brain.start(log, "Resolve the ticket.", customer, f"scripted:{script}")
        answer = brain.run(log, Scripted(str(script)), self.hands)
        results = [e["data"]["result"] for e in log.events if e["type"] == "tool_finished"]
        log.close()
        return answer, results

    def tool(self, name, args, key="k1", customer="C1"):
        return self.hands.run(name, args, key, {"customer": customer})

    @property
    def ledger(self):
        return ledger(self.dir)


def call(name, **args):
    return {"tool_calls": [{"name": name, "args": args}]}


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path)
