"""Offline stimulus assertions (DESIGN-v2 §4.4, pilot criterion (c), offline part). No network calls.

python -m ae.validate config.json data/pilot_items.jsonl

Writes <items>.validation.json next to the items file. Exits non-zero if any item fails any check.
"""
import json
import re
import sys
from pathlib import Path

from ae import read_jsonl, solvers
from ae.len_passages import BANNED_WORDS, PASSAGES
from ae.stimuli import CONDITIONS, WRAPPER, prompt_integers, sha256_text


def token_counter(name):
    import tiktoken  # only dependency; proxy for the (unpublished) GPT-6 tokenizer
    enc = tiktoken.get_encoding(name)
    return lambda s: len(enc.encode(s))


def _one_symbol_diff(a, b):
    if len(a) != len(b):
        return False
    diffs = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if len(diffs) != 1:
        return False
    i = diffs[0]
    line = a[:i].rsplit("\n", 1)[-1] + a[i:].split("\n", 1)[0]
    return a[i] == "x" and b[i] == "y" and line.lstrip().startswith("x_{n+1}")


def _strip_yz(text):
    lines = [l for l in text.split("\n") if not re.match(r"^\s*[yz]_\{n\+1\}", l)]
    return re.sub(r", y_0 = \d+, z_0 = \d+", "", "\n".join(lines))


def _perturb_init(text, var, p):
    return re.sub(rf"\b{var}_0 = (\d+)", lambda m: f"{var}_0 = {(int(m.group(1)) + 1) % p}", text)


def check_item(it, cfg, ntok):
    P, prm, ans, k, p = it["prompts"], it["params"], it["answers"], cfg["k"], cfg["p"]
    c = {}
    c["params_match_config"] = prm["p"] == p and prm["k"] == k
    c["prompt_sha256"] = all(sha256_text(P[x]) == it["prompt_sha256"][x] for x in CONDITIONS)
    c["wrapper_identical"] = all(P[x].startswith(WRAPPER) for x in CONDITIONS)
    gen = {x: solvers.solve_general(P[x]) for x in CONDITIONS}
    c["general_solver_matches_stored"] = all(gen[x] == ans[x] for x in CONDITIONS)
    try:
        single = {x: solvers.solve_single(P[x]) for x in ("SIMPLE", "LEN", "IRREL")}
        c["single_solver_matches_stored"] = all(single[x] == ans[x] for x in single)
    except solvers.NotSingleVariable:
        c["single_solver_matches_stored"] = False
    try:
        solvers.solve_single(P["REL"])
        c["single_solver_rejects_REL"] = False
    except solvers.NotSingleVariable:
        c["single_solver_rejects_REL"] = True
    c["same_answer_SIMPLE_LEN_IRREL"] = ans["SIMPLE"] == ans["LEN"] == ans["IRREL"]
    c["REL_answer_differs"] = ans["REL"] != ans["SIMPLE"]
    c["IRREL_REL_one_symbol"] = _one_symbol_diff(P["IRREL"], P["REL"])
    passage = PASSAGES[prm["passage"]]
    c["LEN_is_passage_plus_SIMPLE"] = P["LEN"] == WRAPPER + passage + "\n\n" + P["SIMPLE"][len(WRAPPER):]
    words = re.findall(r"[a-z]+", passage.lower())
    c["LEN_passage_clean"] = not re.search(r"\d", passage) and not any(w in BANNED_WORDS for w in words)
    # no cycle shortcut: x_0..x_k distinct, recomputed by the independent solver
    c["no_short_cycles"] = all(len({s["x"] for s in solvers.trajectory(P[x])}) == k + 1 for x in ("SIMPLE", "REL"))
    c["answer_not_in_prompt"] = all(ans[x] not in prompt_integers(P[x]) for x in CONDITIONS)
    # inertness (IRREL) and liveness (REL), by ablation and by perturbation
    c["IRREL_ablation_unchanged"] = solvers.solve_general(_strip_yz(P["IRREL"])) == ans["IRREL"]
    c["IRREL_perturb_yz_unchanged"] = all(
        solvers.solve_general(_perturb_init(P["IRREL"], v, p)) == ans["IRREL"] for v in ("y", "z"))
    c["REL_perturb_yz_changes"] = any(
        solvers.solve_general(_perturb_init(P["REL"], v, p)) != ans["REL"] for v in ("y", "z"))
    # diagnostics recomputed independently, distinct from each other and from the correct answer
    tu, tc = solvers.trajectory(P["IRREL"], k + 1), solvers.trajectory(P["REL"], k + 1)
    expect = {"SIMPLE": {"x_prev": tu[k - 1]["x"], "x_next": tu[k + 1]["x"]},
              "IRREL": {"y_k": tu[k]["y"], "z_k": tu[k]["z"], "x_prev": tu[k - 1]["x"], "x_next": tu[k + 1]["x"]},
              "REL": {"missed_relevance": ans["IRREL"], "y_k": tc[k]["y"], "z_k": tc[k]["z"],
                      "x_prev": tc[k - 1]["x"], "x_next": tc[k + 1]["x"]}}
    expect["LEN"] = expect["SIMPLE"]
    c["diagnostics_match"] = it["diagnostics"] == expect
    c["diagnostics_distinct"] = all(len(set(d.values())) == len(d) and ans[x] not in d.values()
                                    for x, d in it["diagnostics"].items())
    # token matching (proxy tokenizer; the pilot re-checks with API input_tokens)
    t = {x: ntok(P[x]) for x in CONDITIONS}
    d_irrel, d_len = t["IRREL"] - t["SIMPLE"], t["LEN"] - t["SIMPLE"]
    c["LEN_token_match"] = d_irrel > 0 and abs(d_len - d_irrel) <= cfg["len_match_tolerance"] * d_irrel
    c["REL_IRREL_same_tokens"] = abs(t["REL"] - t["IRREL"]) <= 1
    return c, t


