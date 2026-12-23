"""static_checks.py - checks that only read text: linter output, answered questions, and the reason of each new test. Used by kit.py."""
import ast
import io
import os
import re
import shlex
import shutil
import tokenize
from pathlib import Path

COLOUR = re.compile(r"\x1b\[[0-9;]*m")
PROBLEM = re.compile(r"(\S.*?)(?::(\d+)(?::\d+)?:|\((\d+),\d+\):)\s*(.*)")
UNDER_PATH = re.compile(r"\s+(\d+):\d+\s+(\S.*)")  # ESLint: the path is on a line of its own above
REASON = re.compile(r"\bAC[ -]?\d+\b|\b(?:actor|bug|mutant)s?[ \t]*:[ \t]*\S", re.I)
NO_ANSWER = {"", "-", "?", "tbd", "n/a"}
WEB = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue")
# tool -> (files that configure it: name or glob -> text that must be in it, sources it reads, arguments)
LINTERS = {
    "ruff": ({"ruff.toml": "", ".ruff.toml": "", "pyproject.toml": r"^\[tool\.ruff[.\]]"}, (".py",), ["check", "--force-exclude", "--output-format", "concise"]),
    "flake8": ({".flake8": "", "setup.cfg": r"^\[flake8\]", "tox.ini": r"^\[flake8\]"}, (".py",), []),
    "eslint": ({"eslint.config.*": "", ".eslintrc*": ""}, WEB, ["--quiet"]),
}


def quote(names):
    return " ".join('"%s"' % n for n in names) if os.name == "nt" else shlex.join(names)


def configured_linters(root):
    return [tool for tool, (files, _, _) in LINTERS.items()
            if any(re.search(rx, p.read_text(encoding="utf-8", errors="replace"), re.M) for f, rx in files.items() for p in Path(root).glob(f) if p.is_file())]


def linter_command(tool, root, names):
    """Command line for the names this tool reads, '' when there are none, None when it is not installed."""
    _, exts, args = LINTERS[tool]
    names = [n for n in names if n.lower().endswith(exts)]
    if not names:
        return ""
    path = shutil.which(tool, path=str(Path(root) / "node_modules" / ".bin")) or shutil.which(tool)
    return quote([path] + args + names) if path else None


def problems(text, resolve):
    """[(file, line, text)] in linter output. resolve(name) gives the file's name in the repo, or None when it is no file there."""
    out, above = [], None
    for ln in COLOUR.sub("", text).splitlines():
        hit, under = PROBLEM.match(ln), UNDER_PATH.match(ln)
        if hit and resolve(hit[1]):
            out.append((resolve(hit[1]), int(hit[2] or hit[3]), ln.strip()))
        elif under and above:
            out.append((above, int(under[1]), "%s:%s" % (above, ln.strip())))
        elif ln.strip():
            above = resolve(ln.strip())
    return out


def answered(asked):
    """Number of table rows below the header whose last cell is an answer."""
    rows = [re.split(r"(?<!\\)\|", re.sub(r"^\||\|$", "", ln.strip())) for ln in asked.splitlines() if ln.strip().startswith("|")]
    rows = [r for r in rows if not all(re.fullmatch(r"\s*:?-+:?\s*", c) for c in r)]
    return sum(len(r) >= len(rows[0]) and r[-1].strip(" \t*_`").lower() not in NO_ANSWER for r in rows[1:])


def tests_in(source):
    """{Class.name: node} of the tests at module or class level. SyntaxError or ValueError when it is not Python."""
    out = {}

    def walk(body, prefix):
        for n in body:
            if isinstance(n, ast.ClassDef):
                walk(n.body, prefix + n.name + ".")
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if n.name.startswith("test") and not any("fixture" in ast.dump(d) for d in n.decorator_list):
                    out[prefix + n.name] = n
            else:  # if, try, with
                for part in ("body", "orelse", "finalbody"):
                    walk(getattr(n, part, None) or [], prefix)
                for h in getattr(n, "handlers", []):
                    walk(h.body, prefix)
    walk(ast.parse(source).body, "")
    return out


def body_of(node):
    return "\n".join(ast.dump(n) for n in node.body)


def reason_text(node, comments):
    """Docstring, comments inside the test, and the comment lines directly above it."""
    first = min([node.lineno] + [d.lineno for d in node.decorator_list])
    text = [ast.get_docstring(node) or ""] + [c for n, (c, _) in comments.items() if first <= n <= node.end_lineno]
    while comments.get(first - 1, ("", False))[1]:
        first -= 1
        text.append(comments[first][0])
    return "\n".join(text)


def without_reason(now, before):
    """now, before: {file: source bytes} of the changed test files. -> (['file: test'], [files that are not valid Python])"""
    old, bodies, missing, broken = {}, set(), [], []
    for name, source in before.items():
        try:
            old[name] = tests_in(source)
        except (SyntaxError, ValueError):
            continue
        bodies |= {body_of(n) for n in old[name].values()}
    for name, source in sorted(now.items()):
        try:
            tests = tests_in(source)
            comments = {t.start[0]: (t.string, not t.line[:t.start[1]].strip()) for t in tokenize.tokenize(io.BytesIO(source).readline)
                        if t.type == tokenize.COMMENT}
        except (SyntaxError, ValueError, tokenize.TokenError):
            broken.append(name)
            continue
        missing += ["%s: %s" % (name, test.rpartition(".")[2]) for test, n in tests.items()
                    if test not in old.get(name, {}) and body_of(n) not in bodies and not REASON.search(reason_text(n, comments))]
    return missing, broken
