"""Offline tests for the main run: Batch build, analysis, verification replay. No network."""
import hashlib
import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from ae import read_jsonl
from ae.analyze_main import analyze, report_md
from ae.batch import build_lines, parse_custom_id
from ae.pilot import request_body
from ae.stimuli import CONDITIONS
from ae.validate import token_counter
from ae.verify import run as verify_run
from tests.test_core import fake_response

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config.json").read_text())
ITEMS = read_jsonl(ROOT / CFG["main_items"])


class TestBatchBuild(unittest.TestCase):
    def test_halves(self):
        seen = set()
        for h, (lo, hi) in ((1, (1, 12)), (2, (13, 24))):
            lines = build_lines(CFG, ITEMS, h)
            self.assertEqual(len(lines), 96)
            self.assertEqual(lines, build_lines(CFG, ITEMS, h))  # deterministic order
            ids = {l["custom_id"] for l in lines}
            self.assertEqual(len(ids), 96)
            for l in lines:
                item, cond, rep = parse_custom_id(l["custom_id"])
                self.assertTrue(lo <= int(item[1:]) <= hi)
                self.assertEqual(l["url"], "/v1/responses")
                self.assertEqual(l["body"], request_body(CFG, next(i for i in ITEMS if i["item_id"] == item)["prompts"][cond]))
                self.assertEqual(l["body"]["reasoning"], {"effort": "medium", "mode": "standard"})
            seen |= ids
        self.assertEqual(len(seen), 192)

    def test_frozen_files_match_builder(self):
        for h in (1, 2):
            self.assertEqual(read_jsonl(ROOT / CFG["batch_dir"] / f"main_half{h}.jsonl"), build_lines(CFG, ITEMS, h))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class TestMainAnalysis(unittest.TestCase):
    """Synthetic Batch outputs with known condition means, through analysis and verification."""

    def make_root(self, means, truncate=()):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        for rel in ("config.json", CFG["main_items"], CFG["pilot_items"],
                    CFG["batch_dir"] + "/main_half1.jsonl", CFG["batch_dir"] + "/main_half2.jsonl"):
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, tmp / rel)
        cfg = dict(CFG, bootstrap_draws=400)
        (tmp / "config.json").write_text(json.dumps(cfg))
        (tmp / "MANIFEST.json").write_text(json.dumps({"sha256": {
            rel: sha(tmp / rel) for rel in ("config.json", CFG["main_items"])}}))
        ntok, rng = token_counter(CFG["tokenizer_proxy"]), random.Random(1)
        by_id = {it["item_id"]: it for it in ITEMS}
        out = tmp / CFG["main_out_dir"]
        out.mkdir(parents=True)
        state = {"halves": {}, "events": []}
        for h in (1, 2):
            p = out / f"half{h}_output.jsonl"
            with p.open("w") as f:
                for l in read_jsonl(tmp / CFG["batch_dir"] / f"main_half{h}.jsonl"):
                    item, cond, rep = parse_custom_id(l["custom_id"])
                    it = by_id[item]
                    R = max(1, int(rng.gauss(means[cond], 40)))
                    status = "incomplete" if l["custom_id"] in truncate else "completed"
                    body = fake_response(it["prompts"][cond], R, it["answers"][cond], ntok, status=status)
                    f.write(json.dumps({"id": "batch_req", "custom_id": l["custom_id"],
                                        "response": {"status_code": 200, "request_id": "r", "body": body},
                                        "error": None}) + "\n")
            state["halves"][str(h)] = {"batch": {"id": f"batch_{h}"}, "output_sha256": sha(p)}
        (out / "batches.json").write_text(json.dumps(state))
        return cfg, tmp

    def test_known_means_and_contrasts(self):
        cfg, root = self.make_root({"SIMPLE": 250, "LEN": 240, "IRREL": 300, "REL": 850})
        res = analyze(cfg, root)
        P = res["primary"]
        self.assertEqual(res["n_calls_ok"], 192)
        self.assertEqual(res["n_items_primary"], 24)
        self.assertAlmostEqual(P["S"]["est"], 50 / 600, delta=0.03)
        self.assertAlmostEqual(P["dR_length"]["est"] + P["dR_structure"]["est"], P["dR_irrel"]["est"], places=9)
        self.assertLess(P["S"]["ci95"][0], P["S"]["est"])
        self.assertGreater(P["S"]["ci95"][1], P["S"]["est"])
        self.assertEqual(res["controls"]["accuracy_by_condition"]["REL"], 1.0)
        self.assertIn("Primary: S", report_md(res))

    def test_truncation_excluded_and_item_dropped(self):
        ids = [l["custom_id"] for l in read_jsonl(ROOT / CFG["batch_dir"] / "main_half1.jsonl")]
        m01_rel = [i for i in ids if i.startswith("M01-REL-")]
        cfg, root = self.make_root({"SIMPLE": 250, "LEN": 240, "IRREL": 300, "REL": 850}, truncate=m01_rel)
        res = analyze(cfg, root)
        self.assertEqual(res["controls"]["truncated_by_condition"]["REL"], 2)
        self.assertEqual(res["items_dropped_primary"], ["M01"])
        self.assertEqual(res["n_items_primary"], 23)
        self.assertIn("S_truncated_included_as_reported_lower_bound", res["sensitivity"])

    def test_verify_replay_and_tamper_detection(self):
        cfg, root = self.make_root({"SIMPLE": 250, "LEN": 240, "IRREL": 300, "REL": 850})
        res = analyze(cfg, root)
        (root / cfg["main_out_dir"] / "summary.json").write_text(json.dumps(res, sort_keys=True))
        fails, _ = verify_run(cfg, root)
        self.assertEqual(fails, [])
        p = root / cfg["main_out_dir"] / "half2_output.jsonl"
        p.write_text(p.read_text().replace('"reasoning_tokens": ', '"reasoning_tokens": 1', 1))
        fails, _ = verify_run(cfg, root)
        self.assertTrue(any("half2_output.jsonl sha256 MISMATCH" in f for f in fails))
        self.assertTrue(any("replay" in f for f in fails))


if __name__ == "__main__":
    unittest.main()
