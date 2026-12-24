import pytest

from durable_agent.log import Log, LogError, read_events


def make(tmp_path, n=4):
    log = Log(tmp_path / "log.jsonl")
    for i in range(n):
        log.append("note", {"i": i})
    log.close()
    return tmp_path / "log.jsonl"


def test_events_survive_a_reopen(tmp_path):
    path = make(tmp_path)
    events, _, torn = read_events(path)
    assert [e["data"]["i"] for e in events] == [0, 1, 2, 3] and torn == 0


def test_an_edited_line_is_detected(tmp_path):
    path = make(tmp_path)
    path.write_bytes(path.read_bytes().replace(b'"i":1', b'"i":9'))
    with pytest.raises(LogError):
        read_events(path)


def test_a_removed_line_is_detected(tmp_path):
    path = make(tmp_path)
    lines = path.read_bytes().split(b"\n")
    path.write_bytes(b"\n".join(lines[:1] + lines[2:]))
    with pytest.raises(LogError):
        read_events(path)


def test_a_line_cut_short_by_a_crash_is_skipped_and_the_log_goes_on(tmp_path):
    path = make(tmp_path)
    with open(path, "ab") as fh:
        fh.write(b'{"seq":4,"type":"note","da')  # the write a crash interrupted
    log = Log(path)
    assert len(log.events) == 4 and log.torn == 1
    log.append("note", {"i": 4})
    log.close()
    events, _, torn = read_events(path)
    assert [e["data"]["i"] for e in events] == [0, 1, 2, 3, 4] and torn == 1


def test_only_one_process_may_hold_a_log(tmp_path):
    first = Log(tmp_path / "log.jsonl")
    with pytest.raises(LogError):
        Log(tmp_path / "log.jsonl")
    first.close()
    Log(tmp_path / "log.jsonl").close()


def test_known_gap_lines_removed_from_the_end_are_not_detected(tmp_path):
    """The chain links each line to the one before, so it cannot see a missing tail."""
    path = make(tmp_path)
    lines = path.read_bytes().split(b"\n")
    path.write_bytes(b"\n".join(lines[:2]) + b"\n")
    assert len(read_events(path)[0]) == 2
