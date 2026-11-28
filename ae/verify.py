"""Independent replay of the main analysis (DESIGN-v2 §9: 'verify.py replays steps 1–4 exactly').

python -m ae.verify config.json

Checks, in order:
  1. Freeze: MANIFEST.json hashes match the frozen files.
  2. Stimuli: every main item still passes the independent-solver assertions (ae.validate).
  3. Submitted requests: each Batch input file matches its manifest hash, and every line's body is exactly
     request_body(config, frozen prompt) for its custom_id (192 unique custom_ids over both halves).
  4. Outputs: each fetched output/error file matches the sha256 recorded at fetch time, and every output
     custom_id belongs to the submitted half.
  5. Replay: re-running the analysis from the raw outputs reproduces runs/main/summary.json exactly.
Exits non-zero on any failure.
"""
import hashlib
import json
import sys
from pathlib import Path

from ae import read_jsonl
from ae.analyze_main import analyze
from ae.batch import batch_path, build_lines, parse_custom_id
from ae.pilot import request_body
from ae.validate import validate


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def run(cfg, root, require_outputs=True):
    fails, notes = [], []
    man = json.loads((root / "MANIFEST.json").read_text())
    bad = [rel for rel, h in man["sha256"].items() if sha256(root / rel) != h]
    (fails if bad else notes).append(f"1. manifest hashes: {'MISMATCH ' + str(bad) if bad else 'OK'} "
                                     f"({len(man['sha256'])} files)")

    items = read_jsonl(root / cfg["main_items"])
    val = validate(items, cfg)
    (notes if val["all_pass"] else fails).append(f"2. stimuli: {val['n_pass']}/{val['n_items']} pass independent checks")

    by_id = {it["item_id"]: it for it in items}
    ids, mismatch = set(), 0
    for h in (1, 2):
        lines = read_jsonl(batch_path(cfg, root, h))
        if lines != build_lines(cfg, items, h):
            mismatch += 1
        for l in lines:
            item_id, cond, _ = parse_custom_id(l["custom_id"])
            if l["body"] != request_body(cfg, by_id[item_id]["prompts"][cond]):
                mismatch += 1
            ids.add(l["custom_id"])
    n_req = len(items) * len(cfg["conditions"]) * cfg["main_replicates"]
    ok3 = mismatch == 0 and len(ids) == n_req
    (notes if ok3 else fails).append(f"3. batch inputs: {len(ids)} unique custom_ids (expected {n_req}); "
                                     f"body/order mismatches: {mismatch}")

    state_path = root / cfg["main_out_dir"] / "batches.json"
    if not state_path.exists():
        (fails if require_outputs else notes).append("4-5. no batches submitted yet; outputs not checked")
        return fails, notes
    state = json.loads(state_path.read_text())
    for h, rec in sorted(state["halves"].items()):
        for kind in ("output", "error"):
            p = root / cfg["main_out_dir"] / f"half{h}_{kind}.jsonl"
            if f"{kind}_sha256" in rec:
                (notes if p.exists() and sha256(p) == rec[f"{kind}_sha256"] else fails).append(
                    f"4. half{h}_{kind}.jsonl sha256 {'OK' if p.exists() and sha256(p) == rec[f'{kind}_sha256'] else 'MISMATCH'}")
        p = root / cfg["main_out_dir"] / f"half{h}_output.jsonl"
        if p.exists():
            submitted = {l["custom_id"] for l in read_jsonl(batch_path(cfg, root, int(h)))}
            stray = [l["custom_id"] for l in read_jsonl(p) if l["custom_id"] not in submitted]
            (fails if stray else notes).append(f"4. half{h} output custom_ids all submitted: {not stray}")
    summ = root / cfg["main_out_dir"] / "summary.json"
    if summ.exists():
        replay = json.loads(json.dumps(analyze(cfg, root), sort_keys=True))
        saved = json.loads(summ.read_text())
        (notes if replay == saved else fails).append(f"5. replay reproduces summary.json exactly: {replay == saved}")
    else:
        fails.append("5. runs/main/summary.json missing; run ae.analyze_main first")
    return fails, notes


def main():
    cfg_path = Path(sys.argv[1]).resolve()
    cfg, root = json.loads(cfg_path.read_text()), cfg_path.parent
    pre = "--pre-submit" in sys.argv
    fails, notes = run(cfg, root, require_outputs=not pre)
    for n in notes:
        print("  ok   " + n)
    for f in fails:
        print("  FAIL " + f)
    print("VERIFIED" if not fails else "NOT VERIFIED")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
