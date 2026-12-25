"""worker_usage.py - which AI did a delegated task, and its tokens, read from the transcripts the CLIs keep on this machine. Used by 'kit.py finish'.

The task text ends with mark(call id), so the transcript whose user message holds that belongs to the worker. The lead's own transcript has it
only in tool calls. The bare id is not enough: EK Code tells the lead, in a user message, that the task with this id has ended. Only the model name and the usage numbers are kept."""
import glob
import json
import os
from pathlib import Path

import session_usage


def mark(call_id):
    return "(call %s)" % call_id


def _lines(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        for text in fh:
            try:
                line = json.loads(text)
            except ValueError:  # half written
                continue
            if isinstance(line, dict):
                yield line


def _texts(content):
    """Text of a message; what a tool returned is not text the user sent."""
    if isinstance(content, str):
        return content
    return "\n".join(str(c.get("text") or "") for c in content or [] if isinstance(c, dict) and c.get("type") in ("text", "input_text"))


def codex(path, text, _prices):
    mine, model, total = False, None, None
    for e in _lines(path):
        p = e.get("payload")
        if not isinstance(p, dict):
            continue
        if e.get("type") == "turn_context":
            model = p.get("model") or model
        elif p.get("type") == "message" and p.get("role") == "user":
            mine = mine or text in _texts(p.get("content"))
        elif p.get("type") == "token_count":
            total = (p.get("info") or {}).get("total_token_usage") or total  # a running total: the last one counts
    if not mine:
        return None
    cached = (total or {}).get("cached_input_tokens") or 0
    tokens = total and {"new": max(0, (total.get("input_tokens") or 0) - cached), "cached": cached, "out": total.get("output_tokens") or 0}
    return {"model": model, "tokens": tokens, "usd": None}


def claude(path, text, prices):
    mine, model = False, None
    for e in _lines(path):
        m = e.get("message")
        if not isinstance(m, dict):
            continue
        if e.get("type") == "user":
            mine = mine or text in _texts(m.get("content"))
        elif e.get("type") == "assistant" and m.get("model") != "<synthetic>":
            model = m.get("model") or model
    if not mine:
        return None
    path = Path(path)
    children = glob.glob(os.path.join(glob.escape(str(path.with_suffix(""))), "subagents", "*.jsonl"))
    tokens, usd = session_usage.add_up(session_usage.read([str(path)] + children, prices))
    return {"model": model, "tokens": tokens, "usd": usd}


def agy(path, text, _prices):
    mine, model, tokens = False, None, None
    for e in _lines(path):
        if e.get("type") == "USER_INPUT":
            mine = mine or text in _texts(e.get("content"))
        elif isinstance(e.get("input_tokens"), int):
            tokens = tokens or {"new": 0, "cached": 0, "out": 0}
            for k, field in (("new", "input_tokens"), ("cached", "cache_read_tokens"), ("out", "output_tokens")):
                tokens[k] += e.get(field) or 0
            model = e.get("model") or model
    return {"model": model, "tokens": tokens, "usd": None} if mine else None


READERS = {"codex": codex, "claude": claude, "agy": agy}


def find(vendors, call_id, since):
    """{"vendor", "model", "tokens", "usd"} of the worker that got this call, or None. since: files not written after it are not opened."""
    seen = set()
    for name, v in vendors.items():
        where = v.get("transcripts") or {}
        for pattern in where.get("paths") or []:
            pattern = os.path.expandvars(os.path.expanduser(pattern))
            for path in glob.glob(pattern, recursive=True) if "$" not in pattern else []:
                real = os.path.realpath(path)
                try:
                    if real in seen or os.path.getmtime(real) < since - 2:
                        continue
                    seen.add(real)
                    found = READERS[where["format"]](real, mark(call_id), v.get("session_prices") or {})
                except OSError:
                    continue
                if found:
                    price, t = v.get("price_per_mtok"), found["tokens"]
                    if found["usd"] is None and price and t:
                        found["usd"] = round(sum(t[k] * price[k] for k in t) / 1e6, 4)
                    return dict(found, vendor=name)
    return None
