"""Two models behind one method: reply(system, messages, tools) -> {"text", "tool_calls"}.

Scripted plays back a fixed list of replies. The tests use it, so they need no API
key and give the same result every time. It also stands in for a model that an
attacker fully controls. Live calls a real model through LiteLLM.
"""

from __future__ import annotations

import json
from pathlib import Path


class Scripted:
    def __init__(self, path: str):
        self.replies = json.loads(Path(path).read_text())

    def reply(self, system: str, messages: list, tools: list) -> dict:
        turn = sum(1 for m in messages if m["role"] == "assistant")
        if turn >= len(self.replies):
            return {"text": "(script ended)", "tool_calls": []}
        r = self.replies[turn]
        return {"text": r.get("text", ""),
                "tool_calls": [{"id": f"call_{turn}_{i}", "name": c["name"], "args": c["args"]}
                               for i, c in enumerate(r.get("tool_calls", []))]}


class Live:
    def __init__(self, model: str):
        self.model = model

    def reply(self, system: str, messages: list, tools: list) -> dict:
        import litellm  # optional dependency: uv sync --extra live

        wire = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "user":
                wire.append({"role": "user", "content": m["text"]})
            elif m["role"] == "assistant":
                msg = {"role": "assistant", "content": m["text"] or None}
                if m["tool_calls"]:
                    msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                          "function": {"name": c["name"], "arguments": json.dumps(c["args"])}}
                                         for c in m["tool_calls"]]
                wire.append(msg)
            else:
                wire.append({"role": "tool", "tool_call_id": m["call_id"], "content": json.dumps(m["result"])})
        out = litellm.completion(model=self.model, messages=wire, max_tokens=1024,
                                 tools=[{"type": "function", "function": t} for t in tools])
        msg = out.choices[0].message
        calls = []
        for c in msg.tool_calls or []:
            try:
                args = json.loads(c.function.arguments or "{}")
            except ValueError:
                args = c.function.arguments  # not an object: the tool side will refuse it
            calls.append({"id": c.id, "name": c.function.name, "args": args})
        return {"text": msg.content or "", "tool_calls": calls}


def load(spec: str):
    kind, _, rest = spec.partition(":")
    if kind == "scripted":
        return Scripted(rest)
    if kind == "live":
        return Live(rest)
    raise ValueError(f"unknown model setting {spec!r}; use scripted:<file> or live:<model>")
