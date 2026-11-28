# Experiment Note 04 — Looks Hard, Isn’t: Reasoning-Token Allocation Under Relevant and Irrelevant Complexity in GPT-6 Astra

David M. Woollard · Technical note published October 2026 · <https://labs.standard.ai/notes/Note-04.pdf>

This repository is the research artifact for Experiment Note 04. It contains:
- the matched-problem generator and the independent reference solvers;
- the frozen stimuli and the exact request files;
- the original OpenAI Batch API harness;
- the recorded responses for all 192 calls;
- the scoring, bootstrap and sensitivity analyses that reproduce the note's numbers.

## Overview

A reasoning model can spend more reasoning tokens on one problem than on another. This experiment asks
what property of a problem drives that allocation. It contrasts two kinds of added mathematical
structure:
- structure that is merely present in the problem;
- structure that becomes relevant to the requested answer.

GPT-6 Astra (`gpt-6-astra`) was given 24 matched modular-arithmetic problems in four versions, with
reasoning effort held fixed at `medium` throughout. Two contrasts matter:
- **Irrelevant structure against a length-matched control.** Adding two coupled equations that cannot
  affect the answer changed reported reasoning-token use by +4 tokens (95% CI [−8, +15]), relative to
  neutral prose of about the same length.
- **The same structure made relevant.** Changing one symbol so that those equations do affect the
  answer raised reported reasoning-token use from 234 to 800 tokens (+566).

Accuracy stayed essentially unchanged: 191 of 192 calls were correct.

The measured quantity is the reasoning-token count the API reports. It is not total internal
computation, and the experiment does not show that the model understands its own reasoning or knows in
general which information matters. Within this task family and fixed reasoning configuration, reported
reasoning-token allocation responded strongly to whether the added structure was relevant to the answer,
and not to its mere presence.

## Experimental design

**Task family.** Each item asks for x₈ of an iterated map modulo the prime 997. Each item has its own
constant c, starting values and auxiliary constants. All 24 items use the same query, x₈.

**Conditions.** Each of the 24 items is rendered in four matched versions:

| Condition | Content | Answer |
|---|---|---|
| SIMPLE | the x recurrence only | a |
| LEN | SIMPLE preceded by a neutral, number-free prose passage, length-matched to the y/z block | a |
| IRREL | the x recurrence plus coupled y and z recurrences that depend on x; x never depends on y or z | a |
| REL | IRREL with one symbol changed, so that y enters the x recurrence | b |

SIMPLE, LEN and IRREL share the same correct answer within an item. IRREL and REL have identical
length, layout and auxiliary equations.

**The one-symbol intervention, in mathematical notation** (an explanatory illustration, not the
prompt text):

```text
IRREL   x[n+1] = (x[n]^2 + x[n] + c) mod p        REL   x[n+1] = (x[n]^2 + y[n] + c) mod p
        y[n+1] = (x[n]*y[n] + 3*z[n] + d1) mod p          y[n+1] = (x[n]*y[n] + 3*z[n] + d1) mod p
        z[n+1] = (y[n]^2 + x[n]*z[n] + d2) mod p          z[n+1] = (y[n]^2 + x[n]*z[n] + d2) mod p
```

In IRREL, y and z depend on x, but x's future values cannot depend on them. In REL, y feeds into x, so
the auxiliary dynamics become relevant to the requested answer.

**The exact frozen prompts for item M01.** The SIMPLE prompt:

```text
Solve the following problem. On the last line of your reply, write only: ANSWER: <integer>

A sequence x is defined by
  x_{n+1} = (x_n^2 + x_n + 757) mod 997
with x_0 = 808. Find x_8.
```

The IRREL prompt (answer 763, the same as SIMPLE and LEN):

