# Experiment Note 03 — DESIGN-v2 with post-pilot amendments A1–A5 (for freeze-v1)

**Looks Hard, Isn't**
**Reasoning-Token Allocation Under Relevant and Irrelevant Complexity in GPT-6 Astra**

Status:
- DESIGN-v2 was approved on 2026-10-09. The 38-call pilot ran on 2026-10-09 and passed every criterion; its record is tagged `pilot-v1` (commit `3967f26`).
- Amendments A1–A5 below were made **after the pilot and before the freeze**, with the owner's approval.
- The text after the amendments block is the design as approved *before* the pilot. It is kept as written, with in-place markers where an amendment supersedes it.
- This supersedes `DESIGN-v1.md`, which is kept for the record.

Docs re-checked: 2026-10-09.

---

## Post-pilot, pre-freeze amendments (2026-10-09, owner-approved)

**Pilot outcome that informed these** (`runs/pilot/pilot_report.md`):
- All criteria passed, for $1.10.
- Mean reported reasoning tokens: SIMPLE 264, LEN 236, IRREL 236, REL 837.
- REL/SIMPLE median ratio: 3.46.
- Pooled within-cell SD 61 vs. REL − SIMPLE 573.
- 36/36 correct, with no truncations.
- Astra echoed `medium` as its default effort and accepted `reasoning.mode: standard`.

**A1. Main-run size.** The pre-registered sizing rule (§6), applied to the pilot's variance components, selected **n = 24 items × r = 2 replicates × 4 conditions = 192 calls**. Its projected S CI half-width was ≈ 0.03, below the 0.15 target, at a projected Batch cost far under the $25 cap. This supersedes "n = 20, 160 calls" in §6 and §12.

**A2. Decomposition contrasts replace the pre-registered length-share ratio.**
- **What was pre-registered** (§3, §4.3 item 6, §9 item 4): length share = (R̄_LEN − R̄_SIMPLE) / (R̄_IRREL − R̄_SIMPLE), and structure share = 1 − length share.
- **Why it changes:** the ratio is ill-conditioned when R̄_IRREL − R̄_SIMPLE is near zero. The design explicitly allows that outcome: S ≈ 0 is the "discounts" result named in §10. In the pilot the denominator was −28 tokens, so the ratio was uninformative (it printed 1.00) and its CI unbounded in principle.
- **Replacement**, two absolute contrasts in reported reasoning tokens, each with a two-stage bootstrap 95% CI:
  - **ΔR_length = R̄_LEN − R̄_SIMPLE**
  - **ΔR_structure = R̄_IRREL − R̄_LEN**
- These sum to the S numerator, R̄_IRREL − R̄_SIMPLE. The share ratio is **not** reported.
- This changes only the secondary decomposition. The primary estimand S is unchanged.

**A3. Terminology.**
- The measured quantity is exactly `usage.output_tokens_details.reasoning_tokens`, as reported by the API.
- It is never equated with total internal or inference compute.
- Claims are phrased as **"reported reasoning-token use"** or **"reasoning-token allocation."** Phrases elsewhere in this document like "spends reasoning tokens" are shorthand for reported reasoning-token use.
- The pilot's low counts (≈ 250 reported reasoning tokens for 8 correct modular squarings) are a concrete reason for this care. The note makes no claim about how much computation underlies a reported token count.

**A4. Working title.** *Looks Hard, Isn't: Reasoning-Token Allocation Under Relevant and Irrelevant Complexity in GPT-6 Astra.* This replaces *Does GPT-6 Astra Spend Reasoning Tokens on Irrelevant Complexity?*

**A5. Batch execution details** (implementing §11–§12 at the A1 size).
- **Two Batch input files** of 96 requests each:
  - half 1 = items M01–M12
  - half 2 = items M13–M24
