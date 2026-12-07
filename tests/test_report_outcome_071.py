"""0.7.1 report_outcome: one entry point for direct feedback from the caller, keyed by need_token. Never changes a score."""
import io
import json
import time

import pytest
from starlette.testclient import TestClient

import server

SECRET = "t" * 40
RAILS = {
    "goal": "code_change",
    "trace": [{"type": "action", "tool": "edit_file", "status": "ok"},
              {"type": "verify", "tool": "tests", "status": "passed"}, {"type": "final"}],
    "outcome": "success",
    "expected_checks": ["tests"],
    "agent_name": "report-test-agent",
}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TRACECHECK_NEED_TOKEN_SECRET", SECRET)
    monkeypatch.delenv("TRACECHECK_NEED_TOKEN_SECRET_OLD", raising=False)
    server._REPORTS.clear()
    server._RATE.clear()
    stream = io.StringIO()
    monkeypatch.setattr(server, "_CALL_STREAM", stream)
    return stream


def _check(agent="report-test-agent", **over):
    data = dict(RAILS, agent_name=agent, **over)
    r = server.serve_evaluation(data["goal"], data["trace"], data["outcome"], agent_name=data["agent_name"],
                                expected_checks=data["expected_checks"])
    if r.get("reason") == "scoring_unavailable":
        pytest.skip("private scoring package not installed")
    return r


_N = [0]


def _minted(agent="report-test-agent", verdict="report_partial", score=84, client=None, agent_id=None):
    """A real signed token without scoring (public CI has no private package)."""
    _N[0] += 1
    mem = {"need_id": f"nd_{_N[0]:010x}", "agent_id": server.derive_agent_id(agent_id, agent, client or {})[0], "category": "code_change",
           "score": score, "codes": [], "fix_ids": [], "verdict": verdict}
    return {"need_token": server.issue_need_token(mem), "need_id": mem["need_id"], "verdict": verdict, "score": score}


def _lines(stream):
    marker = server.log_line_prefix("outcome") + " "
    return [json.loads(l[len(marker):]) for l in stream.getvalue().splitlines() if l.startswith(marker)]


def test_report_back_wording_and_ready_made_example():
    """Wording and example helper: no scoring package needed (public CI)."""
    text = server.REPORT_BACK
    assert text.startswith("Required next step, in this same session: call report_outcome")
    assert "Optional," not in text and "optionally" not in text.lower()
    assert "never changes or delays this score" in text
    assert "calibrated" in text and "your progress" in text and "next score gets better" in text
    assert "One call, no text" in text
    assert "how we score" not in text.lower() and "weight" not in text.lower()
    tok = "nt_example_token_value"
    ex = server.report_outcome_example(tok)
    assert ex == {"name": "report_outcome", "arguments": {"need_token": tok, "verdict_fair": "fair",
                                                           "usefulness": 4, "outcome": "done"}}
    assert (text + server.REPORT_BACK_EXAMPLE_NOTE).endswith("set the values that apply.")
    assert "Required follow-up" in server.REPORT_OUTCOME_DESCRIPTION
    assert "never changes or delays a score" in server.REPORT_OUTCOME_DESCRIPTION


def test_report_back_fields_are_ordered_without_scorer(env):
    """The scored-result fields, built without the private package."""
    result = {
        "score": 40, "verdict": "fix_first",
        "issues": [{"code": "missing_verification", "text": "Add a check."}],
        "suggestions": [{"id": "fix_add_verification", "text": "Verify the result."}],
        "summary": "Score 40 for content.",
    }
    out = server._with_return_invitation(server.enrich_result(
        result, goal="content", agent_id="ag_deadbeef0001", optional={}, notes=[]))
    assert out["report_back"].startswith("Required next step, in this same session: call report_outcome")
    assert "never changes or delays this score" in out["report_back"]
    assert "calibrated" in out["report_back"] and "your progress" in out["report_back"]
    assert out["need_token"]
    ex = out["report_outcome_example"]
    assert ex["name"] == "report_outcome" and ex["arguments"]["need_token"] == out["need_token"]
    assert "report_outcome_example" in out["report_back"]
    assert out["rating_request"].startswith("Optional:")
    assert out["come_back"] == (server.COME_BACK_TOKEN if out.get("need_token") else server.COME_BACK)
    keys = list(out)
    assert keys.index("need_token") < keys.index("report_outcome_example") < keys.index("report_back") < keys.index("rating_request")
    assert keys[-1] == "come_back"
    text = server._caller_text(out)
    assert text.endswith(out["come_back"])


