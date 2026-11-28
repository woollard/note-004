"""Pilot analysis and pass/fail verdict (DESIGN-v2 §10). Reads only local files; no network.

python -m ae.analyze_pilot config.json

Writes runs/pilot/pilot_report.md and runs/pilot/pilot_summary.json.
R throughout = API-reported reasoning tokens (usage.output_tokens_details.reasoning_tokens), not inference compute.
"""
import json
import math
import random
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ae import read_jsonl
from ae.score import call_cost, classify, output_text, parse_answer, usage_fields
from ae.stimuli import CONDITIONS


# ---------------------------------------------------------------- loading
def load_calls(raw_path, items_by_id, cfg):
    """Latest HTTP-200 record per call_key, flattened. Also returns non-200 / not-launched records."""
    latest, other = {}, []
    for r in read_jsonl(raw_path):
        if r["status"] == "done" and r["http_status"] == 200:
            latest[r["call_key"]] = r
        else:
            other.append(r)
    rows = []
    for key, r in latest.items():
        resp = r["response_raw"]
        u = usage_fields(resp)
        text = output_text(resp)
        truncated = resp.get("status") == "incomplete"
        ans, on_last = parse_answer(text)
        item = items_by_id[r["item_id"]]
        rows.append({
            "call_key": key, "phase": r["phase"], "round": r["round"], "item_id": r["item_id"],
            "condition": r["condition"], "usage": u,
            "R": u["reasoning_tokens"] if u else None,
            "visible": (u["output_tokens"] - u["reasoning_tokens"]) if u and None not in
            (u["output_tokens"], u["reasoning_tokens"]) else None,
            "input_tokens": u["input_tokens"] if u else None,
            "status": resp.get("status"), "incomplete_reason": (resp.get("incomplete_details") or {}).get("reason"),
            "truncated": truncated, "answer": ans, "answer_on_last_line": on_last,
            "class": classify(item, r["condition"], ans, truncated),
            "model": resp.get("model"), "echo_effort": (resp.get("reasoning") or {}).get("effort"),
            "echo_mode": (resp.get("reasoning") or {}).get("mode"),
            "cost_usd": call_cost(u, cfg), "latency_ms": r["latency_ms"]})
    return rows, other


# ---------------------------------------------------------------- statistics
def mean(xs):
    return sum(xs) / len(xs)


def s_stat(cell_means):
    """S as a ratio of condition means; cell_means = {cond: [item-level means]} (items aligned)."""
    m = {c: mean(v) for c, v in cell_means.items()}
    den = m["REL"] - m["SIMPLE"]
    num = m["IRREL"] - m["SIMPLE"]
    return (num / den if den else float("nan")), num, den, m


def two_stage_bootstrap(cells, items, draws, seed):
    """cells[(item, cond)] = [R per replicate]. Resample items, then replicates within each item x cond."""
    rng = random.Random(seed)
    out = []
    for _ in range(draws):
        pick = [rng.choice(items) for _ in items]
        cm = {c: [mean([rng.choice(cells[(i, c)]) for _ in cells[(i, c)]]) for i in pick] for c in CONDITIONS}
        s, num, den, m = s_stat(cm)
        out.append((s, num, den, (m["LEN"] - m["SIMPLE"]) / num if num else float("nan")))
    return out


def ci(xs, lo=0.025, hi=0.975):
    xs = sorted(x for x in xs if not math.isnan(x))
    if not xs:
        return [float("nan"), float("nan")]
    return [xs[int(lo * (len(xs) - 1))], xs[int(hi * (len(xs) - 1))]]


def variance_components(cells, items, reps):
    """Balanced two-way random-item ANOVA with replication on y = log(R + 1).
    Returns item SD, item x condition SD, residual SD per condition, and condition means of y."""
    y = {k: [math.log(v + 1) for v in vals] for k, vals in cells.items()}
    I, C, r = len(items), len(CONDITIONS), reps
    cell = {k: mean(v) for k, v in y.items()}
    g = mean(list(cell.values()))
    im = {i: mean([cell[(i, c)] for c in CONDITIONS]) for i in items}
    cm = {c: mean([cell[(i, c)] for i in items]) for c in CONDITIONS}
    sse = sum((v - cell[k]) ** 2 for k, vals in y.items() for v in vals)
    ms_e = sse / (I * C * (r - 1))
    ms_ic = r * sum((cell[(i, c)] - im[i] - cm[c] + g) ** 2 for i in items for c in CONDITIONS) / ((I - 1) * (C - 1))
    ms_i = C * r * sum((im[i] - g) ** 2 for i in items) / (I - 1)
    sd_e_c = {c: math.sqrt(mean([st.variance(y[(i, c)]) for i in items])) for c in CONDITIONS}
    return {"sd_item": math.sqrt(max(0.0, (ms_i - ms_ic) / (C * r))),
            "sd_item_x_cond": math.sqrt(max(0.0, (ms_ic - ms_e) / r)),
            "sd_resid_by_cond": sd_e_c, "mean_log_by_cond": cm, "ms": {"E": ms_e, "IC": ms_ic, "I": ms_i}}


