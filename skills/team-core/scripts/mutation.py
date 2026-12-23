"""mutation.py - small deliberate faults for 'kit.py mutate'. A test suite that stays green after one of them does not test that spot.

Python goes through the syntax tree, other files through the 'mutations' rules of a stack. Pure functions: nothing here
touches a file, runs a test or calls an AI. Standard library only.
"""
import ast
import fnmatch
import re

# riskiest first: a removed guard matters more than a changed number
ORDER = ("rule", "raise", "call", "not", "compare", "bool", "arithmetic", "constant", "number")
COMPARE = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
           ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
ARITHMETIC = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult, ast.FloorDiv: ast.Mult, ast.Mod: ast.Mult}
LOG_CALLS = {"debug", "info", "warning", "error", "exception", "critical", "log", "print"}  # nobody tests these, and that is fine
SENSITIVE = re.compile(
    r"(?:^|[^a-z])(?:access|permission|permit|rights?(?![a-z])|allow|deny|forbid|group(?!\(\d)|role|sudo|superuser|company|compan|tenant|"
    r"auth(?![a-z])|authori[sz]|authenti|login|token|password|secret|csrf|owner|amount|price|total|tax|discount|currency|qty|"
    r"quantity|credit|debit|invoice|payment|payroll|payslip|balance|cost|salar|refund)", re.I)


def is_sensitive(*texts):
    """Permission or money code, judged by the words on the line, the function name and the path."""
    return any(SENSITIVE.search(re.sub(r"([a-z])([A-Z])", r"\1_\2", t or "")) for t in texts)


def _is_text(node):  # "..." % x is formatting, not arithmetic
    return isinstance(node, ast.JoinedStr) or (isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)))


def _variants(node):
    """(kind, replacement text) for one syntax node."""
    if isinstance(node, ast.Raise):
        yield "raise", "pass"
    elif isinstance(node, ast.Expr):
        call = node.value.value if isinstance(node.value, ast.Await) else node.value
        if isinstance(call, ast.Call):
            name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
            if name not in LOG_CALLS:
                yield "call", "pass"
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield "not", "(%s)" % ast.unparse(node.operand)
    elif isinstance(node, ast.Compare):
        for i, op in enumerate(node.ops):
            ops = list(node.ops)
            ops[i] = COMPARE[type(op)]()
            yield "compare", "(%s)" % ast.unparse(ast.Compare(node.left, ops, node.comparators))
    elif isinstance(node, ast.BoolOp):
        op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        yield "bool", "(%s)" % ast.unparse(ast.BoolOp(op, node.values))
    elif isinstance(node, ast.BinOp) and type(node.op) in ARITHMETIC and not _is_text(node.left):
        yield "arithmetic", "(%s)" % ast.unparse(ast.BinOp(node.left, ARITHMETIC[type(node.op)](), node.right))
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            yield "constant", str(not node.value)
        elif isinstance(node.value, (int, float)):
            yield "number", repr(node.value + 1)


def _walk(node, func=""):
    """(node, name of the enclosing function), without f-strings: their positions are unreliable before Python 3.12."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.JoinedStr):
            continue
        name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else func
        yield child, name
        yield from _walk(child, name)


def parses(source):
    try:
        ast.parse(source)
        return True
    except (SyntaxError, ValueError):
        return False


def python_mutants(source, lines):
    """Every fault that fits on the given 1-based lines -> [{kind, line, func, old, new, source}]. Broken Python gives []."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    raw = source.encode("utf-8")
    starts = [0]
    for ln in raw.split(b"\n"):
        starts.append(starts[-1] + len(ln) + 1)
    out = []
    for node, func in _walk(tree):
        if getattr(node, "lineno", None) not in lines:
            continue
        a, b = starts[node.lineno - 1] + node.col_offset, starts[node.end_lineno - 1] + node.end_col_offset
        for kind, text in _variants(node):
            new = (raw[:a] + text.encode("utf-8") + raw[b:]).decode("utf-8")
            try:
                ast.parse(new)
            except (SyntaxError, ValueError):
                continue
            if new != source:
                out.append({"kind": kind, "line": node.lineno, "func": func, "source": new,
                            "old": source.split("\n")[node.lineno - 1].strip(), "new": new.split("\n")[node.lineno - 1].strip()})
    return out


def rule_mutants(path, source, lines, rules):
    """Faults from stack rules {paths, regex, replace}: one per match that touches a changed line. ^ and $ are line ends."""
    out, rows = [], source.split("\n")
    for rule in rules:
        if not any(fnmatch.fnmatch(path, p) for p in rule["paths"]):
            continue
        for hit in re.finditer(rule["regex"], source, re.M):
            first = source.count("\n", 0, hit.start()) + 1
            text = hit.expand(rule["replace"])
            if text == hit.group(0) or not lines & set(range(first, first + hit.group(0).count("\n") + 1)):
                continue
            new = source[:hit.start()] + text + source[hit.end():]
            out.append({"kind": "rule", "line": first, "func": "", "sensitive": bool(rule.get("sensitive")), "old": rows[first - 1].strip(),
                        "new": new.split("\n")[first - 1].strip(), "source": new})
    return out


def pick(mutants, limit):
    """At most limit mutants: the riskiest kinds first, taking turns between files."""
    turn, ranked = {}, []
    for m in sorted(mutants, key=lambda m: (not m.get("sensitive"), ORDER.index(m["kind"]))):
        slot = (not m.get("sensitive"), ORDER.index(m["kind"]), m["path"])
        turn[slot] = turn.get(slot, 0) + 1
        ranked.append((slot[:2], turn[slot], m["path"], m["line"], len(ranked), m))
    return [r[-1] for r in sorted(ranked, key=lambda r: r[:-1])][:limit]
