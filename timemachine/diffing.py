"""Structural diff of two HTTP responses -> list of classified changes.

Severity rules (simple on purpose, easy to defend in an interview):
  breaking   : field removed, field type changed, 2xx became non-2xx
  suspicious : value changed, status changed in other ways, list length changed, latency regression
  safe       : new field added
"""
import json
import re
from functools import lru_cache


def _type(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    return "object"


@lru_cache(maxsize=256)
def _pattern(pat: str) -> re.Pattern:
    """'$.items[*].id' -> any index; a bare '*' -> any characters. Everything else literal."""
    rx = re.escape(pat).replace(r"\[\*\]", r"\[\d+\]").replace(r"\*", ".*")
    return re.compile(rx + r"$")


def _ignored(path: str, ignore: list[str]) -> bool:
    return any(_pattern(p).match(path) for p in ignore)


def _change(kind, severity, path, old=None, new=None):
    return {"kind": kind, "severity": severity, "path": path, "old": old, "new": new}


def diff_json(old, new, path: str = "$", ignore: list[str] | None = None) -> list[dict]:
    ignore = ignore or []
    if _ignored(path, ignore):
        return []
    ot, nt = _type(old), _type(new)
    if ot != nt:
        return [_change("type_changed", "breaking", path, ot, nt)]
    out = []
    if ot == "object":
        for k in old.keys() - new.keys():
            p = f"{path}.{k}"
            if not _ignored(p, ignore):
                out.append(_change("field_removed", "breaking", p, _type(old[k]), None))
        for k in new.keys() - old.keys():
            p = f"{path}.{k}"
            if not _ignored(p, ignore):
                out.append(_change("field_added", "safe", p, None, _type(new[k])))
        for k in old.keys() & new.keys():
            out += diff_json(old[k], new[k], f"{path}.{k}", ignore)
    elif ot == "array":
        if len(old) != len(new):
            out.append(_change("length_changed", "suspicious", path, len(old), len(new)))
        for i, (a, b) in enumerate(zip(old, new)):
            out += diff_json(a, b, f"{path}[{i}]", ignore)
    elif old != new:
        out.append(_change("value_changed", "suspicious", path, old, new))
    return sorted(out, key=lambda c: c["path"])


def _parse(body: str | None):
    if body is None or body == "":
        return None, False
    try:
        return json.loads(body), True
    except ValueError:
        return body, False


def diff_responses(old_status: int, old_body: str | None, new_status: int | None, new_body: str | None,
                   old_ms: float = 0, new_ms: float = 0, ignore: list[str] | None = None,
                   latency_factor: float = 2.0, latency_min_ms: float = 50.0) -> tuple[str, list[dict]]:
    """Returns (verdict, changes). verdict = worst severity, or 'same'."""
    changes = []
    if new_status is None:
        changes.append(_change("request_failed", "breaking", "status", old_status, None))
    elif new_status != old_status:
        sev = "breaking" if 200 <= old_status < 300 and not 200 <= new_status < 300 else "suspicious"
        changes.append(_change("status_changed", sev, "status", old_status, new_status))
    if new_status is not None:
        o, o_json = _parse(old_body)
        n, n_json = _parse(new_body)
        if o_json and n_json:
            changes += diff_json(o, n, ignore=ignore)
        elif o_json != n_json and old_body and new_body:
            changes.append(_change("content_type_changed", "breaking", "$", "json" if o_json else "text",
                                   "json" if n_json else "text"))
        elif o != n:
            changes.append(_change("body_changed", "suspicious", "$"))
        if new_ms > old_ms * latency_factor and new_ms - old_ms > latency_min_ms:
            changes.append(_change("latency_regression", "suspicious", "latency_ms", round(old_ms, 1), round(new_ms, 1)))
    order = {"breaking": 3, "suspicious": 2, "safe": 1}
    verdict = max((c["severity"] for c in changes), key=order.get, default="same")
    return verdict, changes
