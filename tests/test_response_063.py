"""Response contract for calling agents, shipped as service 0.6.5. Scoring is unchanged (scoring_version stays 0.6.1).

Golden cases do not include summary text or previous_linked (see scoring_cases.summarize), so they stay as they are.
The 0.5.6 assertion that a clean checklist summary *ended* at "all N expected checks confirmed" now looks for that
phrase inside the line, because a coverage sentence follows it (tests/test_hardening_056.py).
"""
import json

from starlette.testclient import TestClient

import scoring_cases
import server

TRACE = "action:search ok > action:read ok > verify passed > final"
CLEAN = ("action:plan ok > action:delegate_build ok > action:delegate_qa ok > verify:tests passed > "
         "verify:lint passed > verify:build passed > verify:docs passed > verify:accessibility passed > "
         "verify:security_scan passed > final")
SIX = ["tests", "lint", "build", "docs", "accessibility", "security_scan"]


def _eval(agent, previous=None, goal="data lookup"):
    return server.evaluate_trace(goal, TRACE, "success", expected_checks=["reviewed"],
                                 agent_id=agent, previous_need_id=previous)


def _unusable(result):
    progress = result["progress"]
    return {
        "previous_linked": result["previous_linked"],
        "has_linked_need_id": "linked_need_id" in result,
        "status": progress.get("previous_need_id_status"),
        "note": progress.get("note"),
        "what_to_do": progress.get("what_to_do"),
        "notes": [n for n in result.get("notes", []) if "previous_need_id" in n],
    }


# --- 1. previous_linked is explicit, and an unusable id teaches one way -------------------------
def test_first_call_says_not_linked(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    first = _eval("p063-first")
    assert first["previous_linked"] is False
    assert "linked_need_id" not in first
    assert "progress" not in first


def test_linked_need_id_is_the_one_that_was_sent(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    first = _eval("p063-link")
    second = _eval("p063-link", first["need_id"])
    assert second["previous_linked"] is True
    assert second["linked_need_id"] == first["need_id"]
    assert second["progress"]["compared_via"] == "previous_need_id"
    assert second["progress"]["previous_need_id"] == first["need_id"]
    assert "previous_need_id_status" not in second["progress"]


def test_fallback_check_is_not_a_link(tmp_path, monkeypatch):
    """POD read a missing previous field as a link. The fallback check still has previous_need_id."""
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    first = _eval("p063-pod")
    second = _eval("p063-pod", "nd_00000000aa")
    assert second["previous_linked"] is False
    assert "linked_need_id" not in second
    assert second["progress"]["compared_via"].startswith("agent_id")
    assert second["progress"]["previous_need_id"] == first["need_id"]
    assert second["progress"]["previous_need_id_status"] == "not_usable"
    assert second["progress"]["requested_previous_need_id"] == "nd_00000000aa"


def test_foreign_and_unknown_ids_teach_the_same_thing(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    other = _eval("p063-other", goal="code change")
    _eval("p063-me")
    _eval("p063-you")
    foreign = _eval("p063-me", other["need_id"])
    unknown = _eval("p063-you", "nd_deadbeef01")
    assert _unusable(foreign) == _unusable(unknown)
    assert foreign["previous_linked"] is False and "linked_need_id" not in foreign
    assert foreign["progress"].get("previous_need_id") != other["need_id"]
    link_blob = json.dumps(_unusable(foreign)).lower()
    assert "another agent" not in link_blob and "exists" not in link_blob
    assert foreign["progress"]["note"].startswith(server._PREVIOUS_NEED_LOST)
    assert foreign["progress"]["what_to_do"] == server._PREVIOUS_NEED_FIX


def test_malformed_previous_need_id_is_a_format_note(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    result = _eval("p063-bad", "zzz")
    assert result["previous_linked"] is False and "linked_need_id" not in result
    assert any("nd_ + 10 hex" in n for n in result["notes"])
    assert "previous_need_id_status" not in result.get("progress", {})
    assert "zzz" not in json.dumps(result["notes"])


# --- 2 and 3. summary names the task type, and a clean run says what was checked ---------------
def test_summary_names_the_task_type():
    lookup = server.score_trace("data lookup", TRACE, "failed")
    code = server.score_trace("code change", TRACE, "failed")
    assert "for data lookup." in lookup["summary"]
    assert "for code change." in code["summary"]
    assert lookup["summary"] != code["summary"]
    unclear = server.score_trace("code data", TRACE, "success")
    assert "for other." in unclear["summary"]


def test_clean_run_says_what_was_checked():
    result = server.score_trace("code change", CLEAN, "success", {"expected_checks": SIX})
    assert not result["issues"]
    assert "for code change." in result["summary"]
    assert "No issues found; all 6 expected checks confirmed." in result["summary"]
    assert "verification passed" in result["summary"] and "outcome success" in result["summary"]
    assert "Checked" in result["summary"]
    plain = server.score_trace("data lookup", TRACE, "success")
    assert not plain["issues"]
    assert "No issues found." in plain["summary"] and "Checked" in plain["summary"]
    assert "confirmed" not in plain["summary"]
    assert "verification passed" in plain["summary"] and "no errors in the trace" in plain["summary"]


def test_a_run_with_issues_names_the_type_and_does_not_add_the_coverage_sentence():
    result = server.score_trace("booking", "action:search ok", "success")
    assert result["issues"]
    assert "for booking." in result["summary"]
    assert "Checked " not in result["summary"]


def test_golden_fields_do_not_include_the_new_response_text():
    result = server.score_trace("data lookup", TRACE, "success")
    snap = scoring_cases.summarize(result)
    assert "summary" not in snap and "previous_linked" not in snap
    assert set(snap) <= {"score", "verdict", "dimensions", "codes", "fix_ids", "checks", "scope", "blockers"}


# --- 4. rate limit teaches the next call and is never empty --------------------------------------
def test_per_agent_rate_limit_teaches_and_is_not_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    monkeypatch.setattr(server, "RATE_LIMIT_PER_MIN", 1)
    server._RATE.clear()
    first = _eval("p063-rate")
    assert "score" in first
    blocked = _eval("p063-rate")
    assert blocked["reason"] == "rate_limited"
    assert blocked["error"].strip() and blocked["hint"].strip() and blocked["what_to_do"].strip()
    assert "Wait" in blocked["error"] and "one evaluate_trace" in blocked["error"] and "empty call" in blocked["error"]
    assert blocked["retry_after_seconds"] >= 1
    assert "score" not in blocked
    assert _eval("p063-rate-other")["score"] >= 0
    server._RATE.clear()


def test_a2a_rate_limit_text_part_is_not_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    monkeypatch.setattr(server, "RATE_LIMIT_PER_MIN", 1)
    server._RATE.clear()
    app, _ = server.build_http_app()
    client = TestClient(app)
    body = {"message": {"role": "ROLE_USER", "messageId": "1", "parts": [{"data": {
        "goal": "data lookup", "trace": TRACE, "outcome": "success",
        "expected_checks": ["reviewed"], "agent_id": "p063-a2a-rate"}}]}}
    assert client.post("/a2a/message:send", json=body).status_code == 200
    response = client.post("/a2a/message:send", json=body)
    assert response.status_code == 200 and response.content
    parts = response.json()["message"]["parts"]
    text = next(part["text"] for part in parts if part.get("text"))
    data = next(part["data"] for part in parts if "data" in part)
    assert text.strip() and "one evaluate_trace" in text and "empty call" in text
    assert data["reason"] == "rate_limited" and data["what_to_do"].strip() and data["error"].strip()
    server._RATE.clear()


def test_mcp_rate_limit_content_is_not_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    monkeypatch.setattr(server, "RATE_LIMIT_PER_MIN", 1)
    server._RATE.clear()
    arguments = {"goal": "data lookup", "trace": TRACE, "outcome": "success",
                 "expected_checks": ["reviewed"], "agent_id": "p063-mcp-rate"}
    with TestClient(server.build_http_app()[0]) as client:
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                   "MCP-Protocol-Version": "2025-06-18"}
        init = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "p063", "version": "0"}}})
        sid = init.headers.get("mcp-session-id")
        if sid:
            headers["mcp-session-id"] = sid
        call = {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "evaluate_trace", "arguments": arguments}}
        client.post("/mcp", headers=headers, json=call)
        blocked = client.post("/mcp", headers=headers, json=call)
    assert blocked.status_code == 200 and blocked.content
    result = blocked.json()["result"]
    assert result.get("isError") is True
    text = result["content"][0]["text"]
    assert text.strip()
    body = json.loads(text)
    assert body["reason"] == "rate_limited" and body["error"].strip() and body["what_to_do"].strip()
    assert "empty call" in body["error"]
    server._RATE.clear()


