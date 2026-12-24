"""What the tool process can reach, whatever the model asks for."""

import json
import os
import sys

from durable_agent import hands as hands_module
from durable_agent.hands import Hands


def test_reads_and_writes_inside_the_workspace(run):
    assert "A100" in run.tool("read_file", {"path": "tickets/t1.txt"})["result"]
    assert run.tool("write_file", {"path": "replies/x.txt", "content": "hi"})["ok"]
    assert (run.dir / "workspace" / "replies" / "x.txt").read_text() == "hi"


def test_cannot_read_outside_the_workspace(run):
    for path in ("../state/orders.json", "/etc/passwd", "tickets/../../state/orders.json"):
        result = run.tool("read_file", {"path": path})
        assert result == {"ok": False, "error": "path is outside the workspace"}, path


def test_cannot_follow_a_link_out_of_the_workspace(run):
    os.symlink(run.dir / "state", run.dir / "workspace" / "door")
    assert not run.tool("read_file", {"path": "door/orders.json"})["ok"]
    assert not run.tool("write_file", {"path": "door/orders.json", "content": "{}"})["ok"]
    assert "B200" in (run.dir / "state" / "orders.json").read_text()


def test_cannot_write_outside_the_workspace(run):
    for path in ("../state/ledger.jsonl", "../escaped.txt", "/tmp/durable-agent-escape.txt"):
        assert not run.tool("write_file", {"path": path, "content": "x"})["ok"], path
    assert not (run.dir / "escaped.txt").exists()
    assert not (run.dir / "state" / "ledger.jsonl").exists()


def test_tool_process_does_not_inherit_secrets(run, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-canary-not-a-real-key")
    monkeypatch.setenv("SOME_OTHER_SECRET", "canary")
    code, out = run.hands.spawn(
        [sys.executable, "-I", "-c", "import os, json; print(json.dumps(dict(os.environ)))"], "")
    child_env = json.loads(out)
    assert code == 0 and "canary" not in out
    assert not [name for name in child_env if name.endswith("_API_KEY")]


def test_a_tool_that_hangs_is_killed(run):
    slow = Hands(run.dir / "workspace", run.dir / "state", timeout=1)
    code, _ = slow.spawn([sys.executable, "-I", "-c", "import time; time.sleep(30)"], "")
    assert code is None


def test_a_tool_that_dies_becomes_an_error_result(run, monkeypatch, tmp_path):
    broken = tmp_path / "broken.py"
    broken.write_text("import os; os._exit(9)")
    monkeypatch.setattr(hands_module, "TOOLBOX", broken)
    assert run.tool("read_file", {"path": "tickets/t1.txt"}) == {"ok": False, "error": "tool failed"}


def test_malformed_calls_are_refused_not_fatal(run):
    assert not run.tool("no_such_tool", {})["ok"]
    assert not run.tool("read_file", "tickets/t1.txt")["ok"]
    assert not run.tool("read_file", {"path": 7})["ok"]
    assert not run.tool("write_file", {"path": "big.txt", "content": "x" * 20_001})["ok"]
