"""Freeze manifest (DESIGN-v2 §10 'Freezing', A5).

python -m ae.freeze write config.json    # writes MANIFEST.json for the current committed state
python -m ae.freeze check config.json    # verifies hashes and that frozen paths have no uncommitted changes
"""
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FROZEN = ["DESIGN-v2.md", "config.json", "requirements.txt", "README.md",
          "data/pilot_items.jsonl", "data/main_items.jsonl", "data/main_items.validation.json",
          "data/batch/main_half1.jsonl", "data/batch/main_half2.jsonl", "data/batch/projection.json",
          "tests/test_core.py", "tests/test_main.py"]
FROZEN_GLOBS = ["ae/*.py"]


def frozen_files(root):
    files = list(FROZEN)
    for g in FROZEN_GLOBS:
        files += sorted(str(p.relative_to(root)) for p in root.glob(g))
    return files


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def git(root, *args):
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=root).stdout.strip()


def check_freeze(root):
    root = Path(root)
    man_path = root / "MANIFEST.json"
    if not man_path.exists():
        return ["MANIFEST.json missing (not frozen)"]
    man = json.loads(man_path.read_text())
    problems = [f"hash mismatch: {rel}" for rel, h in man["sha256"].items()
                if not (root / rel).exists() or sha256(root / rel) != h]
    missing = set(frozen_files(root)) - set(man["sha256"])
    problems += [f"not in manifest: {m}" for m in sorted(missing)]
    dirty = git(root, "status", "--porcelain", "--", *man["sha256"].keys(), "MANIFEST.json")
    if dirty:
        problems.append("uncommitted changes in frozen paths:\n" + dirty)
    if not git(root, "tag", "--list", "freeze-v1"):
        problems.append("tag freeze-v1 does not exist")
    elif git(root, "rev-parse", "freeze-v1^{commit}") != git(root, "rev-parse", "HEAD") and \
            git(root, "diff", "--name-only", "freeze-v1", "HEAD", "--", *man["sha256"].keys(), "MANIFEST.json"):
        problems.append("frozen paths differ between freeze-v1 and HEAD")
    return problems


def write(root, cfg):
    root = Path(root)
    if git(root, "status", "--porcelain", "--", *frozen_files(root)):
        sys.exit("commit all frozen files before writing the manifest")
    items = [json.loads(l) for l in (root / cfg["main_items"]).read_text().splitlines() if l.strip()]
    val = json.loads((root / cfg["main_items"]).with_suffix(".validation.json").read_text())
    proj = json.loads((root / cfg["batch_dir"] / "projection.json").read_text())
    man = {"frozen_at": datetime.now(timezone.utc).isoformat(), "tag": "freeze-v1",
           "code_commit": git(root, "rev-parse", "HEAD"), "pilot_tag": "pilot-v1",
           "pilot_commit": git(root, "rev-parse", "pilot-v1^{commit}"),
           "design": "DESIGN-v2.md with post-pilot amendments A1-A5",
           "model": cfg["model"], "effort": cfg["effort"], "mode": cfg["mode"],
           "max_output_tokens": cfg["max_output_tokens"],
           "n_items": len(items), "replicates": cfg["main_replicates"], "conditions": cfg["conditions"],
           "n_requests": len(items) * len(cfg["conditions"]) * cfg["main_replicates"],
           "seeds": {"main_item_seed": cfg["main_item_seed"], "main_order_seed": cfg["main_order_seed"],
                     "bootstrap_seed": cfg["bootstrap_seed"]},
           "validation": {"n_pass": val["n_pass"], "n_items": val["n_items"], "all_pass": val["all_pass"]},
           "projected_cost_batch_usd": proj["total_usd"], "cap_usd_batch": cfg["main_budget_cap_usd_batch"],
           "sha256": {rel: sha256(root / rel) for rel in frozen_files(root)}}
    (root / "MANIFEST.json").write_text(json.dumps(man, indent=2) + "\n")
    print(json.dumps(man, indent=2))


def main():
    cmd, cfg_path = sys.argv[1], Path(sys.argv[2]).resolve()
    cfg, root = json.loads(cfg_path.read_text()), cfg_path.parent
    if cmd == "write":
        write(root, cfg)
    elif cmd == "check":
        problems = check_freeze(root)
        print("freeze check: OK" if not problems else "freeze check FAILED:\n  " + "\n  ".join(problems))
        sys.exit(1 if problems else 0)
    else:
        sys.exit("usage: python -m ae.freeze write|check config.json")


if __name__ == "__main__":
    main()