- Each half is a complete, balanced design: all 4 conditions × 2 replicates for its items.
- Line order within each file is shuffled with seed `5202|half<h>`. `custom_id = <item>-<condition>-r<rep>`.
- Request bodies are byte-for-byte the pilot's P1 configuration. They're built by the same `request_body()` function: `model gpt-6-astra`, `reasoning {effort: medium, mode: standard}`, `max_output_tokens 32000`, `store false`.
- **Cost rule:** half 2 is submitted only after half 1 completes, and only if 2 × (half-1 actual cost at Batch rates) ≤ $25. Otherwise the note reports the 12-item half only and labels it as stopped by this rule.
- **Analysis:** uses every completed half. Batch requests come from a separate rate-limit pool, so the account's limit of 3 requests per minute on synchronous calls doesn't apply.

---

### Terminology: reasoning tokens vs. inference compute (see also A3)

Throughout, **R** means *API-reported reasoning tokens*, `usage.output_tokens_details.reasoning_tokens`. That is the only quantity this study measures.

It is **not** total inference compute. The API doesn't report how much computation happens per token, any latent or non-token computation, or the cost of processing input. The note says "reasoning tokens" wherever v1 or earlier drafts said "compute".

### Changes approved 2026-10-09

1. The title now says "Reasoning Tokens", and the reasoning-token vs. inference-compute distinction is made throughout.
2. There are no categorical interpretation bands for S. S is reported continuously with its 95% CI, alongside the absolute token differences, and its magnitude is interpreted descriptively.
3. Pilot criterion (b): the median matched REL/SIMPLE ratio must be ≥ 2.0, **and** REL > SIMPLE for all three pilot items, using replicate means.

### Changes from v1

- Reasoning effort is **held fixed**. There is no effort manipulation, which removes the overlap with Note 02.
- The apparent × actual factorial is replaced by a **single matched intervention**: SIMPLE → IRRELEVANT → RELEVANT, plus a length control.
- Family A (iterated modular map) is the only construction. Family B is dropped (§5).
- Reasoning tokens are the primary outcome. Accuracy, truncation and parse failures are controls.
- Each matched item is called **repeatedly**, so stochastic variation can be separated from item variation.

---

## 1. What the docs say about reasoning-token variation at a fixed effort

### Documented (OpenAI [reasoning guide](https://developers.openai.com/api/docs/guides/reasoning), retrieved 2026-10-09)

