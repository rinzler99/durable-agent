"""Kill the agent at every point where it can be killed, resume, and compare with an
uninterrupted run. The refund must be made exactly once every time."""

import json

from conftest import ROOT, cli, ledger
from conftest import start_args as _start_args

from durable_agent.log import Log, read_events

# The script refunds 25.00 of the 40.00 paid. A full refund would hide a double payment,
# because the second one would be refused for exceeding what was paid.
SCRIPT = ROOT / "scripted" / "partial_refund.json"
EXPECTED_LEDGER = [("A100", 2500)]


def start_args():
    return _start_args(SCRIPT)


def outcome(run_dir):
    events = read_events(run_dir / "log.jsonl")[0]  # also verifies the chain
    return {"ledger": ledger(run_dir),
            "reply": (run_dir / "workspace" / "replies" / "t1.txt").read_text(),
            "answer": events[-1]["data"]["answer"],
            "model_replies": sum(e["type"] == "model_replied" for e in events),
            "tool_results": [e["data"]["result"] for e in events if e["type"] == "tool_finished"]}


def baseline(tmp_path):
    done = cli(tmp_path / "base", *start_args())
    assert done.returncode == 0, done.stderr
    result = outcome(tmp_path / "base")
    assert result["ledger"] == EXPECTED_LEDGER
    return result


def crash_points(tmp_path):
    """Yield (n, run folder) for every crash point, each already crashed once at n."""
    for n in range(1, 200):
        run_dir = tmp_path / f"crash{n}"
        crashed = cli(run_dir, *start_args(), crash_at=n)
        if crashed.returncode == 0:
            return
        assert crashed.returncode == 70, crashed.stderr
        yield n, run_dir
    raise AssertionError("the run never finished")


def test_one_crash_at_every_point(tmp_path):
    want = baseline(tmp_path)
    count = 0
    for n, run_dir in crash_points(tmp_path):
        resumed = cli(run_dir)
        assert resumed.returncode == 0, f"crash point {n}: {resumed.stderr}"
        assert outcome(run_dir) == want, f"crash point {n}"
        count += 1
    assert count == 23  # 5 model replies x 2, 4 tool calls x 3, 1 close


def test_a_second_crash_straight_after_resuming(tmp_path):
    want = baseline(tmp_path)
    for n, run_dir in crash_points(tmp_path):
        again = cli(run_dir, crash_at=1)
        assert again.returncode in (0, 70)
        assert cli(run_dir).returncode == 0
        assert outcome(run_dir) == want, f"crash point {n}"


def test_refund_sent_but_not_recorded_is_not_paid_twice(tmp_path):
    """The worst moment: money has moved and the agent dies before writing that down."""
    for n, run_dir in crash_points(tmp_path):
        events = read_events(run_dir / "log.jsonl")[0]
        last = events[-1]
        if last["type"] == "tool_started" and last["data"]["name"] == "issue_refund" \
                and ledger(run_dir) == EXPECTED_LEDGER:
            break
    else:
        raise AssertionError("no crash point landed between the refund and its log entry")
    assert cli(run_dir).returncode == 0
    assert ledger(run_dir) == EXPECTED_LEDGER
    types = [e["type"] for e in read_events(run_dir / "log.jsonl")[0]]
    assert "tool_retried" in types


def test_resuming_a_finished_run_changes_nothing(tmp_path):
    run_dir = tmp_path / "done"
    assert cli(run_dir, *start_args()).returncode == 0
    before = (run_dir / "log.jsonl").read_bytes()
    again = cli(run_dir)
    assert again.returncode == 0 and (run_dir / "log.jsonl").read_bytes() == before
    assert ledger(run_dir) == EXPECTED_LEDGER


def test_a_second_agent_cannot_join_a_run_in_progress(tmp_path):
    run_dir = tmp_path / "busy"
    assert cli(run_dir, *start_args(), crash_at=5).returncode == 70
    holder = Log(run_dir / "log.jsonl")
    try:
        assert cli(run_dir).returncode == 3
    finally:
        holder.close()
    assert cli(run_dir).returncode == 0 and ledger(run_dir) == EXPECTED_LEDGER


def test_a_relative_run_folder_works(tmp_path, monkeypatch):
    """The tool process starts in the workspace, so paths must not depend on where the agent was started."""
    monkeypatch.chdir(tmp_path)
    assert cli("rel", *start_args(), crash_at=14).returncode == 70
    assert cli("rel").returncode == 0
    assert ledger(tmp_path / "rel") == EXPECTED_LEDGER
    results = [e["data"]["result"]["ok"] for e in read_events(tmp_path / "rel" / "log.jsonl")[0]
               if e["type"] == "tool_finished"]
    assert results == [True, True, True, True]
