#!/usr/bin/env python3
"""check_skills.py - validate the frontmatter of every skills/*/SKILL.md the way Claude Code loads skills.

kit.py validate uses its own lenient parser, so it cannot catch broken YAML. A skill with broken
frontmatter is silently skipped by Claude Code ("Failed to parse frontmatter") and is never invoked.

Rules (Agent Skills spec): frontmatter is valid YAML; name equals the folder name, [a-z0-9-], <= 64 chars;
description is non-empty, <= 1024 chars; relative links in SKILL.md and docs/ point to files that exist. Warns when description > 900 chars (close to the limit).

Usage: python3 scripts/check_skills.py [skills_dir]   (default: skills/ next to this repo). Exit 1 on error.
"""
import re
import sys
from pathlib import Path

import yaml

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_NAME, MAX_DESC, WARN_DESC = 64, 1024, 900


def check_file(path):
    """Return (errors, warnings) for one SKILL.md."""
    errs, warns = [], []
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not m:
        return ["missing frontmatter (--- ... --- at the top of the file)"], warns
    try:
        meta = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        first = str(e).strip().splitlines()
        return ["invalid YAML: %s" % " / ".join(x.strip() for x in first[:3])], warns
    if not isinstance(meta, dict):
        return ["frontmatter is not a mapping"], warns
    name, desc = meta.get("name"), meta.get("description")
    if not isinstance(name, str) or not name:
        errs.append("missing name")
    else:
        if name != path.parent.name:
            errs.append("name '%s' differs from folder name '%s'" % (name, path.parent.name))
        if len(name) > MAX_NAME or not NAME_RE.match(name):
            errs.append("name '%s' must be [a-z0-9-], <= %d chars" % (name, MAX_NAME))
    if not isinstance(desc, str) or not desc.strip():
        errs.append("missing description (or not a string: an unquoted ':' is a common cause)")
    elif len(desc) > MAX_DESC:
        errs.append("description is %d chars > %d" % (len(desc), MAX_DESC))
    elif len(desc) > WARN_DESC:
        warns.append("description is %d chars, close to the %d limit" % (len(desc), MAX_DESC))
    for doc in [path] + sorted((path.parent / "docs").glob("*.md")):
        for link in re.findall(r"\]\((?!\w+:|#)([^)#]+)", doc.read_text(encoding="utf-8")):
            if not (doc.parent / link).exists():
                errs.append("%s links to %s, which does not exist" % (doc.name, link))
    return errs, warns


def main(argv):
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "skills"
    files = sorted(root.glob("*/SKILL.md"))
    if not files:
        print("ERROR: no SKILL.md found in %s" % root)
        return 1
    bad = 0
    for f in files:
        errs, warns = check_file(f)
        rel = f.relative_to(root.parent) if root.parent in f.parents else f
        for w in warns:
            print("WARN  %s: %s" % (rel, w))
        for e in errs:
            print("FAIL  %s: %s" % (rel, e))
        if errs:
            bad += 1
        elif not warns:
            print("OK    %s" % rel)
    print("%d skills, %d failed" % (len(files), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
