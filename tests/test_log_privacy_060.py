"""Privacy of the host log: rejected calls are not stored, and the allowlist drops unknown fields.

A scored call's log line, including check slots and roles, is tested with the private scoring package.
"""
import io
import json

import server


def test_validator_drops_unknown_fields_and_bad_values():
    bad = {"event_type": "call", "goal": "Alice's secret task", "score": "high", "steps": ["ac.ok", "Alice did x"],
           "agent_name": "my secret agent name"}
    out = server.validate_log_entry(bad)
    assert "goal" not in out and out["score"] is None and out["steps"] is None and out["agent_name"] is None
    assert out["log_dropped"] == ["agent_name", "goal", "score", "steps"]
    assert "alice" not in json.dumps(out).lower()


def test_free_text_is_not_logged_and_not_echoed():
    out = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = out
    try:
        r = server.serve_evaluation("Canary: write Alice a note", "Alice opened the canary file\nVerified: done",
                                    "done", expected_checks=["tests"], client={"user_agent": "pytest/1"})
    finally:
        server._CALL_STREAM = old
    assert r["reason"] == "invalid_rails" and "score" not in r
    assert "alice" not in json.dumps(r).lower() and server.log_line_prefix("call") not in out.getvalue()


def test_valid_rails_without_a_scorer_does_not_log_the_trace():
    out = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = out
    try:
        r = server.serve_evaluation(
            "planning",
            [{"type": "action", "tool": "canary_tool_alice", "status": "ok"},
             {"type": "final"}],
            "success",
            expected_checks=["canary_check_1"],
            client={"user_agent": "pytest/1"},
        )
    finally:
        server._CALL_STREAM = old
    blob = json.dumps(r) + out.getvalue()
    if r.get("reason") == "scoring_unavailable":
        assert server.log_line_prefix("call") not in out.getvalue()
        assert "canary_tool_alice" not in blob
        return
    assert "canary_tool_alice" not in out.getvalue()
