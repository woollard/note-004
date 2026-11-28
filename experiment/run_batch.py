#!/usr/bin/env python3
"""Run the main experiment through the OpenAI Batch API, using the original, unchanged ae.batch.

    python3 experiment/run_batch.py plan config.json                 # offline: the request plan; no key, no network
    python3 experiment/run_batch.py submit config.json --half 1      # spends money: uploads and creates a batch
    python3 experiment/run_batch.py status config.json
    python3 experiment/run_batch.py fetch config.json --half 1
    python3 experiment/run_batch.py submit config.json --half 2      # refused unless 2 x half-1 cost <= the cap
    python3 experiment/run_batch.py fetch config.json --half 2
    python3 experiment/run_batch.py cancel config.json --half 1

New in the public artifact. Everything except `plan` is delegated to ae.batch.main(), byte-identical to the
freeze-v1 code. This wrapper changes only two things around it:

  1. The freeze check. The original ae.freeze.check_freeze() requires the original repository's git tag
     freeze-v1, a clean working tree and the original MANIFEST.json, none of which exist in a public clone.
     It is replaced (for this process only) by a check that the main items and both request files are
     byte-identical to the hashes recorded in data/freeze/MANIFEST.json, the original freeze-v1 manifest.
  2. Frozen-data protection. Commands that write (build, submit, fetch, cancel, status) are refused if the
     configured output directory (main_out_dir) lies inside data/, and `build --force` is refused if it would
     rewrite a request file inside data/.

With the original config.json, new runs are recorded in runs/main/ (git-ignored). The historical run is in
data/run/ and is never written.
"""
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import ae.batch as batch      # noqa: E402
import ae.freeze as freeze    # noqa: E402
from ae import read_jsonl     # noqa: E402

DATA = REPO / "data"
FROZEN_MANIFEST = DATA / "freeze" / "MANIFEST.json"


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def inside(path, parent):
    path, parent = Path(path).resolve(), Path(parent).resolve()
    return path == parent or parent in path.parents


def public_freeze_check(cfg, root):
    """Replacement for ae.freeze.check_freeze: frozen inputs must match the original freeze-v1 hashes."""
    man = json.loads(FROZEN_MANIFEST.read_text())["sha256"]
    problems = []
    for rel in (cfg["main_items"], f"{cfg['batch_dir']}/main_half1.jsonl", f"{cfg['batch_dir']}/main_half2.jsonl"):
        p = (root / rel).resolve()
        key = str(p.relative_to(REPO)) if inside(p, REPO) else None
        if key not in man:
            problems.append(f"{rel}: not a freeze-v1 file; this wrapper submits only the frozen requests")
        elif sha256(p) != man[key]:
            problems.append(f"{rel}: sha256 differs from the freeze-v1 manifest")
    return problems


def plan(cfg, root):
    items = read_jsonl(root / cfg["main_items"])
    print("PLAN -- offline; no requests, no API key")
    print(f"api            : {cfg['api_base']} (files, batches); each request targets {cfg['batch_endpoint']} "
          f"via the Batch API, completion window {cfg['completion_window']}")
    print(f"model          : {cfg['model']}; reasoning.effort={cfg['effort']}, reasoning.mode={cfg['mode']}, "
          f"max_output_tokens={cfg['max_output_tokens']}, store={cfg['store']}")
    print(f"items          : {len(items)} ({cfg['main_items']}); replicates {cfg['main_replicates']}; "
          f"conditions {', '.join(cfg['conditions'])}")
    for h in (1, 2):
        lines = batch.build_lines(cfg, items, h)
        p = batch.batch_path(cfg, root, h)
        same = p.exists() and read_jsonl(p) == lines
        print(f"half {h}         : {len(lines)} requests, items {cfg['main_halves'][h - 1]}, order seed "
              f"'{cfg['main_order_seed']}|half{h}'; frozen request file {p.relative_to(REPO)} "
              f"{'matches' if same else 'DIFFERS FROM'} the rebuilt plan")
        print("                 first custom_ids: " + ", ".join(l["custom_id"] for l in lines[:4]) + ", ...")
    problems = public_freeze_check(cfg, root)
    print("freeze check   : " + ("OK (items and request files match freeze-v1)" if not problems
                                 else "; ".join(problems)))
    print(f"outputs        : {(root / cfg['main_out_dir']).resolve()}")
    print(f"half-2 gate    : submit half 2 only if 2 x actual half-1 Batch cost <= ${cfg['main_budget_cap_usd_batch']}"
          f" (prices in config: ${cfg['price_input_per_token'] * 1e6:g} / ${cfg['price_output_per_token'] * 1e6:g}"
          f" per M input/output tokens, Batch x{cfg['batch_discount']})")
    first = batch.build_lines(cfg, items, 1)[0]
    print(f"\nfirst request line of half 1:\n{json.dumps(first, indent=2, ensure_ascii=False)}")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    cmd, cfg_path = sys.argv[1], Path(sys.argv[2]).resolve()
    cfg, root = json.loads(cfg_path.read_text()), cfg_path.parent
    if cmd == "plan":
        plan(cfg, root)
        return
    if cmd in ("build", "submit", "status", "fetch", "cancel") and inside(root / cfg["main_out_dir"], DATA):
        sys.exit(f"refusing: main_out_dir {cfg['main_out_dir']} is inside data/, which holds the frozen run")
    if cmd == "build" and "--force" in sys.argv and inside(root / cfg["batch_dir"], DATA):
        sys.exit("refusing: build --force would rewrite the frozen request files in data/batch/")
    if cmd == "project":
        sys.exit("project needs the pilot's raw log, which is not distributed; "
                 "the frozen projection is data/batch/projection.json")
    freeze.check_freeze = lambda _root: public_freeze_check(cfg, root)   # used by ae.batch.cmd_submit
    sys.argv = [sys.argv[0]] + sys.argv[1:]
    batch.main()


if __name__ == "__main__":
    main()
