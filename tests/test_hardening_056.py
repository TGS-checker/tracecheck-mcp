"""Identifier handling and argument errors. Scoring assignment lives in the private package."""
import io
import json

from starlette.testclient import TestClient

import server

COORD = ("action:plan ok > action:delegate_qa ok > verify:tests passed > verify:lint passed > final")
SECRET = "SECRETVALUE-nightjar"


def _mcp(arguments):
    with TestClient(server.build_http_app()[0]) as c:
        h = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
             "MCP-Protocol-Version": "2025-06-18"}
        init = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "hardening-test", "version": "0"}}})
        sid = init.headers.get("mcp-session-id")
        if sid:
            h["mcp-session-id"] = sid
        r = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "evaluate_trace", "arguments": arguments}})
        return r.json()["result"]


def test_capitals_and_spaces_are_normalized_without_echoing_the_value():
    prepared = server.prepare_rails(
        "code_change",
        [{"type": "action", "tool": "plan", "status": "ok"}, {"type": "verify", "tool": "lint", "status": "passed"},
         {"type": "final"}],
        "success",
        expected_checks=["Unit Tests", "lint"],
        out_of_scope=["Delete Branch"],
    )
    assert prepared.get("error") is None
    notes = " ".join(prepared["notes"])
    assert "expected_checks: item 1 normalized" in notes and "out_of_scope: item 1 normalized" in notes
    blob = json.dumps(prepared)
    assert "Unit Tests" not in blob and "Delete Branch" not in blob
    assert prepared["context"]["expected_checks"] == ["unit_tests", "lint"]
    assert prepared["context"]["out_of_scope"] == ["delete_branch"]


def test_clean_ids_produce_no_notes():
    prepared = server.prepare_rails(
        "code_change",
        [{"type": "action", "tool": "plan", "status": "ok"}, {"type": "final"}],
        "success",
        expected_checks=["tests", "lint"],
    )
    assert prepared.get("error") is None and not prepared["notes"]


def test_ignored_items_are_named_by_position_not_content():
    ctx, notes = server.parse_run_context(
        expected_checks=["tests", "li;nt!", "x" * 45, {"k": SECRET}, 7, None, True, "build"])
    assert ctx["expected_checks"] == ["tests", "build"]
    joined = " ".join(notes)
    assert "items 2, 3, 4, 5, 6 and 7 ignored" in joined and SECRET not in joined and "li;nt" not in joined


def test_all_ids_invalid_is_a_teaching_error_and_is_not_echoed():
    r = server.serve_evaluation(
        "code change", COORD, "success", expected_checks=["li;nt!", "!!"],
        open_blockers=["???"], out_of_scope=[SECRET.upper() + "!"])
    assert r["reason"] == "invalid_rails" and "score" not in r and r["hint"] and r["example"]
    blob = json.dumps(r).lower()
    assert SECRET.lower() not in blob and "li;nt" not in blob and "???" not in blob


def test_wrong_argument_types_give_a_friendly_json_error_without_values(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(server, "_CALL_STREAM", out)
    base = {"goal": "code change", "trace": COORD, "outcome": "success", "expected_checks": ["tests"]}
    for field, bad in (("goal", {"x": SECRET}), ("trace", 12345678), ("outcome", [SECRET]), ("agent_name", {"a": SECRET}),
                       ("agent_id", [SECRET]), ("previous_rating", {"a": SECRET}), ("expected_checks", {"a": SECRET}),
                       ("open_blockers", {"a": SECRET})):
        res = _mcp({**base, field: bad})
        assert res["isError"] is True
        text = res["content"][0]["text"]
        body = json.loads(text)
        assert body["reason"] == "invalid_argument_type" and field in body["error"] and field in body["expected"]
        for leak in (SECRET, "input_value", "pydantic", "validation error", "12345678", "input_type"):
            assert leak not in text, (field, leak)
        assert body["example"]["name"] == "evaluate_trace"
    assert SECRET not in out.getvalue() and "input_value" not in out.getvalue()


def test_invented_argument_names_are_not_repeated():
    res = _mcp({"goal": "code change", "trace": COORD, "outcome": "success",
                "expected_checks": ["tests"], "x" + SECRET: 1})
    text = res["content"][0]["text"]
    assert SECRET not in text


def test_schema_text_matches_the_behaviour():
    rules = server.get_trace_schema()["arguments"]["id_rules"]
    assert "normalized" in rules and "position" in rules and "never echoed" in rules
    assert "ignored with a line in notes." not in rules.replace("other values are ignored with a line in notes that", "")
