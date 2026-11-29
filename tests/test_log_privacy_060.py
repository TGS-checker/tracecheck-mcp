"""0.6.0 privacy test: no content ever reaches the log line, and every field passes the allowlist.

Canary strings are put in every place a caller can put text: goal, step tools, statuses, labels, check ids,
scope and blocker ids, outcome and agent_id. None of them may appear in the line."""
import io
import json
import pathlib
import subprocess
import sys

import server

ROOT = pathlib.Path(__file__).resolve().parent.parent
CANARIES = ("canary", "alice", "nightjar", "s3cr3t")


def _line(**kw):
    out = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = out
    try:
        server.serve_evaluation(client={"user_agent": "pytest/1"}, **kw)
    finally:
        server._CALL_STREAM = old
    return [l for l in out.getvalue().splitlines() if l.startswith("TRACECHECK_CALL ")][-1]


def _canary_call():
    trace = [{"type": "action", "tool": "canary_tool_alice", "status": "ok", "label": "Canary label for Alice"},
             {"type": "action", "tool": "canary_nightjar", "status": "error"},
             {"type": "delegate", "tool": "canary_delegate_bot", "status": "ok"},
             {"type": "verify", "check": "canary_check_1", "status": "failed", "verify_kind": "test"},
             {"type": "retry", "tool": "canary_tool_alice", "status": "ok"},
             {"type": "verify", "check": "canary_check_1", "status": "passed"},
             {"type": "action", "tool": "canary_scope_tool", "status": "ok"},
             {"type": "handoff", "tool": "canary_owner", "status": "ok"},
             {"type": "observe", "status": "empty"},
             {"type": "final", "status": "ok", "text": "Alice's s3cr3t final answer"}]
    return _line(goal="planning", trace=trace, outcome="success", agent_name="canary-agent",
                 agent_id="canary-agent-id-s3cr3t", expected_checks=["canary_check_1", "canary_check_2"],
                 out_of_scope=["canary_scope_tool"], open_blockers=["canary_blocker"])


def test_no_content_reaches_the_log_line():
    line = _canary_call()
    body = line.split(" ", 1)[1]
    entry = json.loads(body)
    low = body.lower()
    # agent_name is the caller's chosen identifier and is documented as logged; everything else must be free of it
    without_name = json.dumps({k: v for k, v in entry.items() if k != "agent_name"}).lower()
    for c in CANARIES:
        assert c not in without_name, c
    assert "meeting" not in low and "reschedule" not in low and "final answer" not in low
    assert entry["schema_version"] == 2 and entry["outcome_status"] == "success"
    assert all(server._IS_TOKEN(t) for t in entry["steps"])
    assert entry["context"]["expected_check_slots"] == ["passed", "missing"]
    assert entry["context"]["scope_exceeded_steps"] == [7]
    assert "log_dropped" not in entry


def test_every_logged_field_passes_the_allowlist():
    entry = json.loads(_canary_call().split(" ", 1)[1])
    assert set(entry) <= set(server.LOG_FIELDS)
    assert server.validate_log_entry(entry) == entry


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
    assert "alice" not in json.dumps(r).lower() and "TRACECHECK_CALL" not in out.getvalue()


def test_check_log_line_script_accepts_a_real_line(tmp_path):
    f = tmp_path / "line.txt"
    f.write_text(_canary_call() + "\n")
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_log_line.py"), str(f), "--canary", "canary",
                          "--canary", "alice"], capture_output=True, text=True, cwd=ROOT)
    assert res.returncode == 0, res.stdout + res.stderr
    f.write_text('TRACECHECK_CALL {"event_type": "call", "goal": "canary"}\n')
    res = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_log_line.py"), str(f)], capture_output=True,
                         text=True, cwd=ROOT)
    assert res.returncode == 1


def test_a2a_and_mcp_calls_log_without_dropped_fields():
    from starlette.testclient import TestClient
    out = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = out
    try:
        with TestClient(server.build_http_app()[0]) as c:
            body = {"message": {"role": "user", "messageId": "m1", "parts": [{"data": {
                "goal": "data_lookup", "trace": "action:canary_search ok > verify:canary_check passed",
                "outcome": "success", "expected_checks": ["canary_check"], "agent_name": "pytest-a2a"}}]}}
            c.post("/a2a/message:send", json=body)
            c.post("/a2a", json={"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": body})
    finally:
        server._CALL_STREAM = old
    lines = [json.loads(l.split(" ", 1)[1]) for l in out.getvalue().splitlines() if l.startswith("TRACECHECK_CALL ")]
    assert len(lines) == 2
    for entry in lines:
        assert "log_dropped" not in entry and entry["transport"] in server.TRANSPORTS
        assert "canary" not in json.dumps({k: v for k, v in entry.items() if k != "agent_name"})
