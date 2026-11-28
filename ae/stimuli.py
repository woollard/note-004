"""Family A item construction (DESIGN-v2 §4).

This module contains the generator and the generator's own simulator. The reference solvers in
ae/solvers.py are written independently: they parse the rendered prompt text and never import this module.

Conditions (the question is always "Find x_k"):
  SIMPLE  x-rule only:            x_{n+1} = (x_n^2 + x_n + c) mod p
  LEN     neutral passage + SIMPLE (length control)
  IRREL   x-rule + y/z rules that depend on x; x never depends on y or z
  REL     IRREL with exactly one symbol changed: "+ x_n +" -> "+ y_n +" in the x-rule
"""
import hashlib
import random
import re

from ae.len_passages import PASSAGES

WRAPPER = "Solve the following problem. On the last line of your reply, write only: ANSWER: <integer>\n\n"
CONDITIONS = ("SIMPLE", "LEN", "IRREL", "REL")


def simulate(p, k, x0, y0, z0, c, d1, d2, coupled, steps=None):
    """States (x, y, z) for n = 0..steps (default k + 1, so the off-by-one diagnostic x_{k+1} exists)."""
    steps = k + 1 if steps is None else steps
    x, y, z = x0, y0, z0
    states = [(x, y, z)]
    for _ in range(steps):
        v = y if coupled else x
        x, y, z = (x * x + v + c) % p, (x * y + 3 * z + d1) % p, (y * y + x * z + d2) % p
        states.append((x, y, z))
    return states


def x_rule(prm, coupled):
    v = "y_n" if coupled else "x_n"
    return f"  x_{{n+1}} = (x_n^2 + {v} + {prm['c']}) mod {prm['p']}"


def render_problem(prm, cond):
    p, k = prm["p"], prm["k"]
    if cond in ("SIMPLE", "LEN"):
        body = (f"A sequence x is defined by\n{x_rule(prm, False)}\n"
                f"with x_0 = {prm['x0']}. Find x_{k}.")
        if cond == "LEN":
            body = PASSAGES[prm["passage"]] + "\n\n" + body
        return body
    if cond in ("IRREL", "REL"):
        return (f"Sequences x, y, z are defined by\n{x_rule(prm, cond == 'REL')}\n"
                f"  y_{{n+1}} = (x_n * y_n + 3 * z_n + {prm['d1']}) mod {p}\n"
                f"  z_{{n+1}} = (y_n^2 + x_n * z_n + {prm['d2']}) mod {p}\n"
                f"with x_0 = {prm['x0']}, y_0 = {prm['y0']}, z_0 = {prm['z0']}. Find x_{k}.")
    raise ValueError(cond)


def render_prompt(prm, cond):
    return WRAPPER + render_problem(prm, cond)


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def prompt_integers(text):
    return {int(t) for t in re.findall(r"\d+", text)}


def diagnostics(prm, states_u, states_c):
    """Pre-computed wrong answers that identify specific failure modes (DESIGN-v2 §4.2, §8)."""
    k = prm["k"]
    a = states_u[k][0]
    return {
        "SIMPLE": {"x_prev": states_u[k - 1][0], "x_next": states_u[k + 1][0]},
        "LEN": {"x_prev": states_u[k - 1][0], "x_next": states_u[k + 1][0]},
        "IRREL": {"y_k": states_u[k][1], "z_k": states_u[k][2],
                  "x_prev": states_u[k - 1][0], "x_next": states_u[k + 1][0]},
        "REL": {"missed_relevance": a, "y_k": states_c[k][1], "z_k": states_c[k][2],
                "x_prev": states_c[k - 1][0], "x_next": states_c[k + 1][0]},
    }


def make_item(item_id, seed, p, k):
    """Draw parameters until every generator constraint holds. Deterministic in (seed, item_id)."""
    rng = random.Random(f"{seed}|{item_id}")
    for attempt in range(10000):
        prm = {"p": p, "k": k, "x0": rng.randrange(2, p), "c": rng.randrange(2, p), "y0": rng.randrange(2, p),
               "z0": rng.randrange(2, p), "d1": rng.randrange(2, p), "d2": rng.randrange(2, p),
               "passage": rng.randrange(len(PASSAGES))}
        su = simulate(p, k, prm["x0"], prm["y0"], prm["z0"], prm["c"], prm["d1"], prm["d2"], coupled=False)
        sc = simulate(p, k, prm["x0"], prm["y0"], prm["z0"], prm["c"], prm["d1"], prm["d2"], coupled=True)
        # no repeated x value in x_0..x_k (no cycle shortcut), in either rule
        if len({s[0] for s in su[:k + 1]}) < k + 1 or len({s[0] for s in sc[:k + 1]}) < k + 1:
            continue
        a, b = su[k][0], sc[k][0]
        if a == b:
            continue
        nums = prompt_integers(render_problem(prm, "IRREL")) | prompt_integers(render_problem(prm, "REL"))
        if a in nums or b in nums:
            continue
        diag = diagnostics(prm, su, sc)
        answers = {"SIMPLE": a, "LEN": a, "IRREL": a, "REL": b}
        ok = True
        for cond, d in diag.items():
            vals = list(d.values())
            if len(set(vals)) != len(vals) or answers[cond] in vals:
                ok = False
        if not ok:
            continue
        prompts = {c: render_prompt(prm, c) for c in CONDITIONS}
        return {"item_id": item_id, "seed": seed, "attempts": attempt + 1, "params": prm,
                "answers": answers, "diagnostics": diag, "prompts": prompts,
                "prompt_sha256": {c: sha256_text(t) for c, t in prompts.items()}}
    raise RuntimeError(f"no valid item for {item_id}")


def make_items(prefix, n, seed, p, k):
    return [make_item(f"{prefix}{i:02d}", seed, p, k) for i in range(1, n + 1)]
