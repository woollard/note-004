"""Offline tests. No network.  .venv/bin/python -m unittest discover -s tests -v"""
import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from ae import read_jsonl, solvers
from ae.analyze_pilot import analyze
from ae.pilot import Budget, plan, request_body
from ae.score import classify, parse_answer
from ae.stimuli import CONDITIONS, make_items, render_prompt, simulate
from ae.validate import _one_symbol_diff, token_counter, validate

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config.json").read_text())
WORKED = {"p": 997, "k": 8, "x0": 465, "c": 888, "y0": 575, "z0": 879, "d1": 412, "d2": 58, "passage": 0}


class TestConstruction(unittest.TestCase):
    def test_worked_example_from_design(self):
        su = simulate(997, 8, 465, 575, 879, 888, 412, 58, coupled=False)
        sc = simulate(997, 8, 465, 575, 879, 888, 412, 58, coupled=True)
        self.assertEqual((su[8][0], sc[8][0]), (880, 772))
        self.assertEqual((su[8][1], su[8][2], sc[8][1], sc[8][2]), (709, 165, 319, 878))
        for cond, want in [("SIMPLE", 880), ("LEN", 880), ("IRREL", 880), ("REL", 772)]:
            self.assertEqual(solvers.solve_general(render_prompt(WORKED, cond)), want, cond)

    def test_single_solver_rejects_live_rule(self):
        self.assertEqual(solvers.solve_single(render_prompt(WORKED, "IRREL")), 880)
        with self.assertRaises(solvers.NotSingleVariable):
            solvers.solve_single(render_prompt(WORKED, "REL"))

    def test_one_symbol_diff(self):
        irrel, rel = render_prompt(WORKED, "IRREL"), render_prompt(WORKED, "REL")
        self.assertTrue(_one_symbol_diff(irrel, rel))
        self.assertFalse(_one_symbol_diff(irrel, irrel))
        self.assertFalse(_one_symbol_diff(irrel, irrel.replace("y_0 = 575", "y_0 = 576")))

    def test_generated_items_pass_validation(self):
        items = make_items("T", 8, 999, 997, 8)
        rep = validate(items, CFG)
        self.assertTrue(rep["all_pass"], [r["failures"] for r in rep["items"]])

    def test_validation_catches_tampering(self):
        it = make_items("T", 1, 998, 997, 8)[0]
        it["answers"]["REL"] = it["answers"]["IRREL"]
        rep = validate([it], CFG)
        self.assertFalse(rep["all_pass"])
        self.assertIn("general_solver_matches_stored", rep["items"][0]["failures"])

    def test_generation_is_deterministic(self):
        self.assertEqual(make_items("T", 3, 5101, 997, 8), make_items("T", 3, 5101, 997, 8))


class TestScoring(unittest.TestCase):
    def test_parse_answer(self):
        self.assertEqual(parse_answer("work...\nANSWER: 880"), (880, True))
        self.assertEqual(parse_answer("ANSWER: 1\nmore\n**ANSWER: 772**"), (772, True))
        self.assertEqual(parse_answer("ANSWER: 5\nthat is all"), (5, False))
        self.assertEqual(parse_answer("no answer here"), (None, False))

    def test_classify(self):
        it = make_items("T", 1, 997, 997, 8)[0]
        d = it["diagnostics"]["REL"]
        self.assertEqual(classify(it, "REL", it["answers"]["REL"], False), "correct")
        self.assertEqual(classify(it, "REL", d["missed_relevance"], False), "missed_relevance")
        self.assertEqual(classify(it, "IRREL", it["diagnostics"]["IRREL"]["y_k"], False), "y_k")
        self.assertEqual(classify(it, "REL", None, False), "parse_fail")
        self.assertEqual(classify(it, "REL", 1, True), "truncated")