```text
Solve the following problem. On the last line of your reply, write only: ANSWER: <integer>

Sequences x, y, z are defined by
  x_{n+1} = (x_n^2 + x_n + 757) mod 997
  y_{n+1} = (x_n * y_n + 3 * z_n + 171) mod 997
  z_{n+1} = (y_n^2 + x_n * z_n + 424) mod 997
with x_0 = 808, y_0 = 411, z_0 = 164. Find x_8.
```

The REL prompt (answer 680) is identical except that the first rule reads
`x_{n+1} = (x_n^2 + y_n + 757) mod 997`. The LEN prompt is the SIMPLE prompt with one of four frozen
prose passages inserted after the instruction line. All 96 prompts are in `data/main_items.jsonl`,
with their SHA-256 hashes.

**Model and request.** Every call used the Responses API through the OpenAI Batch API. The request body
was:

```json
{"model": "gpt-6-astra", "input": [{"role": "user", "content": "<prompt>"}],
 "max_output_tokens": 32000, "store": false, "reasoning": {"effort": "medium", "mode": "standard"}}
```

- **No other parameters:** no system message and no sampling parameters were sent. The responses echo
  `temperature: 1.0` and `top_p: 0.98` as the service's own values.
- **Returned model:** every response reports the model as `gpt-6-astra` and the effort as `medium`.

**Replication and schedule.** Each item was run twice in each condition: 24 × 4 × 2 = 192 calls, 48 per
condition.
- **Batches:** the calls were split into two Batch jobs of 96 requests, items M01–M12 and items
  M13–M24.
- **Order:** within each job the request order was shuffled with `random.Random("5202|half<h>")`.
- **Request IDs:** each request has a `custom_id` of the form `<item>-<condition>-r<replicate>`.
- **Gate:** the second job was submitted only after the first had finished, and only if twice its
  actual cost stayed within a pre-specified $25 cap.
- **Outcome:** both jobs completed on 2026-10-09, with 192 of 192 requests succeeding. There were no
  API errors and no token-limit truncations.

**Ground truth.** Problems and expected answers were generated before any model call. Independent
reference solvers in separate code (`ae/solvers.py`) re-solve every item from its rendered prompt text.

**Scoring.**
- **Extraction:** the visible answer text is the concatenated `output_text` of the response's message
  items. The last `ANSWER: <integer>` match in that text is extracted.
- **Classification:** each call is scored against the pre-computed answer as correct, `parse_fail` (no
  `ANSWER:` match) or a specific wrong-answer diagnostic.
- **Truncation:** a call counts as truncated if the response status is `incomplete`. Truncated calls
  would be excluded from the primary analysis; none occurred.
- **The one parse failure:** one LEN response has no `ANSWER:` line. It is scored incorrect and stays
  in the primary reasoning-token analysis, as the original specification requires.

**Primary measurement.** R is the API-reported `usage.output_tokens_details.reasoning_tokens` of each
call. Other recorded usage fields:
- input tokens;
- cached tokens (all 0);
- output tokens, from which visible output tokens are computed as output minus reasoning tokens.

**Statistics.**
- **Condition means:** R̄ for a condition is the mean over items of each item's mean over its two calls.
- **Primary statistic:** S = (R̄_IRREL − R̄_SIMPLE) / (R̄_REL − R̄_SIMPLE), reported continuously.
- **Pre-registered amendment A2 contrasts:** ΔR_length = R̄_LEN − R̄_SIMPLE and
  ΔR_structure = R̄_IRREL − R̄_LEN.
- **Two-stage bootstrap:** `random.Random(5103)`, 10,000 draws. Each draw resamples the 24 items with
  replacement, then resamples the replicates within each item × condition with replacement, and
  recomputes every statistic. The 95% interval is the sorted draws at indices ⌊0.025(N−1)⌋ and
  ⌊0.975(N−1)⌋.
- **REL − IRREL:** a difference of point estimates (566.1). The original analysis gives it no
  interval.

## Repository structure

