"""The 38-call pilot (DESIGN-v2 §10). Synchronous Responses API calls. Resumable; append-only raw log.

python -m ae.pilot config.json --dry-run     # prints the exact plan and request bodies; no network
python -m ae.pilot config.json               # runs the pilot (needs OPENAI_API_KEY)

Order:
  P0 (sequential): P0-default = item 1 SIMPLE with no `reasoning` object (reads Astra's default effort);
                   P0-medium  = item 1 SIMPLE with effort=medium, mode=standard.
                   If either does not return HTTP 200, the run stops before P1.
  P1: replicate rounds r = 1..3. Each round is the 3 items x 4 conditions (12 calls) in a seeded random order.
      A round finishes before the next starts, so a budget stop leaves complete replicates.

Budget guard ($10 cap, actual usage at list price): a call is launched only if
  spent + in-flight reservations + reservation(new) <= cap,
  where reservation = estimated input + max_output_tokens, priced at list price.
"""
import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from ae import read_jsonl
from ae.score import call_cost, usage_fields
from ae.stimuli import CONDITIONS


def now():
    return datetime.now(timezone.utc).isoformat()


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load_dotenv(path):
    """Minimal .env reader so the key never has to be typed into the command line."""
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def request_body(cfg, prompt, default_effort=False):
    body = {"model": cfg["model"], "input": [{"role": "user", "content": prompt}],
            "max_output_tokens": cfg["max_output_tokens"], "store": cfg["store"]}
    if not default_effort:
        body["reasoning"] = {"effort": cfg["effort"], "mode": cfg["mode"]}
    return body


def plan(cfg, items):
    """Return [(phase, round, call_key, item, cond, body)], P0 first, then P1 rounds."""
    first = items[0]
    calls = [("P0", 0, "P0-default", first, "SIMPLE", request_body(cfg, first["prompts"]["SIMPLE"], True)),
             ("P0", 0, "P0-medium", first, "SIMPLE", request_body(cfg, first["prompts"]["SIMPLE"]))]
    for r in range(1, cfg["pilot_replicates"] + 1):
        rnd = [(it, c) for it in items for c in CONDITIONS]
        random.Random(f"{cfg['pilot_order_seed']}|{r}").shuffle(rnd)
        calls += [("P1", r, f"{it['item_id']}|{c}|r{r}", it, c, request_body(cfg, it["prompts"][c])) for it, c in rnd]
    return calls


class Budget:
    def __init__(self, cfg, spent=0.0):
        self.cfg, self.cap = cfg, cfg["pilot_budget_cap_usd"]
        self.spent, self.reserved, self.lock, self.stopped = spent, 0.0, threading.Lock(), False

    def reservation(self, body):
        chars = sum(len(m["content"]) for m in body["input"])
        return (chars / 2.5 + 50) * self.cfg["price_input_per_token"] + \
            self.cfg["max_output_tokens"] * self.cfg["price_output_per_token"]

    def acquire(self, res):
        with self.lock:
            if self.stopped or self.spent + self.reserved + res > self.cap:
                self.stopped = True
                return None
            self.reserved += res
            return self.spent

    def settle(self, res, cost):
        with self.lock:
            self.reserved -= res
            self.spent += cost


def post(url, key, body, timeout):
    req = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        status, text = None, json.dumps({"_network_error": repr(e)})
    lat = int((time.monotonic() - t0) * 1000)
    try:
        return status, json.loads(text), lat
    except json.JSONDecodeError:
        return status, {"_unparsed": text[:5000]}, lat


