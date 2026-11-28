"""Main-run Batch submission (DESIGN-v2 A1, A5). Only `submit` and `cancel` spend money or change remote state.

python -m ae.batch build config.json        # offline: writes data/batch/main_half{1,2}.jsonl
python -m ae.batch project config.json      # offline: projected cost from pilot measurements
python -m ae.batch submit config.json --half 1
python -m ae.batch status config.json
python -m ae.batch fetch config.json --half 1
python -m ae.batch cancel config.json --half 1

submit refuses unless:
  - the freeze check passes (MANIFEST.json hashes match, and frozen paths have no uncommitted changes), and
  - that half has not been submitted before, and
  - (half 2 only) half 1 is fetched and 2 x its actual Batch cost <= main_budget_cap_usd_batch.

All remote objects (files, batches) and downloaded outputs are recorded under runs/main/.
"""
import argparse
import hashlib
import json
import os
import random
import statistics as st
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ae import read_jsonl
from ae.pilot import load_dotenv, request_body
from ae.score import call_cost, usage_fields
from ae.stimuli import CONDITIONS


def now():
    return datetime.now(timezone.utc).isoformat()


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


# ---------------------------------------------------------------- offline: build and project
def half_items(cfg, items, h):
    lo, hi = cfg["main_halves"][h - 1]
    return [it for it in items if lo <= int(it["item_id"][1:]) <= hi]


def build_lines(cfg, items, h):
    lines = [{"custom_id": f"{it['item_id']}-{c}-r{r}", "method": "POST", "url": cfg["batch_endpoint"],
              "body": request_body(cfg, it["prompts"][c])}
             for it in half_items(cfg, items, h) for c in CONDITIONS for r in range(1, cfg["main_replicates"] + 1)]
    random.Random(f"{cfg['main_order_seed']}|half{h}").shuffle(lines)
    return lines


def batch_path(cfg, root, h):
    return root / cfg["batch_dir"] / f"main_half{h}.jsonl"


def parse_custom_id(cid):
    item, cond, rep = cid.split("-")
    return item, cond, int(rep[1:])


