"""Mask secrets BEFORE anything is stored. Recordings must never hold real tokens."""
import json

SENSITIVE_HEADERS = {"authorization", "cookie", "set-cookie", "x-api-key", "proxy-authorization"}
SENSITIVE_KEYS = {"password", "token", "access_token", "refresh_token", "secret", "api_key", "card_number", "cvv"}
MASK = "***"


def mask_headers(headers: dict) -> dict:
    return {k: (MASK if k.lower() in SENSITIVE_HEADERS else v) for k, v in headers.items()}


def _mask_obj(obj):
    if isinstance(obj, dict):
        return {k: (MASK if k.lower() in SENSITIVE_KEYS else _mask_obj(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_mask_obj(v) for v in obj]
    return obj


def mask_body(body: str | None) -> str | None:
    if not body:
        return body
    try:
        return json.dumps(_mask_obj(json.loads(body)))
    except (ValueError, TypeError):
        return body  # non-JSON bodies stored as-is (documented limitation)
