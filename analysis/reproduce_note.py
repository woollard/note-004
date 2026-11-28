#!/usr/bin/env python3
"""
Reproduce the numbers reported in Experiment Note 04 from the frozen observations.

    python3 analysis/reproduce_note.py                 # rescore raw responses, rerun the analysis, compare
    python3 analysis/reproduce_note.py --json runs/reproduce/note04.json

Standard library only. No model calls, no credentials, no network.

What it does:
  1. Builds a working copy in runs/reproduce/ with the original layout: the original config.json, the frozen
     items and the two frozen Batch output files (data/run/half{1,2}_output.jsonl, the raw API responses).
  2. Runs the original, unchanged analysis there (python -m ae.analyze_main): it extracts
     usage.output_tokens_details.reasoning_tokens, parses the final ANSWER: line, scores each call against the
     pre-computed answer and runs the two-stage bootstrap (seed 5103, 10,000 draws).
  3. Checks that the regenerated summary.json and REPORT.md are byte-identical to the frozen copies in data/run/.
  4. Independently recomputes the primary estimates from the frozen scored observations (data/run/observations.csv)
     with the same estimator functions, and checks that they agree.
  5. Prints the condition table, contrasts, S, per-item ratios, accuracy, sensitivity analyses and length checks,
     and compares them with the values printed in the note (analysis/note04_reported.json, comparison only).
The files in data/ are only read, never written.
"""
import argparse
import csv
import json
import shutil
import statistics as st
import subprocess
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data"
sys.path.insert(0, str(REPO))

from ae.analyze_main import CONTRASTS, bootstrap, cells_from, ci, stats   # noqa: E402

CONDS = ["SIMPLE", "LEN", "IRREL", "REL"]


def check_out(path):
    p = Path(path).resolve()
    for d in ("data", "configs"):
        f = REPO / d
        if p == f or f in p.parents:
            sys.exit(f"refusing to write into {d}/. Use runs/.")
    return p


def rescore(out):
    if out.exists():
        shutil.rmtree(out)
    (out / "data").mkdir(parents=True)
    (out / "runs" / "main").mkdir(parents=True)
    shutil.copyfile(REPO / "config.json", out / "config.json")
    shutil.copyfile(DATA / "main_items.jsonl", out / "data" / "main_items.jsonl")
    for h in (1, 2):
        shutil.copyfile(DATA / "run" / f"half{h}_output.jsonl", out / "runs" / "main" / f"half{h}_output.jsonl")
    p = subprocess.run([sys.executable, "-m", "ae.analyze_main", str(out / "config.json")], cwd=REPO,
                       capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"ae.analyze_main failed:\n{p.stdout}\n{p.stderr}")
    same = {n: (out / "runs" / "main" / n).read_bytes() == (DATA / "run" / n).read_bytes()
            for n in ("summary.json", "REPORT.md")}
    return json.loads((out / "runs" / "main" / "summary.json").read_text()), same


def from_observations(cfg):
    """Primary estimates from the frozen scored observations, with the original estimator functions."""
    with open(DATA / "run" / "observations.csv", newline="", encoding="utf-8") as f:
        obs = list(csv.DictReader(f))
    rows = [{"item_id": r["item_id"], "condition": r["condition"], "rep": int(r["replicate"]),
             "R": int(r["reasoning_tokens"]), "truncated": r["truncated"] == "1", "class": r["answer_class"]}
            for r in obs]
    cells = cells_from(rows)
    point = stats(cells)
    bs = bootstrap(cells, cfg["bootstrap_draws"], cfg["bootstrap_seed"])
    return {"n": len(rows), "mean": point["mean"], **{k: {"est": point[k], "ci95": ci(bs[k])} for k in CONTRASTS}}