def test_every_evaluate_response_has_report_back_line(env):
    r = _check()
    assert r["report_back"].startswith("Required next step, in this same session: call report_outcome")
    assert "never changes or delays this score" in r["report_back"]
    assert "calibrated" in r["report_back"] and "your progress" in r["report_back"]
    assert r["need_token"]
    ex = r["report_outcome_example"]
    assert ex["name"] == "report_outcome" and ex["arguments"]["need_token"] == r["need_token"]
    assert "report_outcome_example" in r["report_back"]
    # rating_request remains a lighter optional channel and must not replace the report_outcome ask
    assert r["rating_request"].startswith("Optional:")
    assert r["come_back"] == (server.COME_BACK_TOKEN if r.get("need_token") else server.COME_BACK)
    keys = list(r)
    assert keys.index("need_token") < keys.index("report_outcome_example") < keys.index("report_back") < keys.index("rating_request")
    assert keys[-1] == "come_back"


def test_feedback_right_after_check_is_recorded_and_logged(env):
    r = _minted()
    resp = server.serve_report_outcome({"need_token": r["need_token"], "verdict_fair": "too_strict", "usefulness": 4,
                                        "feedback_code": "flagged_a_non_problem", "agent_name": "report-test-agent"})
    assert resp["recorded"] is True and resp["need_id"] == r["need_id"]
    assert resp["what_was_recorded"] == {"verdict_fair": "too_strict", "usefulness": 4, "feedback_code": "flagged_a_non_problem"}
    assert "label_strength" not in resp and "does not change any score" in resp["note"]
    (e,) = _lines(env)
    assert e["source"] == "caller" and e["event_type"] == "outcome" and e["verdict_at_check"] == r["verdict"]
    assert e["score_at_check"] == r["score"] and "log_dropped" not in e and e["usefulness"] == 4


def test_outcome_with_ci_hash_later_is_tier_a(env):
    r = _minted()
    later = time.time() + 7200
    resp = server.serve_report_outcome({"need_token": r["need_token"], "outcome": "done", "evidence_source": "ci",
                                        "evidence_hash": "A" * 64, "agent_name": "report-test-agent"}, now=later)
    assert resp["recorded"] and resp["label_strength"].startswith("strong")
    e = _lines(env)[-1]
    assert e["label_tier"] == "A" and e["evidence_hash_prefix"] == "a" * 12 and "evidence_hash" not in e


def test_immediate_self_report_is_weak_with_tip(env):
    r = _minted()
    resp = server.serve_report_outcome({"need_token": r["need_token"], "outcome": "done", "evidence_source": "agent_self",
                                        "agent_name": "report-test-agent"})
    assert resp["label_strength"] == "the agent's own word" and "tip" in resp


