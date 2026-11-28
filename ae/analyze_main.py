"""Main analysis (DESIGN-v2 §8–§9 with amendments A2, A3). Reads only local files; no network.

python -m ae.analyze_main config.json      # -> runs/main/summary.json, runs/main/REPORT.md

R = usage.output_tokens_details.reasoning_tokens as reported by the API ("reported reasoning-token use").
It is not total internal or inference compute (A3).

Primary sample: every non-truncated call from every fetched half. Items missing a condition after
exclusions are dropped from all conditions, so contrasts stay matched within item; this is reported.
"""
import json
import math
import random
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ae import read_jsonl
from ae.batch import parse_custom_id
from ae.score import call_cost, classify, output_text, parse_answer, usage_fields
from ae.stimuli import CONDITIONS

CONTRASTS = ("S", "dR_irrel", "dR_rel", "dR_length", "dR_structure")


def mean(xs):
    return sum(xs) / len(xs)


def load_rows(cfg, root):
    items = {it["item_id"]: it for it in read_jsonl(root / cfg["main_items"])}
    outdir = root / cfg["main_out_dir"]
    rows, errors, halves = [], [], []
    for h in (1, 2):
        p = outdir / f"half{h}_output.jsonl"
        if p.exists():
            halves.append(h)
            for l in read_jsonl(p):
                item_id, cond, rep = parse_custom_id(l["custom_id"])
                resp = (l.get("response") or {}).get("body") or {}
                if (l.get("response") or {}).get("status_code") != 200:
                    errors.append({"custom_id": l["custom_id"], "half": h, "error": l.get("error") or l.get("response")})
                    continue
                u = usage_fields(resp)
                truncated = resp.get("status") == "incomplete"
                ans, on_last = parse_answer(output_text(resp))
                rows.append({"custom_id": l["custom_id"], "half": h, "item_id": item_id, "condition": cond,
                             "rep": rep, "R": u["reasoning_tokens"],
                             "visible": u["output_tokens"] - u["reasoning_tokens"],
                             "input_tokens": u["input_tokens"], "cached_tokens": u["cached_tokens"],
                             "status": resp.get("status"), "truncated": truncated, "answer": ans,
                             "answer_on_last_line": on_last,
                             "class": classify(items[item_id], cond, ans, truncated),
                             "model": resp.get("model"), "echo_effort": (resp.get("reasoning") or {}).get("effort"),
                             "cost_batch_usd": call_cost(u, cfg, cfg["batch_discount"])})
        pe = outdir / f"half{h}_error.jsonl"
        if pe.exists():
            errors += [{"custom_id": l["custom_id"], "half": h, "error": l.get("error") or l.get("response")}
                       for l in read_jsonl(pe)]
    rows.sort(key=lambda r: r["custom_id"])
    return items, rows, errors, halves


def cells_from(rows, value=lambda r: r["R"], keep=lambda r: not r["truncated"]):
    """{item: {cond: [values]}} restricted to items that have every condition after filtering."""
    cells = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if keep(r):
            cells[r["item_id"]][r["condition"]].append(value(r))
    complete = {i: {c: list(v[c]) for c in CONDITIONS} for i, v in sorted(cells.items())
                if all(v.get(c) for c in CONDITIONS)}
    return complete


def stats(cells):
    """Point estimates from {item: {cond: [R]}}: condition means of item means, and the contrasts."""
    m = {c: mean([mean(v[c]) for v in cells.values()]) for c in CONDITIONS}
    num, den = m["IRREL"] - m["SIMPLE"], m["REL"] - m["SIMPLE"]
    return {"mean": m, "S": num / den if den else float("nan"), "dR_irrel": num, "dR_rel": den,
            "dR_length": m["LEN"] - m["SIMPLE"], "dR_structure": m["IRREL"] - m["LEN"]}


def bootstrap(cells, draws, seed):
    """Two-stage: resample items with replacement, then replicates within each item x condition."""
    rng = random.Random(seed)
    ids = sorted(cells)
    out = {k: [] for k in CONTRASTS}
    out.update({f"mean_{c}": [] for c in CONDITIONS})
    for _ in range(draws):
        pick = [rng.choice(ids) for _ in ids]
        sample = {j: {c: [rng.choice(cells[i][c]) for _ in cells[i][c]] for c in CONDITIONS}
                  for j, i in enumerate(pick)}
        s = stats(sample)
        for k in CONTRASTS:
            out[k].append(s[k])
        for c in CONDITIONS:
            out[f"mean_{c}"].append(s["mean"][c])
    return out


