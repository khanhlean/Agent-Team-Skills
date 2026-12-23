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
PLACE = re.compile(r"(?=:(\d+)(?::\d+)?:|\((\d+),\d+\):)")  # after the path: ':line:', ':line:col:' or '(line,col):'; (?=...) also finds overlapping ones
UNDER_PATH = re.compile(r"\s+(\d+):\d+\s+(\S.*)")  # ESLint: the path is on a line of its own above
REASON = re.compile(r"\bAC[ -]?\d+\b|\b(?:actor|bug|mutant)s?[ \t]*:[ \t]*\S", re.I)
NO_ANSWER = {"", "-", "?", "tbd", "n/a"}
BLANK = 10 ** 9  # deeper than any test, so blank lines inside one do not end it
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
        hit = next((m for m in PLACE.finditer(ln) if m.start() and resolve(ln[:m.start()])), None)  # a path may hold ':20:' itself
        under = UNDER_PATH.match(ln)
        if hit:
            out.append((resolve(ln[:hit.start()]), int(hit[1] or hit[2]), ln.strip()))
        elif under and above:
            out.append((above, int(under[1]), "%s:%s" % (above, ln.strip())))
        elif ln.strip():
            above = resolve(ln.strip())
    return out


def answered(asked):
    """Number of table rows below a header whose last cell is an answer."""
    count, header = 0, None
    for ln in asked.splitlines():
        if not ln.strip().startswith("|"):
            header = None  # the next table has a header of its own
            continue
        row = re.split(r"(?<!\\)\|", re.sub(r"^\||\|$", "", ln.strip()))
        if header is None:
            header = row
        elif not all(re.fullmatch(r"\s*:?-+:?\s*", c) for c in row):
            count += len(row) >= len(header) and row[-1].strip(" \t*_`").lower() not in NO_ANSWER
    return count


def is_fixture(decorator):
    d = decorator.func if isinstance(decorator, ast.Call) else decorator
    return getattr(d, "attr", getattr(d, "id", None)) == "fixture"


def tests_in(source):
    """[(Class.name, node)] of the tests at module or class level; if/else or match may hold one name twice. SyntaxError or ValueError when it is not Python."""
    out = []

    def walk(body, prefix):
        for n in body:
            if isinstance(n, ast.ClassDef):
                walk(n.body, prefix + n.name + ".")
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if n.name.startswith("test") and not any(map(is_fixture, n.decorator_list)):
                    out.append((prefix + n.name, n))
            else:  # if, try, with, match
                for part in ("body", "orelse", "finalbody"):
                    walk(getattr(n, part, None) or [], prefix)
                for h in getattr(n, "handlers", []) + getattr(n, "cases", []):
                    walk(h.body, prefix)
    walk(ast.parse(source).body, "")
    return out


def body_of(node):
    return "\n".join(ast.dump(n) for n in node.body)


def reason_text(node, comments):
    """Docstring, comments inside the test (its last lines included), and the comment lines directly above it.
    comments: {line: (text, column when the line holds nothing else, else None)}; a blank line has no text and the column BLANK"""
    first = min([node.lineno] + [d.lineno for d in node.decorator_list])
    end = node.end_lineno
    while (comments.get(end + 1, ("", None))[1] or 0) > node.col_offset:
        end += 1
    text = [ast.get_docstring(node) or ""] + [c for n, (c, _) in comments.items() if first <= n <= end]
    while comments.get(first - 1, ("", None))[1] == node.col_offset:  # deeper: it belongs to the test above
        first -= 1
        text.append(comments[first][0])
    return "\n".join(text)


def without_reason(now, before):
    """now, before: {file: source bytes} of the changed test files. -> (['file: test'], [files that are not valid Python])"""
    old, bodies, missing, broken = {}, set(), [], []
    for name, source in before.items():
        try:
            tests = tests_in(source)
        except (SyntaxError, ValueError):
            continue
        old[name] = {test for test, _ in tests}
        bodies |= {body_of(n) for _, n in tests}
    for name, source in sorted(now.items()):
        try:
            tests = tests_in(source)
            comments = {t.start[0]: (t.string, BLANK if t.type == tokenize.NL else None if t.line[:t.start[1]].strip() else t.start[1]) for t in tokenize.tokenize(io.BytesIO(source).readline)
                        if t.type == tokenize.COMMENT or t.type == tokenize.NL and not t.line.strip()}
        except (SyntaxError, ValueError, tokenize.TokenError):
            broken.append(name)
            continue
        missing += ["%s: %s" % (name, test.rpartition(".")[2]) for test, n in tests
                    if test not in old.get(name, ()) and body_of(n) not in bodies and not REASON.search(reason_text(n, comments))]
    return missing, broken