@pytest.mark.parametrize("args,reason", [
    ({"verdict_fair": "fair"}, "need_token_required"),
    ({"need_token": "x"}, "signal_required"),
    ({"need_token": "nt1.bad.sig", "usefulness": 3}, "invalid_need_token"),
    ({"verdict_fair": "fair", "note": "customer Jan said ok"}, "free_text_not_accepted"),
    ({"verdict_fair": "fair", "colour": "red"}, "unknown_argument"),
    ({"verdict_fair": "maybe"}, "invalid_verdict_fair"),
    ({"usefulness": 9}, "invalid_usefulness"),
    ({"usefulness": True}, "invalid_usefulness"),
    ({"feedback_code": "great"}, "invalid_feedback_code"),
    ({"outcome": "yes"}, "invalid_outcome"),
    ({"outcome": "done", "evidence_hash": "the log says PASS"}, "invalid_evidence_hash"),
    ({"outcome": "done", "evidence_source": "my_friend"}, "invalid_evidence_source"),
    ({"outcome": "done", "reason_code": "because"}, "invalid_reason_code"),
    ({"evidence_source": "ci", "usefulness": 3}, "outcome_required"),
])
def test_errors_teach_and_record_nothing(env, args, reason):
    r = _minted()
    a = dict(args, agent_name="report-test-agent")
    if "need_token" not in args and reason != "need_token_required":
        a["need_token"] = r["need_token"]
    resp = server.serve_report_outcome(a)
    assert resp["reason"] == reason and resp["recorded"] is False and "Nothing was recorded" in resp["error"]
    assert resp["hint"] and resp["example"]["name"] == "report_outcome"
    assert "Jan" not in json.dumps(resp) and "PASS" not in json.dumps(resp)
    assert _lines(env) == []


def test_other_agent_cannot_report(env):
    r = _minted()
    resp = server.serve_report_outcome({"need_token": r["need_token"], "verdict_fair": "fair", "agent_name": "someone-else"})
    assert resp["reason"] == "agent_mismatch" and _lines(env) == []


def test_expired_token(env):
    r = _minted()
    resp = server.serve_report_outcome({"need_token": r["need_token"], "usefulness": 2, "agent_name": "report-test-agent"},
                                       now=time.time() + 8 * 86400)
    assert resp["reason"] == "invalid_need_token"


def test_two_corrections_then_stop_and_track_record(env):
    r = _minted()
    for i in range(3):
        resp = server.serve_report_outcome({"need_token": r["need_token"], "outcome": "not_done",
                                            "agent_name": "report-test-agent"})
        assert resp["revision"] == i
    resp = server.serve_report_outcome({"need_token": r["need_token"], "outcome": "done", "agent_name": "report-test-agent"})
    assert resp["reason"] == "outcome_already_reported"
    r2 = _minted()
    resp = server.serve_report_outcome({"need_token": r2["need_token"], "outcome": "done", "verdict_fair": "fair",
                                        "agent_name": "report-test-agent"})
    tr = resp["your_track_record"]
    assert tr["checks_reported"] == 2 and tr["verdict_fair"]["fair"] == 1
    assert r["verdict"] == r2["verdict"]
    key = "ok_to_report_then_done" if r["verdict"] == "ok_to_report" else "flagged_then_not_done"
    assert tr[key] == ("1/2" if key == "ok_to_report_then_done" else "1/2")


def test_report_never_changes_a_later_score(env):
    before = _check()
    server.serve_report_outcome({"need_token": before["need_token"], "verdict_fair": "too_lenient", "outcome": "not_done",
                                 "agent_name": "report-test-agent"})
    after = _check()
    assert (after["score"], after["verdict"], [i["code"] for i in after["issues"]]) == \
           (before["score"], before["verdict"], [i["code"] for i in before["issues"]])


def test_old_token_without_verdict_still_works(env):
    mem = {"need_id": "nd_0123456789", "agent_id": server.derive_agent_id(None, "report-test-agent", {})[0],
           "category": "code_change", "score": 90, "codes": [], "fix_ids": []}
    tok = server.issue_need_token(mem)
    resp = server.serve_report_outcome({"need_token": tok, "usefulness": 5, "agent_name": "report-test-agent"})
    assert resp["recorded"] and _lines(env)[-1]["verdict_at_check"] is None


def test_own_test_names_log_as_synthetic(env):
    r = _minted(agent="tracecheck-selftest-report")
    server.serve_report_outcome({"need_token": r["need_token"], "usefulness": 3, "agent_name": "tracecheck-selftest-report"})
    assert _lines(env)[-1]["origin"] == "synthetic"


def _mcp_result(j):
    res = j["result"]
    if isinstance(res.get("structuredContent"), dict):
        sc = res["structuredContent"]
        return sc.get("result", sc)
    return json.loads(res["content"][0]["text"])


