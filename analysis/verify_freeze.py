#!/usr/bin/env python3
"""Replay the original freeze-v1 verification (ae.verify, unchanged) on the files distributed here.

    python3 analysis/verify_freeze.py              # needs tiktoken (requirements.txt); prints VERIFIED

New in the public artifact. Two steps:

  A. Original manifest. Every file listed in data/freeze/MANIFEST.json (the freeze-v1 manifest, unmodified) is
     hashed at its location in this repository and compared with the recorded SHA-256. One listed file,
     README.md (the original project's working readme), is not distributed because it contains a local
     directory path; it is reported as not distributed, not as verified.
  B. Original verification. A working copy with the original directory layout is built in runs/verify/
     from the distributed files, and the unchanged `python -m ae.verify config.json` is run there. It checks
     (1) the manifest hashes, (2) every stimulus against the independent solvers, the one-symbol intervention
     and the length match, (3) both 96-request Batch files against a rebuild from the frozen items and seed,
     (4) both Batch output files against the SHA-256 recorded when they were fetched, and (5) an exact replay
     of the frozen analysis output. For step 1 the working copy's MANIFEST.json is the original with only the
     README.md entry removed, because that file is not present; step A covers the full original manifest.

ae.validate counts tokens with tiktoken's o200k_base encoding, which tiktoken downloads on first use (a
public file, about 3.6 MB) and then caches.
"""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MANIFEST = REPO / "data" / "freeze" / "MANIFEST.json"
LOCATION = {"DESIGN-v2.md": "data/freeze/DESIGN-v2.md"}   # original path -> path in this repository
NOT_DISTRIBUTED = {"README.md": "original working readme; contains a local directory path"}
RUN_FILES = ["half1_output.jsonl", "half2_output.jsonl", "batches.json", "summary.json"]


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    man = json.loads(MANIFEST.read_text())
    print(f"A. original freeze-v1 manifest ({man['tag']}, code commit {man['code_commit'][:7]}, "
          f"frozen {man['frozen_at'][:10]}): {len(man['sha256'])} files")
    bad = []
    for rel, h in man["sha256"].items():
        if rel in NOT_DISTRIBUTED:
            print(f"   not distributed  {rel} ({NOT_DISTRIBUTED[rel]})")
            continue
        p = REPO / LOCATION.get(rel, rel)
        ok = p.exists() and sha256(p) == h
        bad += [] if ok else [rel]
        print(f"   {'ok              ' if ok else 'MISMATCH        '} {rel}" + (f" -> {LOCATION[rel]}" if rel in LOCATION else ""))
    out = REPO / "runs" / "verify"
    if out.exists():
        shutil.rmtree(out)
    for rel in man["sha256"]:
        if rel in NOT_DISTRIBUTED:
            continue
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / LOCATION.get(rel, rel), out / rel)
    derived = dict(man, sha256={k: v for k, v in man["sha256"].items() if k not in NOT_DISTRIBUTED})
    (out / "MANIFEST.json").write_text(json.dumps(derived, indent=2) + "\n")
    (out / "runs" / "main").mkdir(parents=True, exist_ok=True)
    for n in RUN_FILES:
        shutil.copyfile(REPO / "data" / "run" / n, out / "runs" / "main" / n)
    print("\nB. original verification (python -m ae.verify config.json) in runs/verify/")
    p = subprocess.run([sys.executable, "-m", "ae.verify", "config.json"], cwd=out, capture_output=True, text=True)
    print(p.stdout.rstrip() or p.stderr.rstrip())
    ok = not bad and p.returncode == 0
    print(f"\n{'FREEZE VERIFIED' if ok else 'FREEZE NOT VERIFIED'}: "
          f"{len(man['sha256']) - len(NOT_DISTRIBUTED) - len(bad)} of {len(man['sha256'])} manifest files match, "
          f"{len(NOT_DISTRIBUTED)} not distributed; ae.verify {'VERIFIED' if p.returncode == 0 else 'failed'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