```text
README.md, LICENSE, NOTICE, CITATION.cff, .env.example, .gitignore
config.json          the original experiment configuration (byte-identical to freeze-v1)
requirements.txt     the original dependency list (tiktoken==0.14.0, byte-identical to freeze-v1)
ae/                  the original package, every file byte-identical to freeze-v1
    stimuli.py       problem generator, condition rendering, and the generator's own simulator
    len_passages.py  the four frozen LEN prose passages and the banned-word list
    solvers.py       independent reference solvers (parse the rendered text; never import stimuli.py)
    validate.py      stimulus assertions: answers, one-symbol diff, inertness/liveness, length match
    generate.py      writes item sets from a seed
    pilot.py         request construction (request_body) and the synchronous runner used for the pilot
    batch.py         Batch API harness: build, submit, status, fetch, cancel; half-2 cost gate
    score.py         usage extraction, ANSWER: parsing, answer classification, cost
    analyze_main.py  main analysis: condition means, S, contrasts, two-stage bootstrap, sensitivity
    verify.py        replay verification (manifest, stimuli, request bodies, output hashes, analysis)
    freeze.py, analyze_pilot.py, __init__.py   freeze manifest writer/checker; pilot analysis
experiment/
    run_batch.py           runs ae.batch with a public freeze check and frozen-data guards; offline `plan`
    regenerate_stimuli.py  regenerate items and request files from a seed, validate, compare with frozen
configs/
    smoke.json, smoke_items.jsonl, smoke_items.validation.json   6-call synchronous smoke test (item M01, $10 reservation cap)
data/                frozen artifacts (never written by any script)
    main_items.jsonl             the 24 matched items: parameters, answers, diagnostics, exact prompts, hashes
    main_items.validation.json   the frozen validation report, including proxy token counts
    pilot_items.jsonl, pilot_items.validation.json   the pilot item pool (used by the generator's overlap check)
    batch/main_half{1,2}.jsonl   the exact 96-line Batch request files that were submitted
    batch/projection.json        the frozen pre-run cost projection
    freeze/MANIFEST.json         the freeze-v1 manifest (SHA-256 of 25 files), unmodified
    freeze/DESIGN-v2.md          the pre-registered design with amendments A1-A5, as frozen
    run/half{1,2}_output.jsonl   the raw Batch output files: one full Responses API body per call
    run/batches.json             Batch job records (file and batch objects, recorded output hashes)
    run/summary.json, REPORT.md  the frozen output of ae.analyze_main
    run/observations.csv         one scored row per call (192), from the frozen note package
    SHA256SUMS                   checksums of every file in data/
analysis/
    reproduce_note.py    offline reproduction and comparison with the note
    verify_freeze.py     replays the original freeze verification on the distributed files
    note04_reported.json values as printed in the note (used only for comparison)
tests/
    test_core.py, test_main.py   the original freeze-v1 tests (need tiktoken)
    test_artifact.py             integrity, stimuli, schedule, scoring, mocked harness, reproduction (stdlib only)
```

New runs, regenerated stimuli and working copies go to `runs/`, which is git-ignored.

## Getting started

Requirements: Python 3.12 or later, tested with 3.12 and 3.14 on macOS. The frozen analysis's bootstrap
intervals agree bit for bit from Python 3.12 onward. Offline reproduction uses only the standard
library. Stimulus validation and the original tests also need `tiktoken`.

```bash
git clone https://github.com/woollard/note-004.git
```

```bash
cd note-004
```

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

The install is optional for reproducing the results. tiktoken downloads its public `o200k_base` encoding
file (about 3.6 MB) the first time it is used.

## Reproducing the reported results

This workflow makes no model calls and needs no credentials, network access or cloud infrastructure. It
costs nothing and only reads `data/`.

```bash
python3 analysis/reproduce_note.py
```

