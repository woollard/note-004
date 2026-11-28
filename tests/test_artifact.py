"""
Checks for the Experiment Note 04 public artifact (standard-library unittest).

    python3 -m unittest discover -s tests -v

tests/test_core.py and tests/test_main.py are the original freeze-v1 tests; they need tiktoken
(requirements.txt). The checks in this file need only the standard library. No test makes a network request.
"""
import contextlib
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from ae import read_jsonl, solvers                               # noqa: E402
from ae.batch import build_lines, parse_custom_id                  # noqa: E402
from ae.pilot import request_body                                  # noqa: E402
from ae.score import classify, output_text, parse_answer, usage_fields  # noqa: E402
from ae.stimuli import CONDITIONS, WRAPPER, make_items            # noqa: E402

CFG = json.loads((REPO / "config.json").read_text())
ITEMS = read_jsonl(REPO / "data" / "main_items.jsonl")
BY_ID = {it["item_id"]: it for it in ITEMS}
OUTPUTS = {h: read_jsonl(REPO / "data" / "run" / f"half{h}_output.jsonl") for h in (1, 2)}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Integrity(unittest.TestCase):
    def test_public_checksums(self):
        for line in (REPO / "data" / "SHA256SUMS").read_text().splitlines():
            digest, rel = line.split(maxsplit=1)
            self.assertEqual(sha(REPO / rel.strip()), digest, rel)

    def test_original_manifest(self):
        man = json.loads((REPO / "data" / "freeze" / "MANIFEST.json").read_text())
        for rel, h in man["sha256"].items():
            if rel == "README.md":      # original working readme, not distributed
                continue
            p = REPO / ("data/freeze/DESIGN-v2.md" if rel == "DESIGN-v2.md" else rel)
            self.assertEqual(sha(p), h, rel)
        self.assertEqual(man["seeds"], {"main_item_seed": 5201, "main_order_seed": 5202, "bootstrap_seed": 5103})

    def test_outputs_match_fetch_record(self):
        state = json.loads((REPO / "data" / "run" / "batches.json").read_text())
        for h in ("1", "2"):
            self.assertEqual(sha(REPO / "data" / "run" / f"half{h}_output.jsonl"), state["halves"][h]["output_sha256"])
            self.assertEqual(state["halves"][h]["batch"]["request_counts"], {"total": 96, "completed": 96, "failed": 0})


class Stimuli(unittest.TestCase):
    def test_regeneration_is_identical(self):
        regen = make_items("M", 24, CFG["main_item_seed"], CFG["p"], CFG["k"])
        self.assertEqual(regen, ITEMS)
        lines = (REPO / "data" / "main_items.jsonl").read_text().splitlines()
        self.assertEqual(lines, [json.dumps(it, ensure_ascii=False) for it in regen])

    def test_conditions_and_intervention(self):
        self.assertEqual(len(ITEMS), 24)
        for it in ITEMS:
            P, ans = it["prompts"], it["answers"]
            self.assertEqual(set(P), set(CONDITIONS))
            self.assertTrue(all(P[c].startswith(WRAPPER) for c in CONDITIONS))
            self.assertEqual(ans["SIMPLE"], ans["LEN"])
            self.assertEqual(ans["LEN"], ans["IRREL"])
            for c in CONDITIONS:
                self.assertEqual(solvers.solve_general(P[c]), ans[c], (it["item_id"], c))
            # exactly one character differs between IRREL and REL: x_n -> y_n in the x rule
            diffs = [i for i, (a, b) in enumerate(zip(P["IRREL"], P["REL"])) if a != b]
            self.assertEqual(len(P["IRREL"]), len(P["REL"]))
            self.assertEqual(len(diffs), 1)
            self.assertEqual((P["IRREL"][diffs[0]], P["REL"][diffs[0]]), ("x", "y"))
            self.assertIn("+ x_n +", P["IRREL"].split("\n")[3])
            self.assertIn("+ y_n +", P["REL"].split("\n")[3])
            # IRREL: the x rule is single-variable (y, z inert); REL: it is not
            self.assertEqual(solvers.solve_single(P["IRREL"]), ans["IRREL"])
            with self.assertRaises(solvers.NotSingleVariable):
                solvers.solve_single(P["REL"])
            # LEN = neutral passage + the SIMPLE problem
            self.assertTrue(P["LEN"].endswith(P["SIMPLE"][len(WRAPPER):]))
            self.assertEqual(it["params"]["k"], 8)

    def test_length_match_recorded(self):
        val = json.loads((REPO / "data" / "main_items.validation.json").read_text())
        self.assertTrue(val["all_pass"])
        self.assertEqual(val["tokenizer_proxy"], "o200k_base")
        for r in val["items"]:
            t = r["tokens_proxy"]
            d_irrel, d_len = t["IRREL"] - t["SIMPLE"], t["LEN"] - t["SIMPLE"]
            self.assertLessEqual(abs(d_len - d_irrel), CFG["len_match_tolerance"] * d_irrel)
            self.assertLessEqual(abs(t["REL"] - t["IRREL"]), 1)
        # the API's own input-token counts in the frozen responses
        tok = {}
        for h in (1, 2):
            for l in OUTPUTS[h]:
                _, cond, _ = parse_custom_id(l["custom_id"])
                tok.setdefault(cond, set()).add(l["response"]["body"]["usage"]["input_tokens"])
        self.assertEqual(tok, {"SIMPLE": {72}, "LEN": {142}, "IRREL": {144}, "REL": {144}})


