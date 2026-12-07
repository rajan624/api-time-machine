import json

import httpx
import respx

from timemachine.config import get_settings
from timemachine.explainer import endpoint_key, group_changes, summarize
from timemachine.masking import mask_body, mask_headers


def test_masks_secrets():
    assert mask_headers({"Authorization": "Bearer x", "Accept": "json"}) == {"Authorization": "***", "Accept": "json"}
    body = json.loads(mask_body('{"user": {"password": "p", "name": "r"}, "token": "t"}'))
    assert body == {"user": {"password": "***", "name": "r"}, "token": "***"}
    assert mask_body("not json") == "not json"


def test_endpoint_key_groups_ids():
    assert endpoint_key("GET", "/products/42?x=1") == "GET /products/{id}"
    assert endpoint_key("GET", "/users/7/orders/9") == "GET /users/{id}/orders/{id}"


ITEMS = [{"method": "GET", "path": f"/p/{i}", "changes": [
    {"kind": "field_removed", "severity": "breaking", "path": "$.in_stock", "old": "boolean", "new": None}]}
    for i in range(3)]


def test_rule_summary_without_key():
    text, mode = summarize(ITEMS)
    assert mode == "rules" and "GET /p/{id}" in text and "seen in 3 requests" in text
    assert group_changes(ITEMS)["GET /p/{id}"][("field_removed", "$.in_stock", "breaking")]["count"] == 3


def test_empty_summary():
    assert "No differences" in summarize([])[0]


@respx.mock
def test_gemini_used_when_key_set(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", "fake")
    route = respx.post(url__regex=r".*generativelanguage.*generateContent").mock(
        return_value=httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Not safe: in_stock removed."}]}}]}))
    text, mode = summarize(ITEMS)
    assert mode == "ai" and text == "Not safe: in_stock removed."
    assert route.calls[0].request.headers["x-goog-api-key"] == "fake"


@respx.mock
def test_gemini_failure_falls_back_to_rules(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", "fake")
    respx.post(url__regex=r".*generativelanguage.*").mock(return_value=httpx.Response(429))
    assert summarize(ITEMS)[1] == "rules"