def cmd_build(cfg, root, force):
    items = read_jsonl(root / cfg["main_items"])
    assert len(items) == cfg["main_n_items"], "main item count differs from config"
    for h in (1, 2):
        out = batch_path(cfg, root, h)
        if out.exists() and not force:
            sys.exit(f"{out} exists; refusing to overwrite")
        out.parent.mkdir(parents=True, exist_ok=True)
        lines = build_lines(cfg, items, h)
        with out.open("w") as f:
            for l in lines:
                f.write(json.dumps(l, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(f"wrote {out}: {len(lines)} requests, sha256 {sha256_file(out)}")


def projection(cfg, root):
    """Projected Batch cost of the frozen request files, from the pilot's measured usage.

    input:  pilot offset (API input_tokens − proxy tokens) applied to every request's proxy token count
    output: pilot mean output_tokens per condition (P1 calls); range uses the pilot min and max per condition
    """
    from ae.validate import token_counter
    ntok = token_counter(cfg["tokenizer_proxy"])
    pilot_items = {it["item_id"]: it for it in read_jsonl(root / cfg["pilot_items"])}
    out_tok, offsets = {c: [] for c in CONDITIONS}, []
    for r in read_jsonl(root / cfg["pilot_out_dir"] / "raw.jsonl"):
        if r.get("status") != "done" or r.get("http_status") != 200:
            continue
        u = usage_fields(r["response_raw"])
        offsets.append(u["input_tokens"] - ntok(pilot_items[r["item_id"]]["prompts"][r["condition"]]))
        if r["phase"] == "P1":
            out_tok[r["condition"]].append(u["output_tokens"])
    offset = st.median(offsets)
    pin, pout, disc = cfg["price_input_per_token"], cfg["price_output_per_token"], cfg["batch_discount"]
    halves, total = {}, {"central": 0.0, "low": 0.0, "high": 0.0, "worst_case_all_at_cap": 0.0}
    for h in (1, 2):
        acc = {k: 0.0 for k in total}
        n = 0
        for l in read_jsonl(batch_path(cfg, root, h)):
            _, cond, _ = parse_custom_id(l["custom_id"])
            inp = ntok(l["body"]["input"][0]["content"]) + offset
            for k, o in (("central", st.mean(out_tok[cond])), ("low", min(out_tok[cond])),
                         ("high", max(out_tok[cond])), ("worst_case_all_at_cap", cfg["max_output_tokens"])):
                acc[k] += disc * (inp * pin + o * pout)
            n += 1
        halves[f"half{h}"] = {"requests": n, **{k: round(v, 4) for k, v in acc.items()}}
        for k in total:
            total[k] += acc[k]
    return {"basis": "pilot P1 usage (runs/pilot/raw.jsonl, tag pilot-v1), Batch = 50% of list price, no caching assumed",
            "pilot_input_token_offset_vs_proxy": offset,
            "pilot_output_tokens_by_condition": {c: {"n": len(v), "mean": st.mean(v), "min": min(v), "max": max(v)}
                                                  for c, v in out_tok.items()},
            "halves": halves, "total_usd": {k: round(v, 4) for k, v in total.items()},
            "cap_usd_batch": cfg["main_budget_cap_usd_batch"],
            "half2_gate": "submit half 2 only if 2 x actual half-1 cost <= cap"}


def cmd_project(cfg, root):
    pr = projection(cfg, root)
    out = root / cfg["batch_dir"] / "projection.json"
    out.write_text(json.dumps(pr, indent=2) + "\n")
    print(json.dumps(pr, indent=2))
    print(f"wrote {out}")


# ---------------------------------------------------------------- remote
def api(cfg, key, method, path, body=None, files=None, raw=False):
    url = cfg["api_base"] + path
    headers = {"Authorization": f"Bearer {key}"}
    data = None
    if files:
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in files.get("fields", {}).items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        fname, content = files["file"]
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{fname}"\r\n'
                     f'Content-Type: application/jsonl\r\n\r\n'.encode() + content + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        data = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            content = r.read()
            return r.status, (content if raw else json.loads(content))
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(text)
        except json.JSONDecodeError:
            return e.code, {"_unparsed": text[:3000]}


class State:
    """runs/main/batches.json: one record per half, plus an append-only event list."""

    def __init__(self, cfg, root):
        self.path = root / cfg["main_out_dir"] / "batches.json"
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {"halves": {}, "events": []}

    def event(self, **kw):
        kw["t"] = now()
        self.data["events"].append(kw)
        self.save()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2) + "\n")


def get_key(root):
    load_dotenv(root / ".env")
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        sys.exit("OPENAI_API_KEY is not set (export it, or put it in the gitignored .env)")
    return key


def half_actual_cost(cfg, root, h):
    out = root / cfg["main_out_dir"] / f"half{h}_output.jsonl"
    if not out.exists():
        return None
    return sum(call_cost(usage_fields(l["response"]["body"]), cfg, cfg["batch_discount"])
               for l in read_jsonl(out) if l.get("response") and l["response"].get("status_code") == 200)


def cmd_submit(cfg, root, h):
    from ae.freeze import check_freeze
    problems = check_freeze(root)
    if problems:
        sys.exit("freeze check failed; not submitting:\n  " + "\n  ".join(problems))
    state = State(cfg, root)
    if str(h) in state.data["halves"]:
        sys.exit(f"half {h} was already submitted: {state.data['halves'][str(h)]['batch']['id']}")
    if h == 2:
        c1 = half_actual_cost(cfg, root, 1)
        if c1 is None:
            sys.exit("half 1 must be completed and fetched before half 2 (DESIGN-v2 A5)")
        if 2 * c1 > cfg["main_budget_cap_usd_batch"]:
            state.event(kind="half2_blocked_by_cost_rule", half1_cost=c1)
            sys.exit(f"cost rule: 2 x half-1 cost ${c1:.4f} exceeds cap ${cfg['main_budget_cap_usd_batch']}")
    key = get_key(root)
    path = batch_path(cfg, root, h)
    status, fobj = api(cfg, key, "POST", "/files",
                       files={"fields": {"purpose": "batch"}, "file": (path.name, path.read_bytes())})
    state.event(kind="file_upload", half=h, http_status=status, response=fobj, input_sha256=sha256_file(path))
    if status != 200:
        sys.exit(f"file upload failed (http {status}): {json.dumps(fobj)[:1000]}")
    body = {"input_file_id": fobj["id"], "endpoint": cfg["batch_endpoint"],
            "completion_window": cfg["completion_window"],
            "metadata": {"experiment": "astra-effort", "half": str(h), "freeze": "freeze-v1"}}
    status, bobj = api(cfg, key, "POST", "/batches", body=body)
    state.event(kind="batch_create", half=h, http_status=status, request=body, response=bobj)
    if status != 200:
        sys.exit(f"batch create failed (http {status}): {json.dumps(bobj)[:1000]}")
    state.data["halves"][str(h)] = {"input_file": str(path.relative_to(root)), "input_sha256": sha256_file(path),
                                    "file": fobj, "batch": bobj, "submitted_at": now()}
    state.save()
    print(f"submitted half {h}: batch {bobj['id']} status={bobj.get('status')}")


