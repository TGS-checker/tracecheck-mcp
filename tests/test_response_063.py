"""Host response for a busy service: the rate-limit body is never empty.

Progress and summary text that depend on a score are tested with the private scoring package.
"""
from starlette.testclient import TestClient

import server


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