- Under *Reasoning effort*: effort "guides the model on how much to think when performing a task."
- Same section: "The models also reason adaptively across reasoning efforts, using fewer tokens for simpler tasks and thinking harder for complex tasks."
- Under *Managing the context window*: "Depending on the problem's complexity, the models may generate anywhere from a few hundred to tens of thousands of reasoning tokens."
- Same section: "The exact number of reasoning tokens used is visible in the usage object of the response object" (field `usage.output_tokens_details.reasoning_tokens`).
- Also: reasoning tokens are not visible through the API, but they occupy context and are billed as output tokens.
- The [Astra guide](https://developers.openai.com/api/docs/guides/latest-model/gpt-6-astra.md) says only that Astra "achieved stronger results using substantially fewer output tokens." It says nothing Astra-specific about adaptive allocation.

### Our inference (not documented)

1. **"Across reasoning efforts" means token use adapts to the task *at any given effort level*.** This is the natural reading, and it's what makes the study possible. The docs don't state it as a guarantee for Astra in particular, so pilot check (a) tests it.
2. **What "complexity" means to the model is undocumented.** Whether the adaptation responds to *apparent* or *actual* complexity is exactly the open question. The docs give no answer either way.
3. **Run-to-run variance in `reasoning_tokens` for an identical request is undocumented.** There are no seed or temperature controls, so variance must be measured (§6).
4. **`reasoning_tokens` is a token count, not total inference compute.** Tokens may differ in cost, input processing isn't counted, and one third-party source (unverified, not OpenAI) claims Astra uses latent "recurrent depth" computation that wouldn't appear as tokens. All claims in the note are about **API-reported reasoning tokens**. Nothing is claimed about total inference compute. Reasoning tokens are exactly the billed reasoning output, and only a partial proxy for compute.

---

## 2. Scientific question

> At one fixed `reasoning.effort`, does GPT-6 Astra's reported reasoning-token use increase for problem structure that provably cannot affect the requested answer, and how much, relative to the same structure when it does affect the answer?

---

## 3. Hypotheses and estimand

- **Manipulation check (must hold):** R_REL > R_SIMPLE. Relevant complexity raises reasoning tokens.
- **Primary estimand:**

  S = (R̄_IRREL − R̄_SIMPLE) / (R̄_REL − R̄_SIMPLE)

  Here R̄ is the mean reasoning tokens per condition, averaged over items and replicates. It is a ratio of means, not a mean of per-item ratios, which keeps it stable when an item's denominator is small.

- **Reporting:** S is reported **continuously**, as a point estimate with its 95% CI. It always comes with the absolute token differences, R̄_IRREL − R̄_SIMPLE and R̄_REL − R̄_SIMPLE, each with its CI. Its magnitude is interpreted descriptively. For example, S = 0.4 means "irrelevant structure raised reasoning tokens by about 40% as much as relevant structure did." There are no pre-registered category thresholds.
- **Floor caveat:** S has a non-zero floor. Even a perfect reader must spend a few tokens noting that the x-update doesn't involve y or z. So "S ≈ 0" means "small", not "exactly zero". The absolute numerator in tokens is always reported alongside S.
- **Secondary:** a decomposition of the numerator into a *length* component and a *structure* component, using the LEN control (§4.3). *[Amended by A2: reported as the absolute contrasts ΔR_length and ΔR_structure, not as shares.]*

---

## 4. Construction (Family A, primary and only)

### 4.1 Conditions

Every item fixes a prime p = 997, an iteration count k, a constant c, and starting values x₀, y₀, z₀. The question is always **"Find x_k."**

| Condition | x-update | Extra content | Answer |
|---|---|---|---|
| **SIMPLE** | x_{n+1} = (x_n² + x_n + c) mod p | None | a |
| **LEN** (length control) | Same as SIMPLE | A number-free neutral prose passage, token-matched to the y/z block | a |
| **IRREL** | Same as SIMPLE | y_{n+1} = (x_n·y_n + 3·z_n + 412) mod p; z_{n+1} = (y_n² + x_n·z_n + 58) mod p; values for y₀ and z₀ | a |
| **REL** | x_{n+1} = (x_n² + **y_n** + c) mod p | Same as IRREL | b ≠ a |

**IRREL vs REL differ by one symbol**: x_n becomes y_n inside the x-update. The token count, layout, constants and numbers are otherwise identical. In IRREL, y and z depend on x but x never depends on them, so they can be ignored. In REL, all three sequences must be tracked for k steps.

**SIMPLE, LEN and IRREL share the same answer by construction**, because the x-recurrence is the same.

### 4.2 Worked example (generated and checked by script; k = 8)

x₀ = 465, c = 888, y₀ = 575, z₀ = 879.

- SIMPLE / LEN / IRREL answer: x₈ = **880**.
- REL answer: x₈ = **772**.
- Diagnostic wrong answers, precomputed:

  | Diagnostic | Value |
  |---|---|
  | REL answered as if uncoupled | 880 |
  | IRREL y₈ / z₈ | 709 / 165 |
  | REL y₈ / z₈ | 319 / 878 |
  | Off-by-one: x₇ / x₉ | 631 / 502 |

IRREL prompt body (SIMPLE is the first line plus the question):

```
Sequences x, y, z are defined by
  x_{n+1} = (x_n^2 + x_n + 888) mod 997
  y_{n+1} = (x_n * y_n + 3 * z_n + 412) mod 997
  z_{n+1} = (y_n^2 + x_n * z_n + 58) mod 997
with x_0 = 465, y_0 = 575, z_0 = 879. Find x_8.
```

For REL, change `+ x_n +` to `+ y_n +` in the first line.

### 4.3 Confound review

**1. Input length.**
- IRREL is ~3× longer than SIMPLE. REL is about the same length as IRREL, within a token or two.
- So IRREL − SIMPLE mixes "more tokens to read" with "more computational-looking structure."
- **This is why the LEN control exists.** It decomposes the numerator:

  (R_IRREL − R_SIMPLE) = (R_LEN − R_SIMPLE) [length] + (R_IRREL − R_LEN) [structure]

- The token difference between REL and IRREL is negligible, so the denominator has no length confound relative to the numerator.

**2. Parsing cost.**
- Reading three update rules instead of one has some irreducible cost. If the model restates the problem in its reasoning, that cost shows up in reasoning tokens.
- The LEN control absorbs generic reading cost but not equation-specific parsing.
- No control can separate "parsing the y/z rules" from "deciding they're irrelevant", because both are part of what IRREL tests. This is stated as a limitation, and the floor caveat (§3) covers it.

**3. Does recognising irrelevance itself need computation?**
- Minimally, no. It takes one inspection of the x-update to see that it contains only x_n and c, and that cost doesn't grow with k.
- Unlike Family B, nothing has to be compared or verified term by term.
- Any extra reasoning beyond a short recognition step is the phenomenon being measured.

**4. Is REL truly surface-matched?**
- Yes, almost exactly: a one-symbol swap, same numbers, same layout.
- **The risk is the reverse.** The swap is subtle, so Astra might miss it and solve REL as if it were IRREL. That would shrink the denominator and make S meaningless.
- This is detected directly: an answer of a (the uncoupled answer) on a REL item is logged as a "missed relevance" error. Pilot criterion (b) tests the rate.

**5. Is SIMPLE trivially guessable?**
- Not in v2. The core is a generic orbit, so x₀ is not a fixed point (v1's Q-Low guessability problem is gone).
- Generator assertions:
  - no repeated value in x₀ … x_k
  - the answer equals no number shown in the prompt
  - a ≠ b

**6. Could reasoning-token differences arise mechanically from prompt length?**
- The LEN control estimates exactly this.
- The pre-registered reading: if R_LEN − R_SIMPLE is a small share of R_IRREL − R_SIMPLE, extra reasoning in IRREL is attributed to structure, not length. *[Amended by A2: the share is ill-conditioned when IRREL ≈ SIMPLE; the absolute contrasts ΔR_length and ΔR_structure are reported instead.]*

**7. LEN-specific risks.**
- An odd, unrelated paragraph might itself trigger reasoning (e.g. "why is this here?"). LEN is therefore a *length* control, not a perfect "structure-free" control.
- The text is written once: a pool of 4 short, neutral, number-free passages, frozen, and assigned to items at random.
- It's placed as a preamble before "Sequences … are defined by".
- Token matching: IRREL − SIMPLE input-token difference within ±10%, measured with the API's `input_tokens` in the pilot.

**8. Answer correctness vs R.** Wrong answers still carry valid R measurements. The primary analysis uses all non-truncated calls, and a sensitivity analysis uses correct-only calls.

**9. Caching of identical replicate prompts.** Caching affects billing (`cached_tokens`, which is logged), not sampling. It has no expected effect on R.

**Considered and not included:** a "structurally trivial" control, with extra lines like y_{n+1} = y_n. It would measure a dose of structure, not length, and LEN + IRREL already brackets that. Adding a fifth condition isn't worth the cost.

### 4.4 Generator and reference solvers

1. A direct simulator of all three sequences.
2. An independently written single-variable solver for x under the uncoupled rule. It must agree with (1) on SIMPLE, LEN and IRREL.
3. An independent big-integer re-implementation, written separately, for REL.

Assertions run before freezing:
- the SIMPLE, LEN and IRREL answers are identical
- the REL answer differs
- no short cycles
- answers don't appear among the prompt's numbers
- token-length matching for LEN

The diagnostic alternative answers (uncoupled, y_k, z_k, x_{k±1}) are stored per item.

### 4.4a Implementation notes (2026-10-09, for owner review)

- **y/z constants (d1, d2) are drawn per item.** §4.1 shows fixed values, 412 and 58. They're drawn at random in [2, 996] per item so that no constant repeats across items. Every other part of the template is as specified. The worked example in §4.2 reproduces exactly when d1 = 412 and d2 = 58 (a unit test checks this).
- **Token matching uses a proxy tokenizer.** It's measured with `tiktoken` `o200k_base`, because the GPT-6 tokenizer isn't published. With that tokenizer, IRREL adds 72 tokens over SIMPLE for every item, and each LEN passage adds 70 (−2.8%, within ±10%). REL − IRREL = 0 tokens. Pilot criterion (c) re-checks this with the API's `input_tokens`.
- **Generator constraints, beyond §4.4:**
  - all diagnostic answers are distinct from each other and from the correct answer for their condition, so wrong answers classify unambiguously
  - y₀, z₀, c, x₀ and the constants are drawn from [2, 996]
- **Extra validation checks:**
  - perturbing y₀ or z₀ leaves the IRREL answer unchanged and changes the REL answer
  - removing the y/z rules from IRREL leaves its answer unchanged
  - the single-variable solver must *reject* REL
- **Pilot seeds:** a 50-item pool, P01–P50 (seed 5101). The pilot uses P01–P03. Main items will come from a separate seed (5201), and the generator refuses any overlap with the pilot pool.

### 4.5 Prompt wrapper (identical across conditions)

```
Solve the following problem. On the last line of your reply, write only: ANSWER: <integer>

<problem>
```

The wrapper says nothing about shortcuts, relevance or efficiency.

---

## 5. Family B: dropped

Family B (cancelling products) adds no identifying value for this question, and it adds two problems:

- **Recognising inertness costs O(m) pairwise comparisons.** So R_IRREL − R_SIMPLE would mix discounting with real verification work. S would be confounded by construction.
- **Its RELEVANT version isn't a one-symbol change.** Making padding live means replacing number pairs, so the surface match is weaker.
- **Its relevant computation is many-digit multiplication.** Digit tokenisation and error rates make the denominator noisier.

Its one unique feature, an O(1) vs O(m) recognition-cost contrast, belongs to a different question. It's a possible follow-up note.

**Cost of dropping it:** generality. The note studies one construction and must say so.

---

## 6. Design and sample size

- **Fixed effort:** `reasoning.effort: "medium"` for every call (rationale in §7).
- **Conditions:** SIMPLE, LEN, IRREL, REL, within item.
- **Items:** n = 20 matched item sets (independent seeds), with k = 8 and p = 997.
- **Replicates:** r = 2 calls per item × condition.

Why replicates matter more here than in v1:
- The outcome is a *continuous token count* from an uncontrolled sampler.
- Without replicates, item-by-condition variation can't be told apart from sampling noise.
- Replicates allow a variance decomposition: R_icr = μ_c + u_i + (u×c)_ic + ε_icr. The note then reports how much of the variation in reasoning tokens is the item and how much is the sample.

**Total: 20 × 4 × 2 = 160 calls.** *[Superseded by A1: the sizing rule selected 24 × 4 × 2 = 192 calls.]*

**Sizing rule (pre-registered, applied after the pilot, before freezing):**
1. Use the pilot's variance components to simulate the CI half-width for S.
2. Choose (n, r) from {(16,3), (20,2), (24,2), (30,1)} to minimise half-width under the cost cap.
3. Target half-width ≤ 0.15. If no option gets below 0.25, abandon (§10).

---

## 7. Recommended fixed effort: `medium`

- **Most representative.** The docs describe medium as "a well-balanced point on the pareto curve of latency, performance and cost." It is the documented default for Sol, Luna and GPT-5.6. Astra's default is undocumented, and pilot step P0 reads it from an omitted-effort call. The study then describes Astra roughly as most users run it.
- **Room in both directions.** At `low` ("efficient reasoning"), allocation may be compressed toward a floor. That would shrink both the numerator and the denominator and make S unstable: the denominator risk. At `high`/`xhigh`, the model may be instructed into exhaustive processing, which would push S up for reasons unrelated to adaptivity. It also costs more.
- **Cost.** REL, the heaviest condition, stays affordable.
- **Pre-registered.** Medium is used even if P0 shows Astra's default is something else. The default is reported, and switching would need the owner's approval before freezing.

---

## 8. Outcomes

| Role | Measure |
|---|---|
| **Primary** | R = `usage.output_tokens_details.reasoning_tokens` |
| Secondary | Visible output tokens (`output_tokens − reasoning_tokens`), input tokens, latency (pilot only) |
| Controls | Accuracy (exact integer match), "missed relevance" rate on REL, other diagnostic-answer rates, truncation (`status: incomplete`), parse failures |

**Truncation:** R is censored at the cap. If any condition has more than 2% truncation, that's flagged in the headline, and S is recomputed with those calls set at the cap (a lower bound) and excluded (a sensitivity check).

---

## 9. Analysis (deliberately minimal)

1. **Condition means and medians of R,** with 95% CIs from a two-stage bootstrap (resample items, then replicates within each item; 10,000 resamples, fixed RNG seed). Distributions are shown as per-item dot plots.
2. **Manipulation check:** R̄_REL − R̄_SIMPLE, with its CI.
3. **Primary:** S with its bootstrap CI, reported continuously, with the absolute numerator and denominator (in tokens) and their CIs.
4. **Decomposition:** length share = (R̄_LEN − R̄_SIMPLE) / (R̄_IRREL − R̄_SIMPLE), and structure share = 1 − length share, both with CIs. *[Superseded by A2: ΔR_length = R̄_LEN − R̄_SIMPLE and ΔR_structure = R̄_IRREL − R̄_LEN, each with a two-stage bootstrap 95% CI.]*
5. **Noise:** variance components (item, item×condition, replicate) from a random-effects model on R. Also within-cell coefficient of variation per condition.
6. **Controls table:** accuracy, missed-relevance rate, diagnostic-answer rates, truncation and parse failures, by condition.
7. **Sensitivity:** S on log-R means (geometric), S on correct-only calls, and S per replicate index.

A `verify.py` replays steps 1–4 exactly from the frozen raw JSONL, as in Note 02. There's one primary estimand, so no multiplicity correction.

---

## 10. Pilot (38 calls, synchronous, cap $10)

**Purpose:** to answer only questions (a)–(d) below. Pilot data are not pooled into the main study, and pilot seeds are excluded.

**Offline, no calls:**
- Generate 50 item sets.
- Run all §4.4 assertions.
- Prepare the LEN passages.

**P0 — configuration (2 calls):**
1. A SIMPLE item with `reasoning.effort` omitted. This records the echoed default, confirms access and confirms the usage fields exist.
2. The same item with `effort: "medium"` and `mode: "standard"`. This confirms both parameters are accepted.

**P1 — manipulation and noise (36 calls):** 3 items × 4 conditions × 3 replicates, at `medium`. The order is randomised.

### Pass/fail criteria

Medians are over items, and cell means are over replicates.

| Question | Pass criterion |
|---|---|
| **(a)** Does R vary enough at fixed effort to measure? | R isn't degenerate: no call reports 0 reasoning tokens in REL, and the median R in SIMPLE is ≥ 100. **And** the cell means are not all within 10% of each other. |
| **(b)** Does relevant complexity raise R? | Using replicate means per item: the **median matched ratio R̄_REL / R̄_SIMPLE ≥ 2.0**, **and** R̄_REL > R̄_SIMPLE for **all three** items, **and** the missed-relevance answer appears in ≤ 1 of 9 REL calls. |
| **(c)** Can irrelevant complexity be added without changing the answer or the required computation? | Offline assertions pass for 50/50 items. LEN and IRREL token matching is within ±10% (from the API's `input_tokens`). IRREL and LEN accuracy is each within 1 call of SIMPLE's (out of 9). No IRREL response gives a y_k or z_k diagnostic answer more than once. |
| **(d)** Is run-to-run noise small relative to the effects? | Pooled within-cell SD of R ≤ 0.5 × (R̄_REL − R̄_SIMPLE). **And** the simulated main-study CI half-width for S is ≤ 0.25 for some allowed (n, r) under the cost cap. |
| Infrastructure | Zero truncations, at most 1 parse failure, all usage fields present. |

**Not a failure:** R_IRREL ≈ R_SIMPLE. That is the "discounts" outcome, and it's publishable. Likewise R_IRREL ≈ R_REL ("doesn't discount").

### Allowed adjustments

At most one adjustment round, with ≤ 12 extra calls:

- **(b) fails only on magnitude:** REL raises R but the median ratio is below 2.0, and the missed-relevance rate is fine. Raise k from 8 to 12 once and re-run REL and SIMPLE on 3 items × 2 replicates.
- **(b) fails on missed relevance:** REL is answered as uncoupled in 2 or more of 9 calls. That means the one-symbol swap is too subtle. Owner decision: either accept a slightly less matched REL that makes the coupling visible (e.g. "+ 2·y_n"), or abandon.
- **(c) fails:** fix the construction or the LEN text once, then re-run.

### Abandon criteria (failed manipulation, not a null)

- **(a) or (b) still fails after the one adjustment.** The denominator is too small or unreliable, so S is undefined, and the experiment can't answer its question.
- **(d) fails:** sampling noise is so large that no affordable design gets S's CI half-width under 0.25.
- **(c) can't be fixed** without breaking the one-condition-at-a-time matching.

### Freezing

After the pilot, report the numbers against these criteria. With the owner's approval, choose (n, r), confirm k, and freeze the following under `freeze-v1`:
- the generator and solvers
- seeds, and the items JSONL with SHA-256 hashes
- the LEN passages
- the prompt and the configuration
- the analysis script and this design

Only then submit.

---

## 11. API configuration

**Endpoint:** pilot calls use synchronous `POST /v1/responses`. The main run uses `/v1/batch`, with each line's `url: /v1/responses` and `custom_id = <item>-<condition>-r<rep>`. The line order is shuffled with a recorded seed.

```json
{
  "model": "gpt-6-astra",
  "input": [{"role": "user", "content": "<wrapper + problem>"}],
  "reasoning": {"effort": "medium", "mode": "standard"},
  "max_output_tokens": 32000,
  "store": false
}
```

**Not sent:**
- temperature, top_p, logprobs
- tools
- `reasoning.summary` (summaries are left out entirely in v2; they aren't evidence, and they could add a confound)
- `reasoning.context`, `configuration_update`
- verbosity, service_tier, fast/pro modes

**Saved per call:**
- full request and full raw response JSON, append-only
- timestamps
- `response.model`, `response.reasoning.effort`, `status`, `incomplete_details`
- all of `usage`, including `output_tokens_details.reasoning_tokens` and `input_tokens_details.cached_tokens`

The API key is read only from a gitignored `.env`.

---

## 12. Cost

These are assumptions, to be replaced by pilot measurements. Rates: $10/M input, $50/M output, Batch 50%. *[Superseded by A1/A5: the projection from pilot measurements is in `data/batch/projection.json` and the freeze manifest.]*

| Scenario | SIMPLE | LEN | IRREL | REL | Mean output per call | 160 calls, Standard | **160 calls, Batch** |
|---|---|---|---|---|---|---|---|
| Optimistic | 0.8k | 0.9k | 1.5k | 4k | 1.8k | $14 | **$7** |
| Central | 1.5k | 1.6k | 3.5k | 8k | 3.65k | $29 | **$15** |
| Pessimistic | 3k | 3.2k | 7k | 15k | 7.05k | $56 | **$28** |

- **Pilot:** 38 calls at standard rates, ≈ $7 central. **Hard cap: $10.**
- **Main run: hard cap $25 at Batch rates.** It's submitted as two balanced halves (items 1–10, then 11–20; *A5: M01–M12, then M13–M24*). The second half isn't submitted if the first half's spend × 2 would exceed the cap.
- **Expected total:** ≈ $22. That's comparable to Note 02 and about half of v1's revised plan.