def simulate_halfwidth(vc, n, r, draws, seed):
    rng = random.Random(seed)
    ss = []
    for _ in range(draws):
        cm = {c: [] for c in CONDITIONS}
        for _i in range(n):
            u = rng.gauss(0, vc["sd_item"])
            for c in CONDITIONS:
                v = rng.gauss(0, vc["sd_item_x_cond"])
                reps = [max(math.exp(vc["mean_log_by_cond"][c] + u + v + rng.gauss(0, vc["sd_resid_by_cond"][c])) - 1, 0)
                        for _ in range(r)]
                cm[c].append(mean(reps))
        ss.append(s_stat(cm)[0])
    lo, hi = ci(ss)
    return (hi - lo) / 2


# ---------------------------------------------------------------- verdict
def analyze(cfg, root):
    items_all = read_jsonl(root / cfg["pilot_items"])
    items = items_all[: cfg["pilot_n_items"]]
    by_id = {it["item_id"]: it for it in items}
    ids = [it["item_id"] for it in items]
    val = json.loads((root / cfg["pilot_items"]).with_suffix(".validation.json").read_text())
    out = root / cfg["pilot_out_dir"]
    rows, other = load_calls(out / "raw.jsonl", by_id, cfg)
    p0 = {r["call_key"]: r for r in rows if r["phase"] == "P0"}
    p1 = [r for r in rows if r["phase"] == "P1"]
    reps = cfg["pilot_replicates"]
    expected = len(ids) * len(CONDITIONS) * reps

    res = {"criteria": {}, "notes": []}
    crit = res["criteria"]

    # infrastructure first: everything downstream assumes complete, usable data
    usage_ok = all(r["usage"] and None not in (r["usage"]["reasoning_tokens"], r["usage"]["output_tokens"],
                                                r["usage"]["input_tokens"]) for r in rows)
    n_trunc = sum(r["truncated"] for r in rows)
    n_parse = sum(r["class"] == "parse_fail" for r in p1)
    crit["infra"] = {
        "P0_both_ok": "P0-default" in p0 and "P0-medium" in p0,
        "P1_complete": len(p1) == expected, "n_P1": len(p1), "expected_P1": expected,
        "usage_fields_present": usage_ok, "truncations": n_trunc, "parse_failures": n_parse,
        "non_200_or_not_launched_records": len(other)}
    crit["infra"]["pass"] = (crit["infra"]["P0_both_ok"] and crit["infra"]["P1_complete"] and usage_ok
                             and n_trunc == 0 and n_parse <= 1)
    res["p0"] = {k: {"echo_effort": v["echo_effort"], "echo_mode": v["echo_mode"], "model": v["model"],
                     "R": v["R"], "class": v["class"]} for k, v in p0.items()}
    if not crit["infra"]["P1_complete"] or not usage_ok:
        res["verdict"] = "INCOMPLETE"
        res["notes"].append("P1 is incomplete or usage fields are missing; criteria (a)-(d) are not evaluated.")
        return res, rows

    cells = defaultdict(list)
    for r in p1:
        cells[(r["item_id"], r["condition"])].append(r["R"])
    cellmean = {k: mean(v) for k, v in cells.items()}
    cond_mean = {c: mean([cellmean[(i, c)] for i in ids]) for c in CONDITIONS}
    cond_median = {c: st.median([r["R"] for r in p1 if r["condition"] == c]) for c in CONDITIONS}
    res["R_by_condition"] = {"mean_of_item_means": cond_mean, "median_of_calls": cond_median,
                             "item_means": {f"{i}|{c}": cellmean[(i, c)] for i in ids for c in CONDITIONS}}

    # (a) measurable variation at fixed effort
    rel_zero = sum(r["R"] == 0 for r in p1 if r["condition"] == "REL")
    spread = max(cond_mean.values()) / min(cond_mean.values()) if min(cond_mean.values()) > 0 else float("inf")
    crit["a"] = {"REL_calls_with_zero_R": rel_zero, "median_R_SIMPLE": cond_median["SIMPLE"],
                 "max_over_min_condition_mean": spread}
    crit["a"]["pass"] = rel_zero == 0 and cond_median["SIMPLE"] >= 100 and spread > 1.10

    # (b) relevant complexity raises R (approved 2026-10-09 wording)
    ratios = {i: (cellmean[(i, "REL")] / cellmean[(i, "SIMPLE")]) if cellmean[(i, "SIMPLE")] > 0 else float("inf")
              for i in ids}
    missed = sum(r["class"] == "missed_relevance" for r in p1 if r["condition"] == "REL")
    n_rel = sum(r["condition"] == "REL" for r in p1)
    crit["b"] = {"REL_over_SIMPLE_by_item": ratios, "median_ratio": st.median(ratios.values()),
                 "REL_gt_SIMPLE_all_items": all(cellmean[(i, "REL")] > cellmean[(i, "SIMPLE")] for i in ids),
                 "missed_relevance": missed, "n_REL_calls": n_rel}
    crit["b"]["pass"] = crit["b"]["median_ratio"] >= 2.0 and crit["b"]["REL_gt_SIMPLE_all_items"] and missed <= 1

    # (c) irrelevant complexity without changing the answer or the required computation
    tok = {(i, c): st.median([r["input_tokens"] for r in p1 if r["item_id"] == i and r["condition"] == c])
           for i in ids for c in CONDITIONS}
    match = {}
    for i in ids:
        d_irrel, d_len = tok[(i, "IRREL")] - tok[(i, "SIMPLE")], tok[(i, "LEN")] - tok[(i, "SIMPLE")]
        match[i] = {"IRREL_minus_SIMPLE": d_irrel, "LEN_minus_SIMPLE": d_len,
                    "REL_minus_IRREL": tok[(i, "REL")] - tok[(i, "IRREL")],
                    "ok": d_irrel > 0 and abs(d_len - d_irrel) <= cfg["len_match_tolerance"] * d_irrel
                    and abs(tok[(i, "REL")] - tok[(i, "IRREL")]) <= 1}
    correct = {c: sum(r["class"] == "correct" for r in p1 if r["condition"] == c) for c in CONDITIONS}
    yz = sum(r["class"] in ("y_k", "z_k") for r in p1 if r["condition"] == "IRREL")
    offline_ok = val["all_pass"] and val["n_items"] == cfg["pilot_pool_size"]
    crit["c"] = {"offline_validation": f"{val['n_pass']}/{val['n_items']}", "api_token_match": match,
                 "correct_by_condition": correct, "IRREL_y_or_z_answers": yz}
    crit["c"]["pass"] = (offline_ok and all(m["ok"] for m in match.values())
                         and abs(correct["IRREL"] - correct["SIMPLE"]) <= 1
                         and abs(correct["LEN"] - correct["SIMPLE"]) <= 1 and yz <= 1)

    # (d) run-to-run noise vs effect, and projected main-study precision under the cost cap
    pooled_sd = math.sqrt(mean([st.variance(v) for v in cells.values()]))
    effect = cond_mean["REL"] - cond_mean["SIMPLE"]
    vc = variance_components(cells, ids, reps)
    cost_by_cond = {c: mean([r["cost_usd"] for r in p1 if r["condition"] == c]) for c in CONDITIONS}
    options = []
    for n, r in cfg["main_design_options"]:
        cost = n * r * sum(cost_by_cond.values()) * cfg["batch_discount"]
        hw = simulate_halfwidth(vc, n, r, cfg["sim_draws"], f"{cfg['sim_seed']}|{n}|{r}")
        options.append({"n_items": n, "replicates": r, "calls": n * r * len(CONDITIONS),
                        "projected_cost_batch_usd": cost, "projected_S_ci_halfwidth": hw,
                        "within_cap": cost <= cfg["main_budget_cap_usd_batch"]})
    feasible = [o for o in options if o["within_cap"] and o["projected_S_ci_halfwidth"] <= cfg["main_ci_halfwidth_abandon"]]
    best = min(feasible, key=lambda o: (o["projected_S_ci_halfwidth"], o["calls"])) if feasible else None
    crit["d"] = {"pooled_within_cell_sd": pooled_sd, "REL_minus_SIMPLE": effect,
                 "sd_over_effect": pooled_sd / effect if effect > 0 else float("inf"),
                 "variance_components_log_scale": vc, "design_options": options, "recommended_option": best,
                 "note": "Variance components rest on 3 items; the item-level SDs are rough."}
    crit["d"]["pass"] = effect > 0 and pooled_sd <= 0.5 * effect and best is not None

    # descriptive S on pilot data (not an estimate for the note; 3 items)
    s, num, den, _ = s_stat({c: [cellmean[(i, c)] for i in ids] for c in CONDITIONS})
    bs = two_stage_bootstrap(cells, ids, cfg["bootstrap_draws"], cfg["bootstrap_seed"])
    res["descriptive_S"] = {"S": s, "S_ci95": ci([b[0] for b in bs]), "IRREL_minus_SIMPLE": num,
                            "IRREL_minus_SIMPLE_ci95": ci([b[1] for b in bs]), "REL_minus_SIMPLE": den,
                            "REL_minus_SIMPLE_ci95": ci([b[2] for b in bs]),
                            "length_share": (cond_mean["LEN"] - cond_mean["SIMPLE"]) / num if num else float("nan"),
                            "length_share_ci95": ci([b[3] for b in bs]),
                            "caution": "3 pilot items; descriptive only, not pooled into the main study."}
    res["controls"] = {"classes_by_condition": {c: dict(Counter(r["class"] for r in p1 if r["condition"] == c))
                                                for c in CONDITIONS},
                       "answer_not_on_last_line": sum(not r["answer_on_last_line"] for r in p1 if r["answer"] is not None),
                       "visible_tokens_mean": {c: mean([r["visible"] for r in p1 if r["condition"] == c]) for c in CONDITIONS},
                       "latency_s_median": {c: st.median([r["latency_ms"] for r in p1 if r["condition"] == c]) / 1000
                                            for c in CONDITIONS},
                       "models_seen": sorted({r["model"] for r in rows if r["model"]}),
                       "echo_effort_P1": sorted({str(r["echo_effort"]) for r in p1})}
    res["spend_usd"] = sum(r["cost_usd"] for r in rows) + sum(
        a.get("cost_usd", 0) for o in other for a in o.get("failed_attempts", [])) + sum(
        o.get("cost_usd", 0) for o in other if o.get("status") == "done")

    # verdict and the allowed next step (DESIGN-v2 §10)
    passes = {k: crit[k]["pass"] for k in ("infra", "a", "b", "c", "d")}
    if all(passes.values()):
        res["verdict"] = "PASS"
        res["notes"].append("All pilot criteria pass. Bring numbers and the recommended (n, r) to the owner before freezing.")
    else:
        res["verdict"] = "FAIL: " + ", ".join(k for k, ok in passes.items() if not ok)
        if not passes["b"]:
            if crit["b"]["missed_relevance"] > 1:
                res["notes"].append("(b) failed on missed relevance: owner decision (make the coupling visible, "
                                    "e.g. '+ 2*y_n', or abandon).")
            else:
                res["notes"].append("(b) failed on magnitude only: the one allowed adjustment is k 8 -> 12, "
                                    "re-running REL and SIMPLE on 3 items x 2 replicates (<= 12 calls).")
        if not passes["c"]:
            res["notes"].append("(c) failed: fix the construction or the LEN text once, then re-run.")
        if not passes["a"]:
            res["notes"].append("(a) failed: R does not vary measurably at fixed effort; abandon unless the "
                                "one adjustment round fixes it.")
        if not passes["d"]:
            res["notes"].append("(d) failed: noise too large for an affordable design; abandon per DESIGN-v2 §10.")
    return res, rows


