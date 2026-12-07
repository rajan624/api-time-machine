"""Turns raw diffs into a short human report.

With GEMINI_API_KEY set: asks Gemini (free tier) for a plain-language explanation
with a migration note per breaking change. Without a key, or on any API error:
falls back to a rule-based summary, so the tool never depends on the LLM.
The verdict (breaking/safe/...) always comes from the rules in diffing.py, never
from the LLM: the LLM only explains.
"""
import json
import re
from collections import defaultdict

import httpx

from timemachine.config import get_settings

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_NUM = re.compile(r"/\d+(?=/|$|\?)")


def endpoint_key(method: str, path: str) -> str:
    """GET /products/42?x=1 -> GET /products/{id}"""
    return f"{method} {_NUM.sub('/{id}', path.split('?')[0])}"


def group_changes(items: list[dict]) -> dict:
    """items: [{method, path, changes}] ->
    {endpoint: {(kind, generic_path, severity): {"count": n, "samples": [(old, new), ...]}}}"""
    grouped: dict = defaultdict(dict)
    for it in items:
        ep = endpoint_key(it["method"], it["path"])
        for c in it["changes"]:
            key = (c["kind"], re.sub(r"\[\d+\]", "[*]", c["path"]), c["severity"])
            g = grouped[ep].setdefault(key, {"count": 0, "samples": []})
            g["count"] += 1
            g["samples"].append((c["old"], c["new"]))
    return grouped


def _median(xs):
    xs = sorted(x for x in xs if isinstance(x, (int, float)))
    return round(xs[len(xs) // 2], 1) if xs else None


def _describe(kind: str, path: str, samples: list) -> str:
    old, new = samples[0]
    if kind == "latency_regression":
        return f"slower: median {_median([a for a, _ in samples])} ms -> {_median([b for _, b in samples])} ms"
    if kind == "value_changed":
        ex = sorted({f"{a!r} -> {b!r}" for a, b in samples})[:3]
        return f"value of `{path}` changed (e.g. {', '.join(ex)})"
    return {
        "field_removed": f"field `{path}` was removed",
        "field_added": f"new field `{path}` ({new})",
        "type_changed": f"`{path}` changed type {old} -> {new}",
        "status_changed": f"status code {old} -> {new}",
        "request_failed": "request failed on the new version",
        "length_changed": f"list `{path}` length changed",
        "content_type_changed": f"body format changed {old} -> {new}",
        "body_changed": "response text changed",
    }.get(kind, kind)


def rule_summary(grouped: dict) -> str:
    if not grouped:
        return "No differences found. The new version answered every recorded request the same way."
    lines = []
    for sev in ("breaking", "suspicious", "safe"):
        rows = [(ep, k, g) for ep, ks in grouped.items() for k, g in ks.items() if k[2] == sev]
        if not rows:
            continue
        lines.append(f"## {sev.upper()} ({len(rows)})")
        for ep, (kind, path, _), g in sorted(rows, key=lambda r: (r[0], r[1])):
            n = g["count"]
            lines.append(f"- **{ep}**: {_describe(kind, path, g['samples'])} (seen in {n} request{'s' if n > 1 else ''})")
    return "\n".join(lines)


PROMPT = """You review API changes before a deploy. Below are differences found when real recorded
traffic from the OLD version was replayed against the NEW version, grouped by endpoint.
Severity was decided by fixed rules; do not change it.

Write a short markdown report:
1. One sentence: is this safe to deploy?
2. For every BREAKING change: what a client (e.g. mobile app) would experience, and a one-line fix
   for either the API or the client.
3. One line about suspicious changes worth a human look.
Be concrete, no filler. Max 250 words.

Changes (JSON):
{changes}"""


def ai_summary(grouped: dict) -> str | None:
    s = get_settings()
    if not s.gemini_api_key or not grouped:
        return None
    compact = [
        {"endpoint": ep, "severity": k[2], "change": _describe(k[0], k[1], g["samples"]), "count": g["count"]}
        for ep, ks in grouped.items() for k, g in ks.items()
    ][:200]  # keep the prompt small (free tier)
    try:
        r = httpx.post(
            GEMINI_URL.format(model=s.gemini_model),
            headers={"x-goog-api-key": s.gemini_api_key},
            json={"contents": [{"parts": [{"text": PROMPT.format(changes=json.dumps(compact))}]}]},
            timeout=30,
        )
        r.raise_for_status()
        parts = r.json()["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip() or None
    except Exception:  # noqa: BLE001 - fall back to rules on any failure
        return None


def summarize(items: list[dict]) -> tuple[str, str]:
    grouped = group_changes(items)
    text = ai_summary(grouped)
    if text:
        return text, "ai"
    return rule_summary(grouped), "rules"
