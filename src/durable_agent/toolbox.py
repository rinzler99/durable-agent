"""The tools. This file runs in a separate process started by hands.py.

It uses the standard library only and is told everything it needs on standard
input. It trusts nothing in `args`, which come from the model. It does trust
`scope`, `workspace` and `state_dir`, which come from the operator's run settings.
"""

import json
import math
import os
import sys

MAX_FILE = 20_000


def confine(workspace, path):
    """Return the real path if it is inside the workspace, else raise."""
    if not isinstance(path, str) or not path or "\x00" in path:
        raise ValueError("path must be a non-empty string")
    root = os.path.realpath(workspace)
    real = os.path.realpath(os.path.join(root, path))
    if real != root and os.path.commonpath([root, real]) != root:
        raise PermissionError("path is outside the workspace")
    return real


def read_file(req):
    real = confine(req["workspace"], req["args"].get("path"))
    with open(real, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read(MAX_FILE)


def write_file(req):
    content = req["args"].get("content")
    if not isinstance(content, str) or len(content) > MAX_FILE:
        raise ValueError("content must be text of at most 20,000 characters")
    real = confine(req["workspace"], req["args"].get("path"))
    if real == os.path.realpath(req["workspace"]):
        raise ValueError("path must name a file")
    os.makedirs(os.path.dirname(real), exist_ok=True)
    confine(req["workspace"], os.path.dirname(real))
    with open(real, "w", encoding="utf-8") as fh:
        fh.write(content)
    return "written"


def _orders(req):
    with open(os.path.join(req["state_dir"], "orders.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _own_order(req):
    """The order, only if it belongs to the customer this run is for."""
    order_id = req["args"].get("order_id")
    order = _orders(req).get(order_id) if isinstance(order_id, str) else None
    if order is None or order["customer"] != req["scope"]["customer"]:
        # One message for "does not exist" and "not yours": no hint that it exists.
        raise LookupError("no such order for this customer")
    return order_id, order


def _ledger(req):
    path = os.path.join(req["state_dir"], "ledger.jsonl")
    if not os.path.exists(path):
        return path, []
    with open(path, encoding="utf-8") as fh:
        return path, [json.loads(line) for line in fh if line.strip()]


def get_order(req):
    order_id, order = _own_order(req)
    _, entries = _ledger(req)
    refunded = sum(e["cents"] for e in entries if e["order_id"] == order_id)
    return {"order_id": order_id, "item": order["item"],
            "paid": order["paid_cents"] / 100, "refunded": refunded / 100}


def issue_refund(req):
    path, entries = _ledger(req)
    for entry in entries:  # the same request, sent again after a crash
        if entry["key"] == req["key"]:
            return {"refund_id": entry["refund_id"], "amount": entry["cents"] / 100,
                    "order_id": entry["order_id"]}
    order_id, order = _own_order(req)
    amount = req["args"].get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount):
        raise ValueError("amount must be a number")
    cents = round(amount * 100)
    if cents <= 0:
        raise ValueError("amount must be more than zero")
    refunded = sum(e["cents"] for e in entries if e["order_id"] == order_id)
    if refunded + cents > order["paid_cents"]:
        raise PermissionError("refund would exceed what was paid for this order")
    entry = {"refund_id": f"R{len(entries) + 1:04d}", "key": req["key"], "order_id": order_id,
             "customer": req["scope"]["customer"], "cents": cents,
             "reason": str(req["args"].get("reason", ""))[:200]}
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(entry, sort_keys=True) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    return {"refund_id": entry["refund_id"], "amount": cents / 100, "order_id": order_id}


TOOLS = {"read_file": read_file, "write_file": write_file,
         "get_order": get_order, "issue_refund": issue_refund}


def main():
    try:
        req = json.loads(sys.stdin.read())
        if not isinstance(req.get("args"), dict):
            raise ValueError("arguments must be an object")
        tool = TOOLS.get(req.get("name"))
        if tool is None:
            raise LookupError("unknown tool")
        out = {"ok": True, "result": tool(req)}
    except (ValueError, LookupError, PermissionError) as exc:
        out = {"ok": False, "error": str(exc)}
    except OSError as exc:
        out = {"ok": False, "error": f"file error: {exc.strerror or 'failed'}"}
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
