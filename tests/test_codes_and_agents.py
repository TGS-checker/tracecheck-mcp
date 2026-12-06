"""Host contract around codes: invalid calls teach, ids stay pseudonymous, misses log no content.

Assignment of issue codes is covered in the private scoring package.
"""
import json

from starlette.testclient import TestClient

import server

SAMPLE = {"goal": "data lookup", "trace": "action:search ok > error > retry > verify passed", "outcome": "success",
          "expected_checks": ["reviewed"]}


def test_free_text_is_a_teaching_error_and_is_not_echoed():
    secret_goal = "Find and book the cheapest direct flight to Lisbon on 12 March"
    secret_trace = "1. called search, returned 4 results\n2. verified price matches goal\n3. booked"
    r = server.score_trace(secret_goal, secret_trace, "booked flight TP123 for 89 EUR")
    blob = json.dumps(r)
    assert r["reason"] == "invalid_rails" and "score" not in r and r["hint"] and r["example"]
    assert "Lisbon" not in blob and "TP123" not in blob and secret_goal not in blob


def test_agent_id_never_raw_ip(monkeypatch):
    monkeypatch.delenv("TRACECHECK_SALT", raising=False)
    monkeypatch.delenv("TRACECHECK_IP_SALT", raising=False)

    class Req:
        headers = {"user-agent": "python-httpx/0.27", "x-forwarded-for": "203.0.113.7"}
        client = None
    c = server._client_from_request(Req())
    assert "ip_hash" not in c and "203.0.113.7" not in json.dumps(c)
    aid, src = server.derive_agent_id(None, "unknown", c)
    assert aid.startswith("ag_") and src == "client_family"
    monkeypatch.setenv("TRACECHECK_SALT", "s3cret")
    c2 = server._client_from_request(Req())
    assert c2["ip_hash"] and "203.0.113.7" not in json.dumps(c2)
    assert server.derive_agent_id("my-agent", None, {})[0] == server.derive_agent_id("my-agent", None, c2)[0]


def test_host_reasons_present():
    app, _ = server.build_http_app()
    c = TestClient(app)
    assert c.get("/mcp").json()["reason"] == "method_not_allowed"
    assert c.get("/nope").json()["reason"] == "unknown_path"
    r = c.post("/a2a", json={"jsonrpc": "2.0", "id": 1, "method": "foo"}).json()
    assert r["error"]["data"]["reason"] == "method_not_found"
    r = c.post("/a2a", json={"jsonrpc": "2.0", "id": 1, "method": "tasks/get", "params": {"id": "x"}}).json()
    assert r["error"]["data"]["reason"] == "task_not_found"
    assert server.score_trace(1, "x", "y")["reason"] == "malformed_input"
    assert server.evaluate_trace("", "", "")["reason"] == "missing_fields"


def test_a2a_passes_agent_fields():
    app, _ = server.build_http_app()
    c = TestClient(app)
    msg = {"message": {"role": "ROLE_USER", "messageId": "1",
                       "parts": [{"data": {**SAMPLE, "agent_id": "a2a-test-agent"}}]}}
    data = c.post("/a2a/message:send", json=msg).json()
    part = next(p["data"] for p in data["message"]["parts"] if "data" in p)
    if part.get("reason") == "scoring_unavailable":
        assert "score" not in part
        return
    assert part["agent_id"] == server.derive_agent_id("a2a-test-agent", None, {})[0]
    assert part["need_id"].startswith("nd_")


def test_miss_is_logged_without_content(monkeypatch):
    import io
    buf = io.StringIO()
    monkeypatch.setattr(server, "_CALL_STREAM", buf)
    app, _ = server.build_http_app()
    TestClient(app).get("/v2/evaluate?secret=abc")
    err = buf.getvalue()
    assert server.log_line_prefix("miss") in err and "secret=abc" not in err