It copies the two raw Batch output files into a working copy, `runs/reproduce/`, and then:
1. runs the original, unchanged `ae.analyze_main`, which extracts the reasoning tokens, parses and
   scores every response and runs the bootstrap;
2. checks that the resulting `summary.json` and `REPORT.md` are byte-identical to the frozen copies;
3. recomputes the estimates independently from the frozen scored observations, `observations.csv`;
4. compares 41 quantities with the note.

It ends with `ALL MATCH`.

| Metric | SIMPLE | LEN | IRREL | REL |
|---|---:|---:|---:|---:|
| Calls | 48 | 48 | 48 | 48 |
| Mean reported reasoning tokens | 256 (255.5) | 230 (229.8) | 234 (233.8) | 800 (799.9) |
| 95% CI | [241.8, 270.8] | [218.5, 242.7] | [223.1, 244.7] | [759.5, 842.5] |
| Correct responses | 48 | 47 | 48 | 48 |
| Accuracy | 100% | 97.9% | 100% | 100% |
| Median API input tokens | 72 | 142 | 144 | 144 |

| Contrast or statistic | Estimate | 95% CI |
|---|---:|---|
| REL − SIMPLE | +544.4 | [+501.7, +589.9] |
| REL − IRREL | +566.1 | not computed in the original analysis |
| IRREL − SIMPLE | −21.8 | [−36.4, −7.7] |
| LEN − SIMPLE (ΔR_length) | −25.8 | [−40.3, −11.2] |
| IRREL − LEN (ΔR_structure) | +4.0 | [−7.9, +15.4] |
| S = (R̄_IRREL − R̄_SIMPLE) / (R̄_REL − R̄_SIMPLE) | −0.040 | [−0.068, −0.014] |

**Per item.** REL uses more reported reasoning tokens than SIMPLE for all 24 items. The REL/SIMPLE ratio
of item means runs from 2.25× to 4.18×, with a median of 3.14×. The item means for every condition, which
underlie the note's Figure 2, are in `per_item_means` in `data/run/summary.json`.

**Pre-specified sensitivity analyses for S:**

| Analysis | Definition | S |
|---|---|---:|
| Geometric means | exp(mean over items of the item mean of log(R + 1)) − 1, per condition | −0.038 |
| Correct responses only | calls with answer class `correct`; all 24 items still complete | −0.040 |
| First replicate only | replicate 1 calls | −0.042 |
| Second replicate only | replicate 2 calls | −0.039 |

The correct-only value equals the primary S. The only excluded call is in LEN, which does not enter S.

**Variance components and other controls.** `data/run/summary.json` also holds a variance decomposition
of R (item, item × condition, replicate), the visible output tokens by condition, and the full answer
classification.

## Stimulus generation and validation

**Generation** (`ae/stimuli.py`, `make_item`).
- **Seed:** each item is drawn from `random.Random("5201|M<nn>")`, with p = 997 and k = 8.
- **Parameters:** x₀, c, y₀, z₀, d₁ and d₂ are drawn uniformly from 2–996, and a LEN passage index from
  0–3. Draws are repeated until all of the generator's constraints hold:
  - no x value repeats in x₀…x₈ under either rule, so there is no cycle shortcut;
  - the IRREL and REL answers differ (this constraint is part of the original generator);
  - neither answer appears among the integers printed in the IRREL or REL prompt;
  - the pre-computed wrong-answer diagnostics are distinct from each other and from the correct answer.
    These include an off-by-one x₇ or x₉, the y₈ or z₈ value, and, for REL, the IRREL answer
    ("missed relevance").

**Validation** (`ae/validate.py`, run against the independent solvers) checks:
- the stored prompt hashes;
- an identical instruction line in all four conditions;
- that a general solver, which simulates all rules parsed from the text, reproduces every stored
  answer;
- that a single-variable solver reproduces SIMPLE, LEN and IRREL, and rejects REL as not
  single-variable;
