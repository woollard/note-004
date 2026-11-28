"""Generate item sets. No network calls.

python -m ae.generate config.json --set pilot           # 50-item pilot pool -> data/pilot_items.jsonl
python -m ae.generate config.json --set main --n 20     # main set (only after pilot review; frozen later)

Refuses to overwrite an existing file unless --force is given.
"""
import argparse
import json
from pathlib import Path

from ae import read_jsonl
from ae.stimuli import make_items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--set", choices=["pilot", "main"], required=True)
    ap.add_argument("--n", type=int)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    cfg_path = Path(a.config)
    cfg = json.loads(cfg_path.read_text())
    root = cfg_path.parent
    if a.set == "pilot":
        out, n, seed, prefix = root / cfg["pilot_items"], a.n or cfg["pilot_pool_size"], cfg["pilot_item_seed"], "P"
    else:
        if not a.n:
            ap.error("--n is required for the main set (chosen after the pilot, DESIGN-v2 §6)")
        out, n, seed, prefix = root / cfg["main_items"], a.n, cfg["main_item_seed"], "M"
    if out.exists() and not a.force:
        raise SystemExit(f"{out} exists; refusing to overwrite (use --force before freezing only)")
    items = make_items(prefix, n, seed, cfg["p"], cfg["k"])
    if a.set == "main":
        pilot = root / cfg["pilot_items"]
        if pilot.exists():
            used = {tuple(sorted(it["params"].items())) for it in read_jsonl(pilot)}
            clash = [it["item_id"] for it in items if tuple(sorted(it["params"].items())) in used]
            if clash:
                raise SystemExit(f"main items overlap the pilot pool: {clash}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    print(f"wrote {len(items)} items to {out}")


if __name__ == "__main__":
    main()
