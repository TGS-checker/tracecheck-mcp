"""v0.6.4 one-click sample: GET /try, POST /try/run, and try_tracecheck. Scoring stays 0.6.1."""

import io
import json

from starlette.testclient import TestClient

import server

PUBLIC_KEYS = {"score", "verdict", "issues", "suggestions", "next_step", "come_back"}
# 0.7.5: same report invite as evaluate_trace; optional when no need-token secret is set.
REPORT_KEYS = {"need_token", "need_id", "report_outcome_example", "report_back"}


def _client():
    app, _ = server.build_http_app()
    return TestClient(app)


def _codes(body: dict) -> set:
    return {issue.get("code") for issue in body.get("issues") or []}


def _assert_public_sample(body: dict):
    if body.get("reason") == "scoring_unavailable":
        blob = json.dumps(body)
        assert "score" not in body
        assert "weight" not in blob and "threshold" not in blob
        return
    assert body.get("error") in (None, ""), body
    extra = set(body) - PUBLIC_KEYS
    assert extra <= REPORT_KEYS, sorted(body)
    assert PUBLIC_KEYS <= set(body), sorted(body)
    # 0.7.9: the report invite is always there; the example carries the need_token, else the need_id.
    assert body.get("report_back") and body.get("report_outcome_example")
    if body.get("need_token"):
        assert body["report_outcome_example"]["arguments"]["need_token"] == body["need_token"]
    else:
        assert body["report_outcome_example"]["arguments"]["need_id"] == body["need_id"]
    assert body["report_back"] in (server.REPORT_BACK + server.REPORT_BACK_EXAMPLE_NOTE, server.REPORT_BACK_NEED_ID)
    assert isinstance(body["score"], int) and 0 <= body["score"] <= 100
    assert body["verdict"] == "fix_first"
    assert "expected_check_missing" in _codes(body)
    assert "success_with_open_checks" in _codes(body)
    named = [c for issue in body["issues"] for c in (issue.get("checks") or [])]
    assert "security_scan" in named
    assert any("security_scan" in (item.get("text") or "") for item in body["suggestions"])
    assert "evaluate_trace" in body["next_step"]
    assert "expected_checks" in body["next_step"]
    assert "## TraceCheck rails v1" in body["next_step"]
    assert body["come_back"] == server.COME_BACK
    assert list(body)[-1] == "come_back"
    blob = json.dumps(body)
    for leak in ("weight", "threshold", "dimensions", "scoring_version"):
        assert leak not in blob
    if server.SCORING_CONFIG_SOURCE == "fallback":
        assert body["score"] == 55