class Runner:
    def __init__(self, cfg, key, raw_path, budget):
        self.cfg, self.key, self.raw, self.budget, self.lock = cfg, key, raw_path, budget, threading.Lock()

    def call(self, phase, rnd, key, item, cond, body, order_idx):
        attempts = []
        for attempt in range(self.cfg["max_retries"] + 1):
            res = self.budget.reservation(body)
            spent_before = self.budget.acquire(res)
            if spent_before is None:
                rec = {"call_key": key, "status": "not_launched_budget", "phase": phase, "round": rnd,
                       "item_id": item["item_id"], "condition": cond, "failed_attempts": attempts, "t": now()}
                self._log(rec)
                return rec
            t_sent = now()
            status, resp, lat = post(self.cfg["endpoint"], self.key, body, self.cfg["timeout_s"])
            cost = call_cost(usage_fields(resp) if isinstance(resp, dict) else None, self.cfg)
            self.budget.settle(res, cost)
            retryable = status is None or status == 429 or status >= 500
            if status == 200 or not retryable or attempt == self.cfg["max_retries"]:
                break
            attempts.append({"http_status": status, "error": resp, "t_sent": t_sent, "latency_ms": lat,
                             "cost_usd": cost})
            time.sleep(2 ** (attempt + 2))
        rec = {"call_id": str(uuid.uuid4()), "call_key": key, "status": "done", "phase": phase, "round": rnd,
               "order_index": order_idx, "item_id": item["item_id"], "condition": cond,
               "prompt_sha256": item["prompt_sha256"][cond], "request": body, "http_status": status,
               "response_raw": resp, "retries": len(attempts), "failed_attempts": attempts, "t_sent": t_sent,
               "t_received": now(), "latency_ms": lat, "cost_usd": cost, "spent_before": spent_before}
        self._log(rec)
        u = usage_fields(resp) if isinstance(resp, dict) else None
        print(f"[{now()}] {key}: http={status} reasoning_tokens={u and u['reasoning_tokens']} "
              f"cost=${cost:.4f} spent=${self.budget.spent:.4f}", flush=True)
        return rec

    def _log(self, rec):
        with self.lock, self.raw.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    cfg_path = Path(a.config).resolve()
    cfg, root = json.loads(cfg_path.read_text()), cfg_path.parent
    items_path = root / cfg["pilot_items"]
    val_path = items_path.with_suffix(".validation.json")
    if not val_path.exists() or not json.loads(val_path.read_text())["all_pass"]:
        sys.exit(f"offline validation missing or failing: run `python -m ae.validate {a.config} {items_path}` first")
    items = read_jsonl(items_path)[: cfg["pilot_n_items"]]
    calls = plan(cfg, items)

    if a.dry_run:
        for i, (ph, r, key, it, cond, body) in enumerate(calls):
            print(f"{i:2d} {ph} round={r} {key}")
        print(f"\n{len(calls)} calls. Example request bodies:")
        print(json.dumps(calls[0][5], indent=2))
        print(json.dumps(calls[2][5], indent=2))
        print(f"\nreservation per call ≈ ${Budget(cfg).reservation(calls[2][5]):.2f}; "
              f"cap ${cfg['pilot_budget_cap_usd']:.2f}; nothing was sent.")
        return

    load_dotenv(root / ".env")
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        sys.exit("OPENAI_API_KEY is not set (export it, or put it in a gitignored .env)")

    out = root / cfg["pilot_out_dir"]
    out.mkdir(parents=True, exist_ok=True)
    raw, meta_path = out / "raw.jsonl", out / "run_meta.json"
    done, spent = set(), 0.0
    if raw.exists():
        for r in read_jsonl(raw):
            spent += sum(x.get("cost_usd", 0) for x in r.get("failed_attempts", []))
            if r["status"] == "done":
                spent += r["cost_usd"]
                if r["http_status"] == 200:  # failed calls (e.g. a rejected parameter) are retried on resume
                    done.add(r["call_key"])
    git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=root).stdout.strip()
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"sessions": []}
    meta["sessions"].append({
        "started_at": now(), "git_commit": git or None, "resumed_calls": len(done), "spent_at_start": spent,
        "sha256": {str(p.relative_to(root)): sha256_file(p) for p in
                   [cfg_path, items_path, val_path, *sorted((root / "ae").glob("*.py"))]}})
    meta_path.write_text(json.dumps(meta, indent=2))

    budget = Budget(cfg, spent)
    runner = Runner(cfg, key, raw, budget)
    print(f"pilot: {len(calls)} planned, {len(done)} already done, spent ${spent:.4f} of "
          f"${cfg['pilot_budget_cap_usd']:.2f}", flush=True)

    for i, (ph, r, k, it, cond, body) in enumerate(calls[:2]):  # P0, sequential
        if k in done:
            continue
        rec = runner.call(ph, r, k, it, cond, body, i)
        if rec.get("http_status") != 200:
            print(json.dumps(rec.get("response_raw"), indent=2)[:3000])
            sys.exit(f"{k} failed (http {rec.get('http_status')}). Stopping before P1: check access/parameters.")
    with ThreadPoolExecutor(cfg["concurrency"]) as ex:
        for r in range(1, cfg["pilot_replicates"] + 1):
            todo = [(i, c) for i, c in enumerate(calls) if c[1] == r and c[0] == "P1" and c[2] not in done]
            list(ex.map(lambda ic: runner.call(*ic[1], ic[0]), todo))  # barrier per round
            if budget.stopped:
                print(f"budget guard stopped launches during round {r}; spent ${budget.spent:.4f}")
                break
    print(f"pilot finished; spent ${budget.spent:.4f}. Next: python -m ae.analyze_pilot {a.config}")


if __name__ == "__main__":
    main()