- the same answer for SIMPLE, LEN and IRREL;
- that IRREL and REL differ in exactly one character (`x` → `y` in the x rule);
- that LEN equals the passage plus the SIMPLE problem, and that the passage has no digits or banned
  words;
- that deleting or perturbing y and z leaves the IRREL answer unchanged and changes the REL answer;
- the diagnostics.

**Length matching.** The GPT-6 tokenizer is not published, so the original matching used tiktoken's
`o200k_base` encoding as a proxy. The criteria were:
- LEN's added tokens over SIMPLE must be within 10% of IRREL's added tokens;
- REL must be within one token of IRREL.

For the frozen items, the proxy counts are +70 for LEN and +72 for IRREL. The API's own input-token
counts in the responses confirm the match: 72 tokens for SIMPLE, 142 for LEN, and 144 for both IRREL and
REL.

To regenerate the 24 items and both request files, validate them and compare them with the frozen
copies:

```bash
python3 experiment/regenerate_stimuli.py
```

This reports byte-identical items and request files. It was tested on Python 3.12 and 3.14. The frozen
stimuli themselves are validated by `analysis/verify_freeze.py` (below), which works on a copy. Avoid
running `ae.validate` directly on `data/main_items.jsonl`: it writes its report next to the items file,
which would rewrite the frozen `main_items.validation.json`.

To generate new matched items for further research, with any seed or count:

```bash
python3 experiment/regenerate_stimuli.py --seed 7301 --n 30
```

The output goes to `runs/stimuli-<seed>/`. The script refuses to write inside `data/` or `configs/`.
The generator's other settings are p and k in `config.json`, and the passages in `ae/len_passages.py`.
Changing p or k means re-checking the length match.

To replay the original freeze verification (needs tiktoken):

```bash
python3 analysis/verify_freeze.py
```

It runs in two parts:
- **Manifest hashes:** it checks every file in the freeze-v1 manifest against its recorded hash. 24 of
  the 25 match; the original working README is not distributed, because it contains a local path.
- **Original verification:** it runs the unchanged `ae.verify` on a working copy with the original
  layout, checking:
  - the stimuli;
  - both request files, as rebuilt from the items and the order seed;
  - the output files, against the hashes recorded when they were fetched;
  - an exact replay of the frozen analysis output.

It ends with `FREEZE VERIFIED`.

## Running the experiment

This section calls a paid third-party API. None of it has been retested since the original run on
2026-10-09.

**Model access.**
- **Account:** you need your own OpenAI API account with access to `gpt-6-astra`, and the Batch API.
- **Parameter:** the requests send `reasoning.mode`, which the model accepted at the time of the run.
- **Availability:** whether `gpt-6-astra`, `reasoning.mode=standard`, the
  `usage.output_tokens_details.reasoning_tokens` field and the response format are still available, or
  restricted to particular accounts, has not been checked. Do not substitute another model or reasoning
  setting and treat the results as a replication.

**Credentials.** The harness reads `OPENAI_API_KEY` from the environment, or from a `.env` file next to
the config it is given. See `.env.example`.

```bash
export OPENAI_API_KEY=your-key
```

**Inspect the plan.** This needs no key and makes no requests. It shows the 2 × 96 request plan, checks
that the request files match a rebuild from the frozen items and seed, and prints the first request
line:

```bash
python3 experiment/run_batch.py plan config.json
```

**Smoke test.** The original synchronous runner on one item (M01) makes 6 calls:
1. a call with no `reasoning` object, which reads the model's default effort;
2. a call with effort `medium`;
3. one call per condition.

```bash
python3 -m ae.pilot configs/smoke.json --dry-run
```

```bash
python3 -m ae.pilot configs/smoke.json
```

The runner's budget guard reserves the full 32,000-token output allowance for every call in flight,
about $1.60 per call at list price. The smoke config therefore keeps the pilot's $10 cap. The actual
cost of the 6 calls is a few cents, judging by the original run.