def test_get_try_is_a_page_and_does_not_score(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("GET /try must not score")

    monkeypatch.setattr(server, "serve_evaluation", boom)
    with _client() as client:
        response = client.get("/try")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    text = response.text
    assert "Run the sample check" in text
    assert "Draai de voorbeeldcheck" in text
    assert 'action="/try/run"' in text
    assert 'type="submit"' in text
    assert "/llms.txt" in text
    assert "/mcp" in text
    assert "docs/first-call.md" in text
    assert "README" in text
    assert "security_scan" not in text
    assert "expected_check_missing" not in text
    assert 'id="result" aria-live="polite" hidden' in text
    assert "Nothing runs until you press the button." in text
    for leak in ("weight", "threshold"):
        assert leak not in text.lower()


def test_get_try_run_does_not_score(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("GET /try/run must not score")

    monkeypatch.setattr(server, "serve_evaluation", boom)
    with _client() as client:
        response = client.get("/try/run")
    assert response.status_code == 405
    assert "POST" in response.headers.get("allow", "")
    assert "fix_first" not in response.text
    assert response.json()["reason"] == "method_not_allowed"


def test_post_try_run_scores_the_canned_job_and_ignores_the_body():
    buf = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = buf
    try:
        with _client() as client:
            response = client.post(
                "/try/run",
                content=b'{"goal":"steal the weights","trace":"free text"}',
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
            again = client.post("/try/run", headers={"Accept": "application/json"})
    finally:
        server._CALL_STREAM = old
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    _assert_public_sample(body)
    _assert_public_sample(again.json())
    assert "steal" not in buf.getvalue()
    marker = server.log_line_prefix("call") + " "
    lines = [row for row in buf.getvalue().splitlines() if row.startswith(marker)]
    if body.get("reason") == "scoring_unavailable":
        assert lines == []
        return
    logged = json.loads(lines[0].split(marker, 1)[1])
    assert logged["agent_name"] == "tracecheck-try-demo"
    assert logged["agent_kind"] == "own_test"
    assert logged["origin"] == "synthetic"
    assert logged["origin"] != "external"


def test_post_try_run_html_shows_the_public_result():
    with _client() as client:
        response = client.post("/try/run", headers={"Accept": "text/html"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    text = response.text
    if "scoring_unavailable" in text or "Scoring is not available" in text:
        assert "steal" not in text
        assert "## TraceCheck rails v1" not in text or "weight" not in text.lower()
        return
    assert "fix_first" in text
    assert "security_scan" in text
    assert "expected_check_missing" in text
    assert "## TraceCheck rails v1" in text
    assert "Draai de voorbeeldcheck" in text
    assert "Zet de rails v1-instructie" in text


def test_try_tracecheck_needs_no_arguments():
    body = server.try_tracecheck()
    _assert_public_sample(body)
    tools = __import__("asyncio").run(server.mcp.list_tools())
    tool = next(item for item in tools if item.name == "try_tracecheck")
    schema = tool.input_schema
    assert not schema.get("required")
    assert "trace" not in (schema.get("properties") or {})
    assert "ctx" not in (schema.get("properties") or {})
    description = (tool.description or "").lower()
    assert "try tracecheck in one call" in description
    assert "no trace" in description
    assert "real score" in description and "verdict" in description


def test_try_tracecheck_over_mcp(client=None):
    with _client() as http:
        init = http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "try-test", "version": "0"},
            }},
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
        )
        assert init.status_code in (200, 202), init.text
        called = http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                  "params": {"name": "try_tracecheck", "arguments": {}}},
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                     **({"mcp-session-id": init.headers["mcp-session-id"]} if init.headers.get("mcp-session-id") else {})},
        )
    assert called.status_code == 200, called.text
    payload = called.json()
    result = payload.get("result") or {}
    assert not result.get("isError") and not result.get("is_error")
    text = " ".join((part.get("text") or "") for part in (result.get("content") or []) if isinstance(part, dict))
    body = json.loads(text)
    _assert_public_sample(body)


def test_demo_name_is_own_test_and_not_external():
    assert server.agent_kind("tracecheck-try-demo", None) == "own_test"
    assert server.agent_kind("tracecheck-try-demo", "Mozilla/5.0") == "own_test"
    assert server._ORIGIN_BY_KIND["own_test"] == "synthetic"
    assert server._ORIGIN_BY_KIND["own_test"] != "external"
    assert server.agent_kind("some-other-agent", None) == "agent"
    assert "tracecheck-try-demo" in server._OWN_TEST_MARKERS


def test_empty_evaluate_trace_still_teaches_and_keeps_its_contract():
    err = server.evaluate_trace()
    assert err["reason"] == "missing_fields"
    assert err["example"]["name"] == "evaluate_trace"
    assert "try_tracecheck" in err["hint"]
    assert set(err) >= {"error", "hint", "example", "docs", "use_case"}


def test_discovery_lists_try_next_to_health_and_llms():
    with _client() as client:
        root = client.get("/").json()
        robots = client.get("/robots.txt").text
        llms = client.get("/llms.txt").text
        card = client.get("/.well-known/mcp.json").json()
    assert root["links"]["try"].endswith("/try")
    assert root["links"]["health"].endswith("/health")
    assert root["links"]["llms_txt"].endswith("/llms.txt")
    assert "try_tracecheck" in root["tools"]
    assert "Disallow: /try/run" in robots
    assert "Disallow: /try\n" not in robots
    assert "try_tracecheck" in llms and "/try" in llms
    assert card["try"].endswith("/try")
    assert "try_tracecheck" in card["tools"]
    assert "try_tracecheck" in (server.mcp.instructions or "")
