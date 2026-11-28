"""Extract usage and answers from raw Responses API bodies, and classify answers (DESIGN-v2 §8)."""
import re

ANSWER = re.compile(r"ANSWER:\s*[*`_]*\s*(-?\d+)")


def output_text(resp):
    parts = []
    for item in resp.get("output") or []:
        if item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") == "output_text":
                    parts.append(c.get("text", ""))
    return "".join(parts)


def usage_fields(resp):
    """None for a field means the API did not return it (an infrastructure failure, not a zero)."""
    u = resp.get("usage")
    if not isinstance(u, dict):
        return None
    out_d, in_d = u.get("output_tokens_details") or {}, u.get("input_tokens_details") or {}
    return {"input_tokens": u.get("input_tokens"), "cached_tokens": in_d.get("cached_tokens"),
            "output_tokens": u.get("output_tokens"), "reasoning_tokens": out_d.get("reasoning_tokens")}


def parse_answer(text):
    """The last 'ANSWER: <int>' anywhere in the visible text. Also reports whether it was on the last line."""
    hits = ANSWER.findall(text or "")
    if not hits:
        return None, False
    lines = [l for l in (text or "").strip().splitlines() if l.strip()]
    on_last = bool(lines) and bool(ANSWER.search(lines[-1]))
    return int(hits[-1]), on_last


def classify(item, cond, answer, truncated):
    if truncated:
        return "truncated"
    if answer is None:
        return "parse_fail"
    if answer == item["answers"][cond]:
        return "correct"
    for name, v in item["diagnostics"][cond].items():
        if answer == v:
            return name
    return "other_wrong"


def call_cost(usage, cfg, discount=1.0):
    if not usage:
        return 0.0
    inp, cached, out = usage.get("input_tokens") or 0, usage.get("cached_tokens") or 0, usage.get("output_tokens") or 0
    return discount * ((inp - cached) * cfg["price_input_per_token"] + cached * cfg["price_cached_input_per_token"]
                       + out * cfg["price_output_per_token"])