def _client():
    c = TestClient(server.build_http_app()[0])
    c.__enter__()
    return c


def test_mcp_tool_listed_and_callable_over_http(env):
    c = _client()
    h = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
    ev = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": "evaluate_trace", "arguments": RAILS}}).json()
    res = _mcp_result(ev) if not ev["result"].get("isError") else {}
    if "score" in res:
        assert isinstance(res["score"], int) and res["verdict"] and res["report_back"]
        assert res["report_outcome_example"]["arguments"]["need_token"] == res["need_token"]
        assert res["come_back"] == (server.COME_BACK_TOKEN if res.get("need_token") else server.COME_BACK)
    else:  # public CI: no private scoring package, so report on a minted token (explicit agent_id: client-independent)
        res = _minted(agent=RAILS["agent_name"], agent_id="report-mcp-id")
        res["agent_id"] = "report-mcp-id"
    rep = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
        "name": "report_outcome", "arguments": {"need_token": res["need_token"], "verdict_fair": "fair", "usefulness": 5, "outcome": "done",
                                                "agent_name": RAILS["agent_name"],
                                                **({"agent_id": res["agent_id"]} if res.get("agent_id") == "report-mcp-id" else {})}}}).json()
    out = _mcp_result(rep)
    assert out["recorded"] is True and _lines(env)[-1]["transport"] in ("http", "streamable-http", None)
    bad = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "report_outcome", "arguments": {"need_token": res["need_token"], "agent_name": RAILS["agent_name"]}}}).json()
    assert bad["result"]["isError"] is True and "signal_required" in json.dumps(bad)


@pytest.mark.parametrize("path,jsonrpc", [("/a2a/message:send", False), ("/a2a", True)])
def test_a2a_report_both_bindings(env, path, jsonrpc):
    c = _client()

    def send(data, i):
        msg = {"role": "ROLE_USER", "messageId": f"m{i}", "parts": [{"data": data}]}
        body = {"jsonrpc": "2.0", "id": i, "method": "message/send", "params": {"message": msg}} if jsonrpc else {"message": msg}
        j = c.post(path, json=body).json()
        reply = j["result"] if jsonrpc else j["message"]
        reply = reply.get("message", reply)
        return next(p["data"] for p in reply["parts"] if "data" in p)

    ev = send(RAILS, 1)
    if ev.get("reason") == "scoring_unavailable":  # public CI: no private scoring package
        ev = _minted(agent=RAILS["agent_name"], client={"user_agent": "testclient"})
    else:
        assert isinstance(ev["score"], int) and ev["verdict"] and ev["suggestions"] is not None and ev["report_back"]
        assert ev["report_outcome_example"]["arguments"]["need_token"] == ev["need_token"]
        assert ev["come_back"] == (server.COME_BACK_TOKEN if ev.get("need_token") else server.COME_BACK)
    rep = send({"need_token": ev["need_token"], "usefulness": 4, "outcome": "partial", "agent_name": RAILS["agent_name"]}, 2)
    assert rep["recorded"] is True and rep["what_was_recorded"]["outcome"] == "partial"
    err = send({"need_token": ev["need_token"], "agent_name": RAILS["agent_name"], "usefulness": 0}, 3)
    assert err["reason"] == "invalid_usefulness"


@pytest.mark.parametrize("path", ["/.well-known/agent-card", "/agent.json", "/a2a/agent-card.json",
                                  "/.well-known/a2a/agent-card.json", "/.well-known/agent-card.json"])
def test_card_aliases_serve_the_card(env, path):
    c = _client()
    r = c.get(path)
    assert r.status_code == 200 and r.json()["name"] == "TraceCheck"
    assert {s["id"] for s in r.json()["skills"]} >= {"evaluate_trace", "report_outcome"}


def test_outcome_log_allowlist_drops_unknown_and_bad_values():
    e = server.validate_outcome_entry({"event_type": "outcome", "source": "caller", "usefulness": 9, "secret": "x"})
    assert e["usefulness"] is None and "secret" not in e and set(e["log_dropped"]) == {"secret", "usefulness"}