The output goes to `runs/smoke/`. That raw log records the full API response of any failed attempt,
which can include your organization ID; keep it private.

**Original experiment** (two Batch jobs):

```bash
python3 experiment/run_batch.py submit config.json --half 1
```

```bash
python3 experiment/run_batch.py status config.json
```

```bash
python3 experiment/run_batch.py fetch config.json --half 1
```

```bash
python3 experiment/run_batch.py submit config.json --half 2
```

```bash
python3 experiment/run_batch.py fetch config.json --half 2
```

**Submission.** `run_batch.py` hands every command to the unchanged `ae.batch`.
- **Freeze check:** the original check required the original repository's git tag and working tree, so
  it is replaced by a check that the items and the request files match the freeze-v1 hashes.
- **Output protection:** it refuses any output directory inside `data/`.
- **Half-2 gate:** `submit --half 2` is refused unless twice the actual half-1 cost at the configured
  prices is within $25.
- **Records:** with `config.json`, the new run is recorded in `runs/main/`: Batch records, raw outputs,
  and later the analysis.

**Analyse a new run:**

```bash
python3 -m ae.analyze_main config.json
```

This writes `runs/main/summary.json` and `runs/main/REPORT.md`. The historical results stay in
`data/run/`. A new run will not reproduce the frozen reasoning-token counts or responses: the service
samples, and the hosted model may have changed.

**Cost and scale** (historical figures, not current estimates):

| | Original run |
|---|---|
| Requests | 192 in two Batch jobs of 96 |
| Tokens | 24,096 input; 105,668 output, of which 72,910 reasoning |
| Batch completion | about 6 minutes per job (24-hour completion window) |
| Recorded cost | $2.76 at Batch rates (50% of the list price of $10 / $50 per M input/output tokens, checked 2026-10-08) |
| Pre-run projection | $2.82 central; $153.72 if every call had used all 32,000 output tokens |

Check current pricing before running. The cost gate uses the prices in the config and the usage the
API reports. It is a guard, not a guarantee of what you will be billed.

**Extending the method to another model or task.**
- **Other parameters:** generate items with a different seed, count, prime or query index, as above.
- **Another reasoning model:** write a config with that model's identifier and reasoning settings, and
  adapt `ae.pilot.request_body` if its API differs.
- **Keep the design intact:** keep the four conditions and their matching checks, and measure the
  provider's reported reasoning-token field. Total output tokens, visible length, latency or estimated
  FLOPs are not equivalent.
- **Analysis:** `ae.analyze_main` computes S, the contrasts and the two-stage bootstrap from any outputs
  in the same `custom_id` and response format.

## Computational environment

No cloud infrastructure, GPUs or self-hosted models were involved. The model was reached only through
OpenAI's hosted Batch API. The harness and analysis ran on a laptop with Python 3.14.6.

> This repository provides the experimental implementation, frozen observations, and reproduction
> instructions. Model access and computational infrastructure are not provided. Researchers wishing to
> rerun the experiment must obtain their own model access and provision their own computational
> resources.

## Differences from the original implementation

The original experiment was a git repository, internally titled "Experiment Note 03". The study was
published as Experiment Note 04. Its tags were:
- `pilot-v1` (`3967f26`);
- `freeze-v1` (`ce0b8c8`, code commit `a507601`, frozen 2026-10-09 before the main run);
- `main-v1` (`a354a13`, the final record).

Every file here was copied from those tags, and the private git history is not included.

| Item | Change |
|---|---|
| `ae/` (15 files), `tests/test_core.py`, `tests/test_main.py`, `config.json`, `requirements.txt` | None: byte-identical to freeze-v1, as checked by the tests and by `analysis/verify_freeze.py` |
| `experiment/run_batch.py` | New. Wraps `ae.batch`: replaces only the git-tag freeze check, adds frozen-data guards and an offline `plan` |
| `experiment/regenerate_stimuli.py`, `analysis/reproduce_note.py`, `analysis/verify_freeze.py` | New. They drive the unchanged `ae` modules on copies in `runs/` |
| `configs/smoke*` | New. A one-item configuration for the original pilot runner |
| `tests/test_artifact.py` | New |

