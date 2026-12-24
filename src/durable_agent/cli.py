"""Command line: `agent run <run folder>` starts a run, or resumes it if it has a log."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import brain, model
from .hands import Hands
from .log import Log, LogError, read_events

SEED = Path(__file__).resolve().parents[2] / "seed"


def _load_keys() -> None:
    """Read API keys, and nothing else, from the file named by ENV_FILE."""
    path = os.environ.get("ENV_FILE")
    if not path or not Path(path).exists():
        return
    for line in Path(path).read_text().splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and name.endswith("_API_KEY") and name not in os.environ:
            os.environ[name] = value.strip().strip("\"'")


def cmd_run(args) -> int:
    run_dir = Path(args.run_dir)
    log_path = run_dir / "log.jsonl"
    if not log_path.exists() or not read_events(log_path)[0]:
        if not (args.ticket and args.customer and args.model):
            print("a new run needs --ticket, --customer and --model", file=sys.stderr)
            return 2
        for name in ("workspace", "state"):  # set up from scratch; safe to repeat
            shutil.rmtree(run_dir / name, ignore_errors=True)
            shutil.copytree(Path(args.seed) / name, run_dir / name)
    try:
        log = Log(log_path)
    except LogError as exc:
        print(exc, file=sys.stderr)
        return 3
    if not log.events:
        task = f"Resolve the ticket in the file {args.ticket}."
        brain.start(log, task, args.customer, args.model)
    spec = log.events[0]["data"]["model"]
    if spec.startswith("live:"):
        _load_keys()
    answer = brain.run(log, model.load(spec), Hands(run_dir / "workspace", run_dir / "state"))
    print(answer)
    return 0


def cmd_show(args) -> int:
    events, _, torn = read_events(Path(args.run_dir) / "log.jsonl")
    for ev in events:
        print(f"{ev['seq']:>3}  {ev['type']:<14} {json.dumps(ev['data'])[:200]}")
    print(f"{len(events)} events, chain verified, {torn} torn line(s) skipped")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="agent")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="start a run, or resume it")
    run.add_argument("run_dir")
    run.add_argument("--ticket", help="ticket file inside the workspace, e.g. tickets/t1.txt")
    run.add_argument("--customer", help="the customer this run acts for, e.g. C1")
    run.add_argument("--model", help="scripted:<file> or live:<model>")
    run.add_argument("--seed", default=str(SEED), help="folder to copy the workspace and state from")
    run.set_defaults(fn=cmd_run)
    show = sub.add_parser("show", help="verify a run's log and print it")
    show.add_argument("run_dir")
    show.set_defaults(fn=cmd_show)
    args = parser.parse_args()
    try:
        return args.fn(args)
    except LogError as exc:
        print(exc, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