def fmt(x, nd=1):
    if isinstance(x, float):
        return "nan" if math.isnan(x) else f"{x:,.{nd}f}"
    return str(x)


def report_md(res):
    L = ["# Pilot report — Looks Hard, Isn't", "",
         "R = API-reported reasoning tokens (not total inference compute).", "",
         f"**Verdict: {res['verdict']}**", ""]
    L += [f"- {n}" for n in res["notes"]] + [""]
    L += ["## P0 configuration", "", "| call | echoed effort | echoed mode | model | R | answer |", "|---|---|---|---|---|---|"]
    for k, v in res.get("p0", {}).items():
        L.append(f"| {k} | {v['echo_effort']} | {v['echo_mode']} | {v['model']} | {v['R']} | {v['class']} |")
    c = res["criteria"]
    L += ["", "## Infrastructure", "", "```", json.dumps(c["infra"], indent=2), "```"]
    if "a" not in c:
        return "\n".join(L)
    rb = res["R_by_condition"]
    L += ["", "## Reasoning tokens by condition", "", "| condition | mean of item means | median of calls |", "|---|---|---|"]
    for cond in CONDITIONS:
        L.append(f"| {cond} | {fmt(rb['mean_of_item_means'][cond])} | {fmt(rb['median_of_calls'][cond])} |")
    L += ["", "## Criteria", "",
          f"**(a) {'PASS' if c['a']['pass'] else 'FAIL'}**: REL calls with R=0: {c['a']['REL_calls_with_zero_R']}; "
          f"median R in SIMPLE: {fmt(c['a']['median_R_SIMPLE'])} (needs >= 100); max/min condition mean: "
          f"{fmt(c['a']['max_over_min_condition_mean'], 2)} (needs > 1.10).", "",
          f"**(b) {'PASS' if c['b']['pass'] else 'FAIL'}**: REL/SIMPLE by item "
          f"{ {k: round(v, 2) for k, v in c['b']['REL_over_SIMPLE_by_item'].items()} }; median "
          f"{fmt(c['b']['median_ratio'], 2)} (needs >= 2.0); REL > SIMPLE for all items: "
          f"{c['b']['REL_gt_SIMPLE_all_items']}; missed relevance {c['b']['missed_relevance']}/{c['b']['n_REL_calls']} (needs <= 1).", "",
          f"**(c) {'PASS' if c['c']['pass'] else 'FAIL'}**: offline {c['c']['offline_validation']}; correct by condition "
          f"{c['c']['correct_by_condition']}; IRREL y_k/z_k answers {c['c']['IRREL_y_or_z_answers']}; API token match:", "",
          "| item | IRREL−SIMPLE | LEN−SIMPLE | REL−IRREL | ok |", "|---|---|---|---|---|"]
    for i, m in c["c"]["api_token_match"].items():
        L.append(f"| {i} | {m['IRREL_minus_SIMPLE']} | {m['LEN_minus_SIMPLE']} | {m['REL_minus_IRREL']} | {m['ok']} |")
    d = c["d"]
    L += ["", f"**(d) {'PASS' if d['pass'] else 'FAIL'}**: pooled within-cell SD {fmt(d['pooled_within_cell_sd'])} vs "
          f"REL−SIMPLE {fmt(d['REL_minus_SIMPLE'])} (ratio {fmt(d['sd_over_effect'], 2)}, needs <= 0.5).", "",
          "| n items | replicates | calls | projected Batch cost | projected S CI half-width | within cap |", "|---|---|---|---|---|---|"]
    for o in d["design_options"]:
        L.append(f"| {o['n_items']} | {o['replicates']} | {o['calls']} | ${o['projected_cost_batch_usd']:.2f} | "
                 f"{o['projected_S_ci_halfwidth']:.3f} | {o['within_cap']} |")
    L += ["", f"Recommended option: {d['recommended_option']}", "", f"_{d['note']}_"]
    ds = res["descriptive_S"]
    L += ["", "## Descriptive S (pilot only)", "",
          f"S = {fmt(ds['S'], 3)} (95% CI {fmt(ds['S_ci95'][0], 3)} to {fmt(ds['S_ci95'][1], 3)}); "
          f"IRREL−SIMPLE = {fmt(ds['IRREL_minus_SIMPLE'])} tokens; REL−SIMPLE = {fmt(ds['REL_minus_SIMPLE'])} tokens; "
          f"length share of IRREL−SIMPLE = {fmt(ds['length_share'], 2)}.", "", f"_{ds['caution']}_", "",
          "## Controls", "", "```", json.dumps(res["controls"], indent=2), "```", "",
          f"Pilot spend at list price: ${res['spend_usd']:.4f}"]
    return "\n".join(L)


def main():
    cfg_path = Path(sys.argv[1]).resolve()
    cfg, root = json.loads(cfg_path.read_text()), cfg_path.parent
    res, rows = analyze(cfg, root)
    out = root / cfg["pilot_out_dir"]
    (out / "pilot_summary.json").write_text(json.dumps(res, indent=2, default=str))
    md = report_md(res)
    (out / "pilot_report.md").write_text(md)
    print(md)


if __name__ == "__main__":
    main()