def ci(xs):
    xs = sorted(x for x in xs if not math.isnan(x))
    return [xs[int(0.025 * (len(xs) - 1))], xs[int(0.975 * (len(xs) - 1))]] if xs else [None, None]


def variance_components(cells):
    """Random-effects decomposition on raw R (item, item x condition, replicate) by ANOVA moments.
    Requires every cell to have the same replicate count; returns None otherwise."""
    reps = {len(v[c]) for v in cells.values() for c in CONDITIONS}
    if len(reps) != 1 or reps == {1} or len(cells) < 2:
        return None
    r, I, C = reps.pop(), len(cells), len(CONDITIONS)
    cm = {(i, c): mean(cells[i][c]) for i in cells for c in CONDITIONS}
    g = mean(list(cm.values()))
    im = {i: mean([cm[(i, c)] for c in CONDITIONS]) for i in cells}
    cmean = {c: mean([cm[(i, c)] for i in cells]) for c in CONDITIONS}
    ms_e = sum((x - cm[(i, c)]) ** 2 for i in cells for c in CONDITIONS for x in cells[i][c]) / (I * C * (r - 1))
    ms_ic = r * sum((cm[(i, c)] - im[i] - cmean[c] + g) ** 2 for i in cells for c in CONDITIONS) / ((I - 1) * (C - 1))
    ms_i = C * r * sum((im[i] - g) ** 2 for i in cells) / (I - 1)
    v = {"replicate": ms_e, "item_x_condition": max(0.0, (ms_ic - ms_e) / r),
         "item": max(0.0, (ms_i - ms_ic) / (C * r))}
    tot = sum(v.values())
    return {"variance": v, "share": {k: x / tot for k, x in v.items()} if tot else None, "replicates": r,
            "within_cell_cv_by_condition": {c: mean([st.stdev(cells[i][c]) / mean(cells[i][c])
                                                     for i in cells if mean(cells[i][c]) > 0]) for c in CONDITIONS}}