def q(v, printed):
    return Decimal(repr(float(v))).quantize(Decimal(printed), rounding=ROUND_HALF_UP)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Reproduce Experiment Note 04's numbers offline.")
    ap.add_argument("--out", default=str(REPO / "runs" / "reproduce"), help="working directory (default runs/reproduce)")
    ap.add_argument("--json", default=None, help="also write the recomputed values to this JSON file")
    a = ap.parse_args(argv)
    cfg = json.loads((REPO / "config.json").read_text())
    res, same = rescore(check_out(a.out))
    P, C = res["primary"], res["controls"]
    obs = from_observations(cfg)

    pim = res["per_item_means"]
    ratios = {i: v["REL"] / v["SIMPLE"] for i, v in pim.items()}
    n_cond = {c: sum(C["classes_by_condition"][c].values()) for c in CONDS}
    correct = {c: C["classes_by_condition"][c].get("correct", 0) for c in CONDS}
    rel_irrel = P["dR_rel"]["est"] - P["dR_irrel"]["est"]
    sens = res["sensitivity"]

    print(f"Calls: {res['n_calls_ok']} completed of {res['n_expected']} expected; API errors {res['n_errors']}; "
          f"items in primary sample {res['n_items_primary']}; model {C['models_seen']}; "
          f"effort echoed {C['echo_effort_seen']}")
    print("\nReported reasoning tokens (usage.output_tokens_details.reasoning_tokens) by condition")
    print(f"  {'condition':<10}{'calls':>6}{'mean [95% CI]':>28}{'median':>9}{'correct':>9}{'truncated':>11}"
          f"{'input tok (median)':>20}")
    for c in CONDS:
        m = P["condition_mean"][c]
        print(f"  {c:<10}{n_cond[c]:>6}{m['est']:>10.1f} [{m['ci95'][0]:7.1f}, {m['ci95'][1]:7.1f}]"
              f"{P['condition_median_of_calls'][c]:>9.1f}{correct[c]:>6}/{n_cond[c]:<3}{C['truncated_by_condition'][c]:>8}"
              f"{C['input_tokens_median'][c]:>20.0f}")
    print("\nContrasts (two-stage bootstrap over items and replicate calls; seed 5103; 10,000 draws)")
    for k, label in (("dR_rel", "REL - SIMPLE"), ("dR_irrel", "IRREL - SIMPLE"), ("dR_length", "LEN - SIMPLE"),
                     ("dR_structure", "IRREL - LEN"), ("S", "S = (IRREL - SIMPLE) / (REL - SIMPLE)")):
        e = P[k]
        nd = 3 if k == "S" else 1
        print(f"  {label:<40}{e['est']:+10.{nd}f}  [{e['ci95'][0]:+.{nd}f}, {e['ci95'][1]:+.{nd}f}]")
    print(f"  {'REL - IRREL (point estimate; no CI in the analysis)':<40}{rel_irrel:+10.1f}")
    print("\nPer-item REL / SIMPLE ratio of item means: "
          f"min {min(ratios.values()):.2f}, median {st.median(ratios.values()):.2f}, max {max(ratios.values()):.2f}; "
          f"REL > SIMPLE for {sum(r > 1 for r in ratios.values())}/{len(ratios)} items")
    print("\nPre-specified sensitivity analyses for S")
    print(f"  geometric means (log(R + 1)) {sens['S_geometric']:+.3f}")
    print(f"  correct responses only       {sens['S_correct_only']['S']:+.3f}  ({sens['S_correct_only']['n_items']} items)")
    for r in (1, 2):
        print(f"  replicate {r} only             {sens[f'S_replicate_{r}']['S']:+.3f}")
    print(f"\nAnswers: {C['classes_by_condition']}; parse failures {C['parse_failures']}; "
          f"ANSWER not on last line {C['answer_not_on_last_line']}")
    print(f"Length control: median API input tokens SIMPLE {C['input_tokens_median']['SIMPLE']:.0f}, "
          f"LEN {C['input_tokens_median']['LEN']:.0f}, IRREL {C['input_tokens_median']['IRREL']:.0f}, "
          f"REL {C['input_tokens_median']['REL']:.0f}")

    rep = json.loads((REPO / "analysis" / "note04_reported.json").read_text())
    checks = [("calls", res["n_calls_ok"], rep["calls_total"]), ("items", res["n_items_primary"], rep["items"]),
              ("API errors", res["n_errors"], rep["api_errors"]),
              ("truncations", sum(C["truncated_by_condition"].values()), rep["truncations"]),
              ("missing ANSWER line (LEN)", C["classes_by_condition"]["LEN"].get("parse_fail", 0), rep["LEN_missing_answer_line"])]
    for c in CONDS:
        checks += [(f"{c} calls", n_cond[c], rep["calls_per_condition"]),
                   (f"{c} mean reasoning tokens", P["condition_mean"][c]["est"], rep["mean_reasoning_tokens"][c]),
                   (f"{c} correct", correct[c], rep["correct"][c]),
                   (f"{c} accuracy (%)", 100 * correct[c] / n_cond[c], rep["accuracy_pct"][c])]
    checks += [("REL - SIMPLE", P["dR_rel"]["est"], rep["REL_minus_SIMPLE"]["est"]),
               ("REL - SIMPLE CI low", P["dR_rel"]["ci95"][0], rep["REL_minus_SIMPLE"]["ci"][0]),
               ("REL - SIMPLE CI high", P["dR_rel"]["ci95"][1], rep["REL_minus_SIMPLE"]["ci"][1]),
               ("REL - IRREL", rel_irrel, rep["REL_minus_IRREL"]),
               ("IRREL - LEN", P["dR_structure"]["est"], rep["IRREL_minus_LEN"]["est"]),
               ("IRREL - LEN CI low", P["dR_structure"]["ci95"][0], rep["IRREL_minus_LEN"]["ci"][0]),
               ("IRREL - LEN CI high", P["dR_structure"]["ci95"][1], rep["IRREL_minus_LEN"]["ci"][1]),
               ("IRREL - LEN CI low (rounded)", P["dR_structure"]["ci95"][0], rep["IRREL_minus_LEN"]["ci_rounded"][0]),
               ("IRREL - LEN CI high (rounded)", P["dR_structure"]["ci95"][1], rep["IRREL_minus_LEN"]["ci_rounded"][1]),
               ("S", P["S"]["est"], rep["S"]["est"]), ("S CI low", P["S"]["ci95"][0], rep["S"]["ci"][0]),
               ("S CI high", P["S"]["ci95"][1], rep["S"]["ci"][1]),
               ("per-item ratio min", min(ratios.values()), rep["per_item_REL_over_SIMPLE"]["min"]),
               ("per-item ratio max", max(ratios.values()), rep["per_item_REL_over_SIMPLE"]["max"]),
               ("per-item ratio median", st.median(ratios.values()), rep["per_item_REL_over_SIMPLE"]["median"]),
               ("items with REL > SIMPLE", sum(r > 1 for r in ratios.values()), rep["per_item_REL_over_SIMPLE"]["items_REL_greater"]),
               ("S, geometric means", sens["S_geometric"], rep["sensitivity_S"]["geometric"]),
               ("S, correct responses only", sens["S_correct_only"]["S"], rep["sensitivity_S"]["correct_only"]),
               ("S, replicate 1 only", sens["S_replicate_1"]["S"], rep["sensitivity_S"]["replicate_1"]),
               ("S, replicate 2 only", sens["S_replicate_2"]["S"], rep["sensitivity_S"]["replicate_2"])]
    print("\nComparison with the values printed in Experiment Note 04 (recomputed value rounded to the note's precision)")
    bad = 0
    for label, val, printed in checks:
        ok = q(val, printed) == Decimal(printed)
        bad += not ok
        shown = f"{val:.4f}" if isinstance(val, float) else str(val)
        print(f"  {'yes' if ok else 'NO ':<4}{label:<34}{shown:>14}  note: {printed}")

    agree = all(abs(obs["mean"][c] - P["condition_mean"][c]["est"]) < 1e-9 for c in CONDS) and \
        all(obs[k]["est"] == P[k]["est"] and obs[k]["ci95"] == P[k]["ci95"] for k in CONTRASTS)
    print(f"\nFrom the frozen scored observations (observations.csv, {obs['n']} rows): estimates and CIs "
          f"{'identical to' if agree else 'DIFFER FROM'} the rescored analysis")
    print("Regenerated outputs byte-identical to data/run/: "
          + ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in same.items()))
    ok = bad == 0 and agree and all(same.values())
    print("ALL MATCH" if ok else f"{bad} mismatch(es)")
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"summary": res, "per_item_ratio": ratios,
                                            "byte_identical": same}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