class TestRunner(unittest.TestCase):
    def test_plan_shape(self):
        items = read_jsonl(ROOT / CFG["pilot_items"])[:3]
        calls = plan(CFG, items)
        self.assertEqual(len(calls), 38)
        self.assertNotIn("reasoning", calls[0][5])
        for c in calls[1:]:
            self.assertEqual(c[5]["reasoning"], {"effort": "medium", "mode": "standard"})
            self.assertEqual(c[5]["model"], "gpt-6-astra")
            self.assertNotIn("temperature", c[5])
        for r in (1, 2, 3):
            keys = [c[2] for c in calls if c[1] == r]
            self.assertEqual(len(set(keys)), 12)
        self.assertEqual(len({c[2] for c in calls}), 38)

    def test_budget_guard(self):
        b = Budget(CFG)
        body = request_body(CFG, "x" * 400)
        res = b.reservation(body)
        self.assertGreater(res, 1.5)  # 32k output tokens at $50/M dominates
        n = 0
        while b.acquire(res) is not None:
            n += 1
        self.assertEqual(n, int(CFG["pilot_budget_cap_usd"] // res))
        self.assertTrue(b.stopped)


def fake_response(prompt, R, answer, ntok, status="completed"):
    return {"id": "resp_fake", "object": "response", "status": status, "model": "gpt-6-astra",
            "reasoning": {"effort": "medium", "mode": "standard"},
            "output": [{"type": "reasoning", "id": "rs_fake", "summary": []},
                       {"type": "message", "content": [{"type": "output_text", "text": f"...\nANSWER: {answer}"}]}],
            "usage": {"input_tokens": ntok(prompt) + 7, "input_tokens_details": {"cached_tokens": 0},
                      "output_tokens": R + 40, "output_tokens_details": {"reasoning_tokens": R}}}


class TestPilotAnalysis(unittest.TestCase):
    """End-to-end on a synthetic raw log, so the verdict logic is exercised before any real call."""

    def run_synthetic(self, means):
        tmp = Path(tempfile.mkdtemp())
        try:
            cfg = dict(CFG, sim_draws=150, bootstrap_draws=300)
            (tmp / "data").mkdir()
            shutil.copy(ROOT / CFG["pilot_items"], tmp / CFG["pilot_items"])
            shutil.copy(ROOT / Path(CFG["pilot_items"]).with_suffix(".validation.json"),
                        tmp / Path(CFG["pilot_items"]).with_suffix(".validation.json"))
            items = read_jsonl(tmp / CFG["pilot_items"])[:3]
            ntok, rng = token_counter(cfg["tokenizer_proxy"]), random.Random(0)
            out = tmp / cfg["pilot_out_dir"]
            out.mkdir(parents=True)
            with (out / "raw.jsonl").open("w") as f:
                for i, (ph, rnd, key, it, cond, body) in enumerate(plan(cfg, items)):
                    R = max(1, int(rng.gauss(means[cond], 0.08 * means[cond])))
                    resp = fake_response(it["prompts"][cond], R, it["answers"][cond], ntok)
                    f.write(json.dumps({"call_key": key, "status": "done", "phase": ph, "round": rnd,
                                        "item_id": it["item_id"], "condition": cond, "http_status": 200,
                                        "response_raw": resp, "failed_attempts": [], "latency_ms": 1000,
                                        "cost_usd": 0.0}) + "\n")
            return analyze(cfg, tmp)[0]
        finally:
            shutil.rmtree(tmp)

    def test_passing_pilot(self):
        res = self.run_synthetic({"SIMPLE": 1000, "LEN": 1030, "IRREL": 1400, "REL": 4000})
        self.assertEqual(res["verdict"], "PASS", res)
        self.assertAlmostEqual(res["descriptive_S"]["S"], 400 / 3000, delta=0.05)

    def test_denominator_too_small_fails_b(self):
        res = self.run_synthetic({"SIMPLE": 1000, "LEN": 1030, "IRREL": 1200, "REL": 1500})
        self.assertIn("b", res["verdict"])
        self.assertTrue(any("k 8 -> 12" in n for n in res["notes"]))


if __name__ == "__main__":
    unittest.main()
