from timemachine.diffing import diff_json, diff_responses


def kinds(changes):
    return {(c["kind"], c["path"], c["severity"]) for c in changes}


def test_identical_is_same():
    assert diff_responses(200, '{"a": 1}', 200, '{"a": 1}') == ("same", [])


def test_removed_field_is_breaking():
    v, ch = diff_responses(200, '{"a": 1, "b": 2}', 200, '{"a": 1}')
    assert v == "breaking" and ("field_removed", "$.b", "breaking") in kinds(ch)


def test_added_field_is_safe():
    v, ch = diff_responses(200, '{"a": 1}', 200, '{"a": 1, "c": true}')
    assert v == "safe" and ("field_added", "$.c", "safe") in kinds(ch)


def test_type_change_is_breaking_and_int_float_are_same_type():
    assert diff_json({"p": 1}, {"p": "1"})[0]["kind"] == "type_changed"
    assert diff_json({"p": 1}, {"p": 1.5})[0]["kind"] == "value_changed"
    assert diff_json({"p": True}, {"p": 1})[0]["kind"] == "type_changed"


def test_nested_and_lists():
    old = {"items": [{"id": 1, "tags": ["a"]}, {"id": 2, "tags": []}]}
    new = {"items": [{"id": 1, "tags": "a"}]}
    ch = kinds(diff_json(old, new))
    assert ("length_changed", "$.items", "suspicious") in ch
    assert ("type_changed", "$.items[0].tags", "breaking") in ch


def test_ignore_paths_with_wildcards():
    old = {"created_at": "t1", "items": [{"id": 1, "ts": "x"}]}
    new = {"created_at": "t2", "items": [{"id": 1, "ts": "y"}]}
    assert diff_json(old, new, ignore=["$.created_at", "$.items[*].ts"]) == []


def test_status_2xx_to_error_is_breaking_other_changes_suspicious():
    assert diff_responses(200, "{}", 500, "{}")[0] == "breaking"
    assert diff_responses(404, "{}", 400, "{}")[0] == "suspicious"


def test_request_failed_is_breaking():
    v, ch = diff_responses(200, "{}", None, None)
    assert v == "breaking" and ch[0]["kind"] == "request_failed"


def test_latency_regression_needs_both_factor_and_min_ms():
    assert diff_responses(200, "{}", 200, "{}", old_ms=2, new_ms=30)[0] == "same"  # x15 but only +28ms
    assert diff_responses(200, "{}", 200, "{}", old_ms=100, new_ms=180)[0] == "same"  # +80ms but < x2
    assert diff_responses(200, "{}", 200, "{}", old_ms=2, new_ms=150)[0] == "suspicious"


def test_text_bodies():
    assert diff_responses(200, "hello", 200, "hello")[0] == "same"
    assert diff_responses(200, "hello", 200, "bye")[0] == "suspicious"
    assert diff_responses(200, '{"a":1}', 200, "<html>")[0] == "breaking"


def test_ignore_star_suffix():
    assert diff_json({"meta": {"a": 1, "b": 2}}, {"meta": {"a": 9, "b": 8}}, ignore=["$.meta.*"]) == []