class Schedule(unittest.TestCase):
    def test_request_files(self):
        seen = set()
        for h, (lo, hi) in zip((1, 2), CFG["main_halves"]):
            lines = read_jsonl(REPO / "data" / "batch" / f"main_half{h}.jsonl")
            self.assertEqual(lines, build_lines(CFG, ITEMS, h))           # seeded order '5202|half<h>'
            self.assertEqual(len(lines), 96)
            ids = [parse_custom_id(l["custom_id"]) for l in lines]
            self.assertEqual({int(i[1:]) for i, _, _ in ids}, set(range(lo, hi + 1)))
            self.assertEqual(Counter((c, r) for _, c, r in ids), {(c, r): 12 for c in CONDITIONS for r in (1, 2)})
            for l in lines:
                item, cond, _ = parse_custom_id(l["custom_id"])
                self.assertEqual(l["body"], request_body(CFG, BY_ID[item]["prompts"][cond]))
                self.assertEqual(l["url"], "/v1/responses")
            seen |= {l["custom_id"] for l in lines}
        self.assertEqual(len(seen), 192)
        body = read_jsonl(REPO / "data" / "batch" / "main_half1.jsonl")[0]["body"]
        self.assertEqual({k: body[k] for k in ("model", "max_output_tokens", "store", "reasoning")},
                         {"model": "gpt-6-astra", "max_output_tokens": 32000, "store": False,
                          "reasoning": {"effort": "medium", "mode": "standard"}})


