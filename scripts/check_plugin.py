#!/usr/bin/env python3
"""check_plugin.py - keep .claude-plugin/ in step with skills/.

Checks: plugin.json lists exactly the folders in skills/ that have a SKILL.md; every listed path exists;
plugin.json, marketplace.json and the top entry of CHANGELOG.md carry the same version.
Usage: python3 scripts/check_plugin.py   Exit 1 on error. Standard library only.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    errs = []
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    on_disk = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
    listed = set()
    for s in plugin.get("skills", []):
        p = (ROOT / s).resolve()
        if not (p / "SKILL.md").is_file():
            errs.append("plugin.json lists %s, but it has no SKILL.md" % s)
        listed.add(p.name)
    for name in sorted(on_disk - listed):
        errs.append("skills/%s is not listed in plugin.json" % name)
    entry = next((p for p in market.get("plugins", []) if p.get("name") == plugin.get("name")), None)
    if not entry:
        errs.append("marketplace.json has no plugin named %s" % plugin.get("name"))
    elif entry.get("version") != plugin.get("version"):
        errs.append("version mismatch: plugin.json %s, marketplace.json %s" % (plugin.get("version"), entry.get("version")))
    m = re.search(r"^## \[?v?([0-9][^\]\s]*)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    if not m or m.group(1) != plugin.get("version"):
        errs.append("CHANGELOG.md top entry %s != plugin version %s" % (m.group(1) if m else "missing", plugin.get("version")))
    for e in errs:
        print("FAIL  " + e)
    print("plugin %s %s: %d skills, %s" % (plugin.get("name"), plugin.get("version"), len(listed), "OK" if not errs else "%d errors" % len(errs)))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