def validate(items, cfg):
    ntok = token_counter(cfg["tokenizer_proxy"])
    rows = []
    for it in items:
        checks, toks = check_item(it, cfg, ntok)
        rows.append({"item_id": it["item_id"], "tokens_proxy": toks,
                     "failures": [n for n, ok in checks.items() if not ok], "checks": checks})
    ids = [it["item_id"] for it in items]
    keys = [tuple(sorted(it["params"].items())) for it in items]
    report = {"n_items": len(items), "n_pass": sum(not r["failures"] for r in rows),
              "unique_item_ids": len(set(ids)) == len(ids), "unique_params": len(set(keys)) == len(keys),
              "tokenizer_proxy": cfg["tokenizer_proxy"], "items": rows}
    report["all_pass"] = report["n_pass"] == len(items) and report["unique_item_ids"] and report["unique_params"]
    return report


def main():
    cfg = json.loads(Path(sys.argv[1]).read_text())
    path = Path(sys.argv[2])
    items = read_jsonl(path)
    rep = validate(items, cfg)
    out = path.with_suffix(".validation.json")
    out.write_text(json.dumps(rep, indent=2))
    deltas = sorted({(r["tokens_proxy"]["IRREL"] - r["tokens_proxy"]["SIMPLE"],
                      r["tokens_proxy"]["LEN"] - r["tokens_proxy"]["SIMPLE"]) for r in rep["items"]})
    print(f"{path}: {rep['n_pass']}/{rep['n_items']} items pass all checks; "
          f"unique ids={rep['unique_item_ids']} unique params={rep['unique_params']}")
    print(f"proxy token deltas over SIMPLE (IRREL, LEN): {deltas}")
    for r in rep["items"]:
        if r["failures"]:
            print(f"  FAIL {r['item_id']}: {', '.join(r['failures'])}")
    print(f"wrote {out}")
    sys.exit(0 if rep["all_pass"] else 1)


if __name__ == "__main__":
    main()
