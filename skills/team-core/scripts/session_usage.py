"""session_usage.py - tokens and list price of the lead's own work, read from the transcripts Claude Code keeps on this machine. Used by kit.py.

Only the usage numbers, the model name and the time of each message are read. A lead on another CLI leaves no such numbers: nothing is returned."""
import bisect
import datetime
import glob
import json
import os
from pathlib import Path

ENV = "CLAUDE_CODE_SESSION_ID"


def current():
    return os.environ.get(ENV) or None


def price_of(model, prices):
    """The longest name in the price list that the model's name starts with: dated names count too."""
    return next((prices[k] for k in sorted(prices, key=len, reverse=True) if str(model).startswith(k)), None)


def cost(usage, price):
    """USD at list price. Writing to the cache costs more than plain input, for one hour more than for five minutes."""
    write = usage.get("cache_creation_input_tokens") or 0
    hour = min((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0, write)
    plain, cached, out = (usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "output_tokens"))
    usd = (plain + 1.25 * (write - hour) + 2 * hour) * price["in"] + cached * price["cached"] + out * price["out"]
    if price.get("long_above") and plain + write + cached > price["long_above"]:
        usd *= price["long_factor"]
    return usd * (2 if usage.get("speed") == "fast" else 1) / 1e6


def messages(session, prices):
    """[(time, {"new", "cached", "out"}, usd or None)] of every answer in the session, its subagents included, oldest first."""
    if not session or not session.replace("-", "").isalnum():
        return []
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    base = os.path.join(glob.escape(str(home / "projects")), "*", session)
    return read(glob.glob(base + ".jsonl") + glob.glob(os.path.join(base, "subagents", "*.jsonl")), prices)


def read(names, prices):
    """The same list, from these transcript files."""
    seen = {}
    for name in names:
        with open(name, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    e = json.loads(line)
                    m = e["message"]
                    if e["type"] != "assistant" or not isinstance(m["usage"], dict):
                        continue
                    when = datetime.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp()
                    key, m = m["id"], (m.get("model"), m["usage"])  # the text of the answer is not kept
                except (ValueError, KeyError, TypeError, AttributeError):  # a line half written, or of another kind
                    continue
                seen[key] = (min(when, seen[key][0]) if key in seen else when, m)  # one line per part of an answer: the last has the full numbers
    out = []
    for when, (model, u) in seen.values():
        price = price_of(model, prices)
        tokens = {"new": (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0),
                  "cached": u.get("cache_read_input_tokens") or 0, "out": u.get("output_tokens") or 0}
        if any(tokens.values()):
            out.append((when, tokens, cost(u, price) if price else None))
    return sorted(out, key=lambda x: x[0])


def add_up(found):
    """(tokens, usd) of some messages, (None, None) for none. One answer without a price: no total, a low one would mislead."""
    if not found:
        return None, None
    usd = [x[2] for x in found]
    return {k: sum(x[1][k] for x in found) for k in ("new", "cached", "out")}, None if None in usd else round(sum(usd), 4)


def by_entry(entries, prices):
    """[[messages], ...]: what the lead used between each log entry and the one before it, in the session that wrote the entry.
    Nothing counts before the first entry, between two tasks in one folder, after the last entry, or for an entry without a session.
    The log keeps whole seconds, so an entry reaches to the end of its second."""
    known, out, before = {}, [], None
    for e in entries:
        session = e.get("session")
        if session not in known:
            found = messages(session, prices)
            known[session] = found, [m[0] for m in found]
        found, times = known[session]
        end = datetime.datetime.fromisoformat(e["ts"]).timestamp() + 1
        first = before is None or e.get("step") == "start"
        out.append([] if first else found[bisect.bisect_left(times, before):bisect.bisect_left(times, end)])
        before = end
    return out
