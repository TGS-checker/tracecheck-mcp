"""0.7.5: access log drops query strings; try_tracecheck carries the report invite."""
import logging

import pytest

import server


def test_version_is_075_and_scoring_stays_064():
    assert server.VERSION == "0.7.9"
    assert server.SCORING_VERSION == "0.6.8"


def test_access_log_filter_strips_query_and_keeps_path():
    filt = server._AccessLogStripQuery()
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 0,
        '%s - "%s %s HTTP/%s" %d',
        ("10.0.0.1:1", "GET", "/.well-known/glama.json?token=CANARYQUERYQ7", "1.1", 404),
        None,
    )
    assert filt.filter(record) is True
    client, method, path, http, status = record.args
    assert path == "/.well-known/glama.json"
    assert "CANARYQUERYQ7" not in path and "?" not in path
    assert (client, method, http, status) == ("10.0.0.1:1", "GET", "1.1", 404)
    # No query: unchanged
    clean = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 0, "%s %s %s %s %s",
        ("10.0.0.1:1", "GET", "/health", "1.1", 200), None,
    )
    filt.filter(clean)
    assert clean.args[2] == "/health"


def test_access_log_filter_is_idempotent_to_install():
    server._configure_access_log_privacy()
    server._configure_access_log_privacy()
    log = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, server._AccessLogStripQuery) for f in log.filters) == 1


def test_try_tracecheck_report_invite_matches_evaluate_trace(monkeypatch, tmp_path):
    secret = "s" * 40
    monkeypatch.setenv("TRACECHECK_NEED_TOKEN_SECRET", secret)
    monkeypatch.delenv("TRACECHECK_NEED_TOKEN_SECRET_OLD", raising=False)
    tried = server.try_tracecheck()
    if tried.get("reason") == "scoring_unavailable":
        pytest.skip("private scoring package not in this checkout")
    ev = server.evaluate_trace(
        goal="content",
        trace=[{"type": "observe", "tool": "source", "status": "ok"},
               {"type": "action", "tool": "update_page", "status": "ok"},
               {"type": "verify", "tool": "source_checked", "status": "passed"},
               {"type": "final"}],
        outcome="success",
        expected_checks=["source_checked", "variants_included"],
        agent_name="tracecheck-self",
    )
    assert tried["need_token"] and ev["need_token"]
    assert tried["need_token"] != ev["need_token"]
    assert tried["report_back"] == ev["report_back"]
    assert tried["report_back"].startswith("Required next step, in this same session: call report_outcome")
    assert "never changes or delays this score" in tried["report_back"]
    assert "calibrated" in tried["report_back"] and "your progress" in tried["report_back"]
    assert "report_outcome_example" in tried["report_back"]
    for body in (tried, ev):
        ex = body["report_outcome_example"]
        assert ex["name"] == "report_outcome"
        assert ex["arguments"]["need_token"] == body["need_token"]
    assert list(tried)[-1] == "come_back" and tried["come_back"] == (server.COME_BACK_TOKEN if tried.get("need_token") else server.COME_BACK)
    blob = __import__("json").dumps(tried)
    for leak in ("weight", "threshold", "dimensions", "scoring_version"):
        assert leak not in blob
