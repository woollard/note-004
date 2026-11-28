# Looks Hard, Isn't — main-run report
### Reasoning-Token Allocation Under Relevant and Irrelevant Complexity in GPT-6 Astra

Measure: usage.output_tokens_details.reasoning_tokens (reported reasoning tokens; not total compute).

Halves analysed: [1, 2]; calls OK 192/192; errors 0; items in primary sample 24.

## Reported reasoning tokens by condition

| condition | mean of item means [95% CI] | median of calls |
|---|---|---|
| SIMPLE | 255.5 [241.8, 270.8] | 248.0 |
| LEN | 229.8 [218.5, 242.7] | 224.0 |
| IRREL | 233.8 [223.1, 244.7] | 234.5 |
| REL | 799.9 [759.5, 842.5] | 772.5 |

## Estimates (two-stage bootstrap 95% CIs)

| quantity | estimate | 95% CI |
|---|---|---|
| Manipulation check: R̄_REL − R̄_SIMPLE (tokens) | 544.4 | [501.7, 589.9] |
| S numerator: R̄_IRREL − R̄_SIMPLE (tokens) | -21.8 | [-36.4, -7.7] |
| **Primary: S = (R̄_IRREL − R̄_SIMPLE) / (R̄_REL − R̄_SIMPLE)** | -0.040 | [-0.068, -0.014] |
| ΔR_length = R̄_LEN − R̄_SIMPLE (tokens, A2) | -25.8 | [-40.3, -11.2] |
| ΔR_structure = R̄_IRREL − R̄_LEN (tokens, A2) | 4.0 | [-7.9, 15.4] |

## Sensitivity

```
{
  "S_geometric": -0.03802114174111989,
  "S_correct_only": {
    "S": -0.03999387653565,
    "n_items": 24
  },
  "S_replicate_1": {
    "S": -0.04151709068206652,
    "n_items": 24
  },
  "S_replicate_2": {
    "S": -0.03852797596695456,
    "n_items": 24
  }
}
```

## Variance components (raw R)

```
{
  "variance": {
    "replicate": 2503.1770833333335,
    "item_x_condition": 1324.1951237922701,
    "item": 361.0689160628019
  },
  "share": {
    "replicate": 0.5976393148933217,
    "item_x_condition": 0.31615464676372024,
    "item": 0.08620603834295802
  },
  "replicates": 2,
  "within_cell_cv_by_condition": {
    "SIMPLE": 0.10078516502769462,
    "LEN": 0.09347785929739584,
    "IRREL": 0.060556620729623374,
    "REL": 0.0923571301253885
  }
}
```

## Controls

```
{
  "classes_by_condition": {
    "SIMPLE": {
      "correct": 48
    },
    "LEN": {
      "correct": 47,
      "parse_fail": 1
    },
    "IRREL": {
      "correct": 48
    },
    "REL": {
      "correct": 48
    }
  },
  "accuracy_by_condition": {
    "SIMPLE": 1.0,
    "LEN": 0.9791666666666666,
    "IRREL": 1.0,
    "REL": 1.0
  },
  "truncated_by_condition": {
    "SIMPLE": 0,
    "LEN": 0,
    "IRREL": 0,
    "REL": 0
  },
  "truncation_flag_gt_2pct": false,
  "parse_failures": 1,
  "answer_not_on_last_line": 0,
  "visible_tokens_mean": {
    "SIMPLE": 150.9375,
    "LEN": 153.70833333333334,
    "IRREL": 174.85416666666666,
    "REL": 202.95833333333334
  },
  "input_tokens_median": {
    "SIMPLE": 72.0,
    "LEN": 142.0,
    "IRREL": 144.0,
    "REL": 144.0
  },
  "models_seen": [
    "gpt-6-astra"
  ],
  "echo_effort_seen": [
    "medium"
  ],
  "cached_tokens_total": 0
}
```

Actual cost at Batch rates: $2.7622
