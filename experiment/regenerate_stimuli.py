#!/usr/bin/env python3
"""Regenerate the matched items and Batch request files with the original generator, validate them with the
independent reference solvers, and compare them with the frozen freeze-v1 stimuli.

    python3 experiment/regenerate_stimuli.py                          # seed 5201, 24 items -> runs/stimuli-5201/
    python3 experiment/regenerate_stimuli.py --seed 7301 --n 30       # new matched items for further research

New in the public artifact. It writes a config.json into the output directory (paths pointing back at this
repository) and then runs the unchanged modules:
    python -m ae.generate <out>/config.json --set main --n N --force      (items; checks overlap with the pilot pool)
    python -m ae.validate <out>/config.json <out>/main_items.jsonl        (independent solvers, intervention, length)
    python -m ae.batch build <out>/config.json                            (the randomized request files)
It refuses to write inside data/ or configs/, so the frozen stimuli cannot be overwritten.

ae.validate counts tokens with tiktoken's o200k_base encoding (requirements.txt). tiktoken downloads that
public encoding file on first use and caches it; nothing else needs the network.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FROZEN = {"items": REPO / "data" / "main_items.jsonl",
          "half1": REPO / "data" / "batch" / "main_half1.jsonl",
          "half2": REPO / "data" / "batch" / "main_half2.jsonl"}


def records(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def main():
    ap = argparse.ArgumentParser(description="Regenerate and validate matched items.")
    ap.add_argument("--seed", type=int, default=5201, help="item seed (original main study: 5201)")
    ap.add_argument("--n", type=int, default=24, help="number of matched items (original: 24)")
    ap.add_argument("--out", default=None, help="output directory (default: runs/stimuli-<seed>)")
    a = ap.parse_args()
    out = Path(a.out or REPO / "runs" / f"stimuli-{a.seed}").resolve()
    for d in ("data", "configs"):
        f = REPO / d
        if out == f or f in out.parents:
            sys.exit(f"refusing to write into {d}/: it holds the frozen stimuli or the configs. Use runs/.")
    out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((REPO / "config.json").read_text())
    rel = lambda p: os.path.relpath(p, out)
    half = (a.n + 1) // 2
    cfg.update(main_item_seed=a.seed, main_n_items=a.n, main_halves=[[1, half], [half + 1, a.n]],
               main_items="main_items.jsonl", batch_dir="batch", main_out_dir="runs/main",
               pilot_items=rel(REPO / "data" / "pilot_items.jsonl"))
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def run(*args):
        p = subprocess.run([sys.executable, "-m", *args], cwd=REPO, capture_output=True, text=True)
        print((p.stdout + p.stderr).strip())
        return p.returncode

    status = run("ae.generate", str(out / "config.json"), "--set", "main", "--n", str(a.n), "--force")
    if status:
        sys.exit(status)
    status = run("ae.validate", str(out / "config.json"), str(out / "main_items.jsonl"))
    if run("ae.batch", "build", str(out / "config.json"), "--force"):
        sys.exit(1)
    if a.seed == 5201 and a.n == 24:
        new = {"items": out / "main_items.jsonl", "half1": out / "batch" / "main_half1.jsonl",
               "half2": out / "batch" / "main_half2.jsonl"}
        for k in FROZEN:
            byte = new[k].read_bytes() == FROZEN[k].read_bytes()
            sem = records(new[k]) == records(FROZEN[k])
            print(f"compared with frozen {FROZEN[k].relative_to(REPO)}: byte-identical {'yes' if byte else 'NO'}; "
                  f"semantically identical {'yes' if sem else 'NO'}")
            status = status or (0 if sem else 1)
    sys.exit(status)


if __name__ == "__main__":
    main()