class Observations(unittest.TestCase):
    def test_extraction_and_scoring(self):
        with open(REPO / "data" / "run" / "observations.csv", newline="") as f:
            obs = {r["call_id"]: r for r in csv.DictReader(f)}
        self.assertEqual(len(obs), 192)
        classes = Counter()
        for h in (1, 2):
            for l in OUTPUTS[h]:
                self.assertEqual(l["response"]["status_code"], 200)
                self.assertIsNone(l["error"])
                body = l["response"]["body"]
                self.assertEqual(body["status"], "completed")                 # no truncation
                self.assertEqual(body["model"], "gpt-6-astra")
                u = usage_fields(body)
                o = obs[l["custom_id"]]
                self.assertEqual(u["reasoning_tokens"], int(o["reasoning_tokens"]))
                self.assertEqual(u["reasoning_tokens"], body["usage"]["output_tokens_details"]["reasoning_tokens"])
                item, cond, _ = parse_custom_id(l["custom_id"])
                ans, _ = parse_answer(output_text(body))
                cls = classify(BY_ID[item], cond, ans, False)
                self.assertEqual(cls, o["answer_class"])
                classes[(cond, cls)] += 1
        self.assertEqual(classes[("LEN", "parse_fail")], 1)
        self.assertEqual(sum(v for (c, k), v in classes.items() if k == "correct"), 191)

    def test_parse_rules(self):
        self.assertEqual(parse_answer("work\nANSWER: 763"), (763, True))
        self.assertEqual(parse_answer("ANSWER: **12**"), (12, True))
        self.assertEqual(parse_answer("the result is 763"), (None, False))   # missing ANSWER: line -> parse_fail

    def test_reproduce_note(self):
        with tempfile.TemporaryDirectory(dir=REPO) as tmp, contextlib.redirect_stdout(io.StringIO()) as buf:
            import importlib.util
            spec = importlib.util.spec_from_file_location("rn", REPO / "analysis" / "reproduce_note.py")
            rn = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(rn)
            status = rn.main(["--out", str(Path(tmp) / "r")])
        self.assertEqual(status, 0, buf.getvalue()[-3000:])
        self.assertIn("ALL MATCH", buf.getvalue())


class Harness(unittest.TestCase):
    def run_wrapper(self, *args, env=None):
        return subprocess.run([sys.executable, str(REPO / "experiment" / "run_batch.py"), *args], cwd=REPO,
                              capture_output=True, text=True, env=env)

    def test_plan_is_offline(self):
        env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
        p = self.run_wrapper("plan", "config.json", env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("freeze check   : OK", p.stdout)
        self.assertEqual(p.stdout.count("matches the rebuilt plan"), 2)

    def test_refuses_frozen_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = dict(CFG, main_out_dir=str(REPO / "data" / "run"), main_items=str(REPO / CFG["main_items"]),
                       batch_dir=str(REPO / CFG["batch_dir"]))
            p = Path(tmp) / "c.json"
            p.write_text(json.dumps(cfg))
            r = self.run_wrapper("fetch", str(p), "--half", "1")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("refusing", r.stderr + r.stdout)
        r = self.run_wrapper("build", "config.json", "--force")
        self.assertNotEqual(r.returncode, 0)

    def test_submit_uses_frozen_requests_with_mocked_api(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("rb", REPO / "experiment" / "run_batch.py")
        rb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rb)
        calls = []

        def fake_api(cfg, key, method, path, body=None, files=None, raw=False):
            calls.append((method, path, files["file"][1] if files else body))
            if path == "/files":
                return 200, {"id": "file-test"}
            return 200, {"id": "batch_test", "status": "validating"}
        with tempfile.TemporaryDirectory(dir=REPO) as tmp:   # ae.batch records request paths relative to the config
            rel = lambda p: os.path.relpath(p, tmp)
            cfg = dict(CFG, main_out_dir="out", main_items=rel(REPO / CFG["main_items"]),
                       batch_dir=rel(REPO / CFG["batch_dir"]))
            cp = Path(tmp) / "c.json"
            cp.write_text(json.dumps(cfg))
            with mock.patch.object(sys, "argv", ["run_batch.py", "submit", str(cp), "--half", "1"]), \
                    mock.patch.dict(os.environ, {"OPENAI_API_KEY": "test-not-a-key"}), \
                    mock.patch.object(rb.batch, "api", side_effect=fake_api), \
                    contextlib.redirect_stdout(io.StringIO()):
                rb.main()
            state = json.loads((Path(tmp) / "out" / "batches.json").read_text())
        self.assertEqual([c[:2] for c in calls], [("POST", "/files"), ("POST", "/batches")])
        self.assertEqual(calls[0][2], (REPO / "data" / "batch" / "main_half1.jsonl").read_bytes())
        self.assertEqual(calls[1][2]["endpoint"], "/v1/responses")
        self.assertEqual(state["halves"]["1"]["batch"]["id"], "batch_test")


if __name__ == "__main__":
    unittest.main()