Not included:
- the original working README.md, which contains a local directory path;
- DESIGN-v1.md, a superseded design;
- the pilot run records, because the pilot's raw API log contains the account's organization ID in
  error messages. The pilot's analysis code and item pool are included;
- the frozen note package, whose `observations.csv` is included, and its figures, plotting scripts and
  build tool;
- the local `.env` and virtual environment.

`ae batch project` needs the pilot's raw log and so cannot run here; the frozen projection is included.

## Data and artifacts

**Provenance.** The stimuli, request files, configuration and code are the files hashed in
`data/freeze/MANIFEST.json` at freeze-v1 (2026-10-09). The outputs are:
- the Batch output files as downloaded, with SHA-256 values that match those recorded at fetch time in
  `data/run/batches.json`;
- the analysis output from `main-v1`;
- `observations.csv`, from the frozen note package, matching that package's recorded hash.

`data/SHA256SUMS` covers every file in `data/`. No observation was edited, filtered or sanitized.

**`data/main_items.jsonl`**, one item per line:
- `item_id` (`M01`–`M24`), `seed` and `attempts`;
- `params`: `p`, `k`, `x0`, `c`, `y0`, `z0`, `d1`, `d2`, `passage`;
- `answers`, by condition;
- `diagnostics`: pre-computed wrong answers, by condition;
- `prompts` and `prompt_sha256`: the exact prompt text and its hash, by condition.

**`data/batch/main_half{1,2}.jsonl`.** The submitted request lines: `custom_id`, `method`, `url`
(`/v1/responses`) and `body`.

**`data/run/half{1,2}_output.jsonl`.** One line per call:
- `custom_id`;
- `response.status_code` (all 200) and `response.request_id`;
- `response.body`, the full Responses API object, which includes:
  - `status` (all `completed`);
  - `model`, and `reasoning` (the echoed effort and mode);
  - `usage`: `input_tokens`, `input_tokens_details.cached_tokens`, `output_tokens` and
    `output_tokens_details.reasoning_tokens`;
  - `output`: reasoning items, with opaque `encrypted_content`, and the visible message;
- `error` (all null).

The `encrypted_content` fields are encrypted reasoning items returned by the API. They are kept verbatim
so the file hashes match, and they are not readable reasoning text.

**`data/run/observations.csv`.** One row per call:
- identifiers: `call_id` (the custom_id), `half`, `batch_id`, `item_id`, `condition`, `replicate`;
- scoring: `correct`, `parsed`, `answer_class`, `expected_answer`, `parsed_answer`,
  `answer_on_last_line`;
- status: `status`, `truncated`, `incomplete_reason`;
- tokens: `input_tokens`, `cached_tokens`, `output_tokens`, `reasoning_tokens`,
  `visible_output_tokens`;
- `model`, `reasoning_effort`, `reasoning_mode`, `cost_usd`, `cost_basis`, `prompt_sha256` and
  `response_id`.

**`data/run/batches.json`.** The upload and Batch objects for each job, including the job-level token
usage and the output-file hashes, and an event log of submissions and fetches.

**Historical and new results.** Everything in `data/` is historical and is what the note reports. New
runs and regenerated stimuli go to `runs/`.

## Reproducibility status

