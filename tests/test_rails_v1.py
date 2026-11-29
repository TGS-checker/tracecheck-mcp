"""Rails v1 is the only evaluate_trace contract. Teaching errors never echo the rejected value."""
import json

import server

RAILS = {
    "goal": "content",
    "trace": [
        {"type": "observe", "tool": "source", "status": "ok"},
        {"type": "action", "tool": "update_page", "status": "ok"},
        {"type": "verify", "tool": "source_checked", "status": "passed"},
        {"type": "verify", "tool": "variants_included", "status": "passed"},
        {"type": "final"},
    ],
    "outcome": "success",
    "expected_checks": ["source_checked", "variants_included"],
    "agent_name": "school-content-agent",
}


def _no_echo(result, secret: str):
    blob = json.dumps(result)
    assert secret not in blob
    assert result.get("reason") in ("invalid_rails", "missing_fields")
    assert "score" not in result and result.get("hint") and result.get("example")
    example = result["example"]["arguments"]
    assert example["goal"] == "content" and isinstance(example["trace"], list)
    assert example["expected_checks"]


def test_valid_rails_call_is_accepted():
    direct = server.score_trace(RAILS["goal"], RAILS["trace"], RAILS["outcome"],
                                {"expected_checks": RAILS["expected_checks"]})
    served = server.evaluate_trace(**RAILS)
    if served.get("reason") == "scoring_unavailable":
        assert direct.get("reason") == "scoring_unavailable"
        assert "score" not in served
        return
    assert served["score"] == direct["score"]
    assert served["privacy_mode"] is True
    assert "goal_hint" not in served


def test_other_with_goal_other_is_scored_and_the_id_is_not_logged(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    r = server.evaluate_trace(
        goal="other", goal_other="exam_regulation_update", outcome="success",
        trace=[{"type": "verify", "tool": "source_checked", "status": "passed"}, {"type": "final"}],
        expected_checks=["source_checked"], agent_id="rails-other")
    blob = json.dumps(r)
    assert "exam_regulation_update" not in blob
    if r.get("reason") == "scoring_unavailable":
        assert "score" not in r
        return
    assert isinstance(r["score"], int) and r["task_type"]["category"] == "other"
    logged = (tmp_path / "c.jsonl").read_text()
    assert "exam_regulation_update" not in logged


def test_other_without_goal_other_is_a_teaching_error():
    r = server.evaluate_trace(**{**RAILS, "goal": "other"})
    assert r["reason"] == "missing_fields" and "goal_other" in r["error"]
    _no_echo(r, "exam_regulation_update")


def test_goal_other_on_a_listed_goal_is_rejected():
    r = server.evaluate_trace(**RAILS, goal_other="exam_regulation_update")
    _no_echo(r, "exam_regulation_update")
    assert "only used when goal is other" in r["error"]


def test_goal_other_that_is_a_listed_slug_names_that_slug():
    r = server.evaluate_trace(goal="other", goal_other="content update", outcome="success",
                              trace=RAILS["trace"], expected_checks=["source_checked"])
    assert r["reason"] == "invalid_rails" and "content" in r["hint"] and "omit goal_other" in r["hint"]
    assert "content update" not in json.dumps(r)


def test_sentence_goal_is_a_teaching_error():
    secret = "Update the enrolment page for Alice Smith"
    r = server.evaluate_trace(goal=secret, trace=RAILS["trace"], outcome="success",
                              expected_checks=["source_checked"])
    _no_echo(r, secret)
    assert "official slug" in r["error"]


def test_free_text_trace_is_a_teaching_error():
    secret = "Alice opened the source document and pasted the new paragraph."
    r = server.evaluate_trace(goal="content", trace=secret, outcome="success",
                              expected_checks=["source_checked"])
    _no_echo(r, secret)
    assert "step list" in r["error"]


def test_missing_expected_checks_is_a_teaching_error():
    call = dict(RAILS)
    call.pop("expected_checks")
    r = server.evaluate_trace(**call)
    assert r["reason"] == "missing_fields" and "expected_checks" in r["error"]
    assert "score" not in r and r["example"]["arguments"]["expected_checks"]


def test_partial_without_open_blockers_is_a_teaching_error():
    r = server.evaluate_trace(**{**RAILS, "outcome": "partial"})
    assert r["reason"] == "missing_fields" and "open_blockers" in r["error"]
    assert "score" not in r


def test_identifier_violation_is_not_echoed():
    secret = "jane@example.com"
    r = server.evaluate_trace(
        goal="content", outcome="success", expected_checks=["source_checked"],
        trace=[{"type": "action", "tool": secret, "status": "ok"},
               {"type": "verify", "tool": "source_checked", "status": "passed"}])
    _no_echo(r, secret)
    assert "Step 1 tool" in r["error"]


def test_alias_and_compact_trace_are_accepted():
    assert server.goal_slug("data lookup") == server.goal_slug("data_lookup") == "data_lookup"
    steps = [{"type": "action", "tool": "search", "status": "ok"},
             {"type": "verify", "tool": "source_checked", "status": "passed"}]
    listed = server.score_trace("data-lookup", steps, "success", {"expected_checks": ["source_checked"]})
    compact = server.evaluate_trace(
        goal="data-lookup", outcome="success", expected_checks=["source_checked"],
        trace="action:search ok > verify:source_checked passed")
    if compact.get("reason") == "scoring_unavailable":
        assert listed.get("reason") == "scoring_unavailable"
        return
    assert compact["score"] == listed["score"]
    assert compact["task_type"]["category"] == "data_lookup"


def test_unknown_field_is_named_and_its_value_is_not():
    from starlette.testclient import TestClient
    secret = "hunter2-do-not-echo"
    c = TestClient(server.build_http_app()[0])
    msg = {"message": {"role": "ROLE_USER", "messageId": "1", "parts": [{"data": {
        **RAILS, "note": secret}}]}}
    data = c.post("/a2a/message:send", json=msg).json()
    part = next(p["data"] for p in data["message"]["parts"] if "data" in p)
    if part.get("reason") == "scoring_unavailable":
        assert secret not in json.dumps(part)
        return
    assert isinstance(part["score"], int)
    assert any("note" in n for n in part["notes"])
    assert secret not in json.dumps(part)