def cmd_status(cfg, root):
    state, key = State(cfg, root), get_key(root)
    if not state.data["halves"]:
        print("nothing submitted yet")
    for h, rec in sorted(state.data["halves"].items()):
        status, bobj = api(cfg, key, "GET", f"/batches/{rec['batch']['id']}")
        if status == 200:
            rec["batch"] = bobj
            state.save()
        print(f"half {h}: {bobj.get('id')} status={bobj.get('status')} counts={bobj.get('request_counts')}")


def cmd_fetch(cfg, root, h):
    state, key = State(cfg, root), get_key(root)
    rec = state.data["halves"].get(str(h))
    if not rec:
        sys.exit(f"half {h} not submitted")
    status, bobj = api(cfg, key, "GET", f"/batches/{rec['batch']['id']}")
    if status != 200:
        sys.exit(f"status failed: {bobj}")
    rec["batch"] = bobj
    if bobj["status"] not in ("completed", "expired", "cancelled"):
        state.save()
        sys.exit(f"half {h} is {bobj['status']}; nothing to fetch yet")
    outdir = root / cfg["main_out_dir"]
    for kind in ("output", "error"):
        fid = bobj.get(f"{kind}_file_id")
        if not fid:
            continue
        status, content = api(cfg, key, "GET", f"/files/{fid}/content", raw=True)
        if status != 200:
            sys.exit(f"download of {kind} file failed (http {status})")
        p = outdir / f"half{h}_{kind}.jsonl"
        p.write_bytes(content)
        rec[f"{kind}_sha256"] = sha256_file(p)
        print(f"wrote {p} ({len(content)} bytes)")
    rec["fetched_at"] = now()
    state.save()
    state.event(kind="fetch", half=h, status=bobj["status"], counts=bobj.get("request_counts"),
                actual_cost_batch_usd=half_actual_cost(cfg, root, h))
    print(f"half {h}: actual cost at Batch rates ${half_actual_cost(cfg, root, h):.4f}")


def cmd_cancel(cfg, root, h):
    state, key = State(cfg, root), get_key(root)
    rec = state.data["halves"].get(str(h))
    if not rec:
        sys.exit(f"half {h} not submitted")
    status, bobj = api(cfg, key, "POST", f"/batches/{rec['batch']['id']}/cancel")
    state.event(kind="cancel", half=h, http_status=status, response=bobj)
    print(f"cancel half {h}: http {status} status={bobj.get('status')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["build", "project", "submit", "status", "fetch", "cancel"])
    ap.add_argument("config")
    ap.add_argument("--half", type=int, choices=[1, 2])
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    cfg_path = Path(a.config).resolve()
    cfg, root = json.loads(cfg_path.read_text()), cfg_path.parent
    if a.command in ("submit", "fetch", "cancel") and not a.half:
        ap.error("--half is required")
    {"build": lambda: cmd_build(cfg, root, a.force), "project": lambda: cmd_project(cfg, root),
     "submit": lambda: cmd_submit(cfg, root, a.half), "status": lambda: cmd_status(cfg, root),
     "fetch": lambda: cmd_fetch(cfg, root, a.half), "cancel": lambda: cmd_cancel(cfg, root, a.half)}[a.command]()


if __name__ == "__main__":
    main()
