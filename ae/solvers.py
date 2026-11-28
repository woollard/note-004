"""Independent reference solvers (DESIGN-v2 §4.4).

These read the RENDERED PROMPT TEXT, so they also check that the prompt says what the generator meant.
This module must not import ae.stimuli.

  solve_general: parses every update rule into a restricted AST and simulates all variables at once.
                 Works for all four conditions.
  solve_single:  accepts only a target rule of the exact form x_{n+1} = (x_n^2 + x_n + C) mod P, then
                 iterates that one variable with pow(). It raises NotSingleVariable when the target's rule
                 mentions any other variable, which is how REL is shown to be "live".
"""
import ast
import re

RULE = re.compile(r"^\s*([a-z])_\{n\+1\} = \((.+)\) mod (\d+)\s*$", re.M)
INIT = re.compile(r"\b([a-z])_0 = (\d+)")
TARGET = re.compile(r"Find ([a-z])_(\d+)\.")
SINGLE = re.compile(r"^\s*([a-z])_\{n\+1\} = \(\1_n\^2 \+ \1_n \+ (\d+)\) mod (\d+)\s*$")


class NotSingleVariable(ValueError):
    pass


_ALLOWED = (ast.Expression, ast.BinOp, ast.Add, ast.Mult, ast.Pow, ast.Name, ast.Constant, ast.Load)


def _compile(expr):
    py = re.sub(r"\b([a-z])_n\b", r"\1", expr).replace("^", "**")
    tree = ast.parse(py, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED):
            raise ValueError(f"disallowed syntax in rule: {expr!r}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, int):
            raise ValueError(f"non-integer constant in rule: {expr!r}")
    return tree.body


def _eval(node, env):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env[node.id]
    lhs, rhs = _eval(node.left, env), _eval(node.right, env)
    if isinstance(node.op, ast.Add):
        return lhs + rhs
    if isinstance(node.op, ast.Mult):
        return lhs * rhs
    return lhs ** rhs


def parse(text):
    rules = {v: (_compile(e), int(m)) for v, e, m in RULE.findall(text)}
    inits = {v: int(x) for v, x in INIT.findall(text)}
    t = TARGET.search(text)
    if not rules or not t:
        raise ValueError("could not parse problem")
    if set(rules) != set(inits):
        raise ValueError(f"rules {sorted(rules)} vs initial values {sorted(inits)}")
    return rules, inits, t.group(1), int(t.group(2))


def trajectory(text, steps=None):
    """All variables for n = 0..steps (default: the target index)."""
    rules, env, _, k = parse(text)
    steps = k if steps is None else steps
    out = [dict(env)]
    for _ in range(steps):
        env = {v: _eval(node, env) % m for v, (node, m) in rules.items()}  # simultaneous update
        out.append(dict(env))
    return out


def solve_general(text):
    _, _, var, k = parse(text)
    return trajectory(text)[k][var]


def solve_single(text):
    t = TARGET.search(text)
    if not t:
        raise ValueError("no target")
    var, k = t.group(1), int(t.group(2))
    line = next((l for l in text.splitlines() if re.match(rf"^\s*{var}_\{{n\+1\}}", l)), None)
    m = SINGLE.match(line or "")
    if not m or m.group(1) != var:
        raise NotSingleVariable(line)
    c, p = int(m.group(2)), int(m.group(3))
    x = int(re.search(rf"\b{var}_0 = (\d+)", text).group(1))
    for _ in range(k):
        x = (pow(x, 2, p) + x + c) % p
    return x