def analyze(cfg, root):
    items, rows, errors, halves = load_rows(cfg, root)
    expected = len(halves) * (len(items) // 2) * len(CONDITIONS) * cfg["main_replicates"]
    cells = cells_from(rows)
    point = stats(cells)
    bs = bootstrap(cells, cfg["bootstrap_draws"], cfg["bootstrap_seed"])
    res = {"measure": "usage.output_tokens_details.reasoning_tokens (reported reasoning tokens; not total compute)",
           "halves_analyzed": halves, "n_calls_ok": len(rows), "n_expected": expected, "n_errors": len(errors),
           "n_items_primary": len(cells),
           "items_dropped_primary": sorted({r["item_id"] for r in rows} - set(cells)),
           "primary": {
               "condition_mean": {c: {"est": point["mean"][c], "ci95": ci(bs[f"mean_{c}"])} for c in CONDITIONS},
               "condition_median_of_calls": {c: st.median([r["R"] for r in rows if r["condition"] == c
                                                          and not r["truncated"]]) for c in CONDITIONS},
               **{k: {"est": point[k], "ci95": ci(bs[k])} for k in CONTRASTS}},
           }
    # sensitivity (DESIGN-v2 §9 item 7, §8 truncation)
    sens = {}
    logcells = cells_from(rows, value=lambda r: math.log(r["R"] + 1))
    gm = {c: math.exp(mean([mean(v[c]) for v in logcells.values()])) - 1 for c in CONDITIONS}
    sens["S_geometric"] = (gm["IRREL"] - gm["SIMPLE"]) / (gm["REL"] - gm["SIMPLE"]) if gm["REL"] != gm["SIMPLE"] else None
    cc = cells_from(rows, keep=lambda r: r["class"] == "correct")
    sens["S_correct_only"] = {"S": stats(cc)["S"], "n_items": len(cc)} if cc else None
    for rep in range(1, cfg["main_replicates"] + 1):
        rc = cells_from(rows, keep=lambda r, rep=rep: not r["truncated"] and r["rep"] == rep)
        sens[f"S_replicate_{rep}"] = {"S": stats(rc)["S"], "n_items": len(rc)} if rc else None
    if any(r["truncated"] for r in rows):
        tc = cells_from(rows, keep=lambda r: True)
        sens["S_truncated_included_as_reported_lower_bound"] = stats(tc)["S"]
    res["sensitivity"] = sens
    res["variance_components_raw_R"] = variance_components(cells)
    trunc = {c: sum(r["truncated"] for r in rows if r["condition"] == c) for c in CONDITIONS}
    ncond = {c: sum(r["condition"] == c for r in rows) for c in CONDITIONS}
    res["controls"] = {
        "classes_by_condition": {c: dict(Counter(r["class"] for r in rows if r["condition"] == c)) for c in CONDITIONS},
        "accuracy_by_condition": {c: (sum(r["class"] == "correct" for r in rows if r["condition"] == c) / ncond[c])
                                  if ncond[c] else None for c in CONDITIONS},
        "truncated_by_condition": trunc,
        "truncation_flag_gt_2pct": any(ncond[c] and trunc[c] / ncond[c] > 0.02 for c in CONDITIONS),
        "parse_failures": sum(r["class"] == "parse_fail" for r in rows),
        "answer_not_on_last_line": sum(r["answer"] is not None and not r["answer_on_last_line"] for r in rows),
        "visible_tokens_mean": {c: mean([r["visible"] for r in rows if r["condition"] == c]) for c in CONDITIONS if ncond[c]},
        "input_tokens_median": {c: st.median([r["input_tokens"] for r in rows if r["condition"] == c])
                                for c in CONDITIONS if ncond[c]},
        "models_seen": sorted({str(r["model"]) for r in rows}),
        "echo_effort_seen": sorted({str(r["echo_effort"]) for r in rows}),
        "cached_tokens_total": sum(r["cached_tokens"] or 0 for r in rows)}
    res["actual_cost_batch_usd"] = sum(r["cost_batch_usd"] for r in rows)
    res["per_item_means"] = {i: {c: mean(v[c]) for c in CONDITIONS} for i, v in cells.items()}
    res["errors"] = errors
    return res


def f(x, nd=1):
    return "—" if x is None else (f"{x:,.{nd}f}" if isinstance(x, float) else str(x))


def report_md(res):
    P = res["primary"]
    L = ["# Looks Hard, Isn't — main-run report",
         "### Reasoning-Token Allocation Under Relevant and Irrelevant Complexity in GPT-6 Astra", "",
         f"Measure: {res['measure']}.", "",
         f"Halves analysed: {res['halves_analyzed']}; calls OK {res['n_calls_ok']}/{res['n_expected']}; "
         f"errors {res['n_errors']}; items in primary sample {res['n_items_primary']}"
         + (f" (dropped: {res['items_dropped_primary']})" if res["items_dropped_primary"] else "") + ".", "",
         "## Reported reasoning tokens by condition", "",
         "| condition | mean of item means [95% CI] | median of calls |", "|---|---|---|"]
    for c in CONDITIONS:
        m = P["condition_mean"][c]
        L.append(f"| {c} | {f(m['est'])} [{f(m['ci95'][0])}, {f(m['ci95'][1])}] | {f(P['condition_median_of_calls'][c])} |")
    names = {"dR_rel": "Manipulation check: R̄_REL − R̄_SIMPLE (tokens)",
             "dR_irrel": "S numerator: R̄_IRREL − R̄_SIMPLE (tokens)",
             "S": "**Primary: S = (R̄_IRREL − R̄_SIMPLE) / (R̄_REL − R̄_SIMPLE)**",
             "dR_length": "ΔR_length = R̄_LEN − R̄_SIMPLE (tokens, A2)",
             "dR_structure": "ΔR_structure = R̄_IRREL − R̄_LEN (tokens, A2)"}
    L += ["", "## Estimates (two-stage bootstrap 95% CIs)", "", "| quantity | estimate | 95% CI |", "|---|---|---|"]
    for k in ("dR_rel", "dR_irrel", "S", "dR_length", "dR_structure"):
        nd = 3 if k == "S" else 1
        L.append(f"| {names[k]} | {f(P[k]['est'], nd)} | [{f(P[k]['ci95'][0], nd)}, {f(P[k]['ci95'][1], nd)}] |")
    L += ["", "## Sensitivity", "", "```", json.dumps(res["sensitivity"], indent=2), "```",
          "", "## Variance components (raw R)", "", "```", json.dumps(res["variance_components_raw_R"], indent=2), "```",
          "", "## Controls", "", "```", json.dumps(res["controls"], indent=2), "```", "",
          f"Actual cost at Batch rates: ${res['actual_cost_batch_usd']:.4f}"]
    return "\n".join(L)


def main():
    cfg_path = Path(sys.argv[1]).resolve()
    cfg, root = json.loads(cfg_path.read_text()), cfg_path.parent
    res = analyze(cfg, root)
    out = root / cfg["main_out_dir"]
    (out / "summary.json").write_text(json.dumps(res, indent=2, sort_keys=True) + "\n")
    md = report_md(res)
    (out / "REPORT.md").write_text(md + "\n")
    print(md)


if __name__ == "__main__":
    main()