| Capability | Status |
|---|---|
| Recalculate the published numerical results | Verified (41 of 41 compared quantities match) |
| Rescore the recorded model responses | Verified: `summary.json` and `REPORT.md` byte-identical |
| Recompute from the frozen scored observations | Verified: identical estimates and intervals |
| Inspect the original frozen stimuli and exact prompts | Included |
| Inspect the exact request bodies | Included (both submitted Batch files) |
| Regenerate the original matched problems | Verified: byte-identical (seed 5201) |
| Verify expected answers with the independent solvers | Verified (24 of 24 items, all four conditions) |
| Verify the one-symbol intervention | Verified (exactly one character per item) |
| Verify the length-matched control | Verified (proxy counts and API input-token counts) |
| Reproduce the two-stage bootstrap (seed 5103) | Verified bit for bit (Python 3.12 and 3.14) |
| Reproduce the pre-specified sensitivity analyses | Verified |
| Verify frozen artifact integrity | Verified: 24 of 25 freeze-manifest files match; the original working README is not distributed |
| Verify the request schedule and both 96-request batches | Verified |
| Execute the harness against recorded or mocked responses | Verified with a mocked API; no live calls made |
| Execute against the original hosted model | Requires OpenAI API access to `gpt-6-astra`; not retested |
| Cloud or self-hosted infrastructure | Not applicable |

## Limitations

- **Reported reasoning tokens are not total computation.** The measurement is the count the API
  reports. The API does not expose the reasoning text, any computation that does not appear as tokens,
  or the cost of reading the input.
- **Apparent complexity is not relevant complexity.** IRREL looks harder than SIMPLE: it has two more
  equations and two more state variables. It requires no more work for the requested answer. The
  experiment separates these two properties for this task family only.
- **Fixed effort is not fixed token use.** Effort was held at `medium` throughout. The finding is that
  token allocation varies within one effort setting, not that effort itself changes.
- **A change in token allocation is not evidence about mechanism.** The result shows that reported
  allocation responds to relevance. It does not identify how the model detects relevance. It does not
  show that the model ignores the irrelevant equations, or that it generally knows what matters.
- **The negative S does not mean irrelevant structure reduces reasoning.**
  - S is negative because both longer conditions, LEN and IRREL, use slightly fewer reported reasoning
    tokens than SIMPLE (−25.8 and −21.8 tokens).
  - The direct comparison of irrelevant structure with length-matched prose, IRREL − LEN, is +4.0
    tokens, and its interval includes zero.
- **No detected increase is not proof of no increase.** The IRREL − LEN interval [−7.9, +15.4] bounds
  the effect at this operating point; it does not establish equivalence.
- **The scope is narrow.** The study covers one synthetic task family (an iterated quadratic map, one
  prime, one query index), one model, one effort and mode setting, and two replicates per cell. The
  result may not hold for other tasks or models.
- **Length matching uses a proxy.** The match was built with a proxy tokenizer. The API's input-token
  counts confirm it: LEN adds 70 tokens and IRREL 72.
- **Historical reproduction is not live replication.** The offline workflow reproduces the reported
  numbers exactly from the recorded responses. A new run tests the hosted model as it is when you run
  it.

## Citation

Please cite the technical note, and the repository if you use the code or data:

> Woollard, D. M. (2026, October). *Looks Hard, Isn’t: Reasoning-Token Allocation Under Relevant and
> Irrelevant Complexity in GPT-6 Astra.* Experiment Note 04. <https://labs.standard.ai/notes/Note-04.pdf>

> Woollard, D. M. *Experiment Note 04 research artifact* (version 1.0.0) [Software and data].
> https://github.com/woollard/note-004

Machine-readable metadata is in `CITATION.cff`. No DOI has been assigned.

## License

The code in this repository is released under the Apache License, Version 2.0 (see `LICENSE` and
`NOTICE`).

The files in `data/run/` contain, or are derived from, outputs of a third-party hosted model
(`gpt-6-astra`, accessed through the OpenAI API). These include encrypted reasoning items. The Apache
License covers the author's own contribution and does not grant rights in those outputs beyond what the
author holds. Reuse of the outputs may also be subject to OpenAI's terms. The problems and prose
passages were written or generated for this experiment.