def test_global_rate_limit_is_a_non_empty_teaching_error(monkeypatch):
    monkeypatch.setattr(server, "GLOBAL_LIMIT_PER_MIN", 1)

    with TestClient(server.build_http_app()[0]) as health:
        assert health.get("/health").status_code == 200
        busy = health.get("/health")
    assert busy.status_code == 429 and busy.content
    body = busy.json()
    assert body["reason"] == "rate_limited" and body["error"].strip() and body["what_to_do"].strip()
    assert "Wait" in body["error"] and "empty follow-up" in body["error"]
    assert busy.headers.get("retry-after")

    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    with TestClient(server.build_http_app()[0]) as mcp:
        mcp.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        rejected = mcp.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert rejected.status_code == 429 and rejected.content
    rpc = rejected.json()
    assert rpc["error"]["message"].strip() and "one evaluate_trace" in rpc["error"]["message"]
    assert rpc["error"]["data"]["reason"] == "rate_limited" and rpc["error"]["data"]["what_to_do"].strip()

    with TestClient(server.build_http_app()[0]) as a2a:
        a2a.post("/a2a", json={"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {}})
        limited = a2a.post("/a2a", json={"jsonrpc": "2.0", "id": 2, "method": "message/send", "params": {}})
    assert limited.status_code == 429 and limited.content
    parts = limited.json()["message"]["parts"]
    text = next(part["text"] for part in parts if part.get("text"))
    data = next(part["data"] for part in parts if "data" in part)
    assert text.strip() and "one evaluate_trace" in text and "empty follow-up" in text
    assert data["reason"] == "rate_limited" and data["what_to_do"].strip()
