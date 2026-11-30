"""Signed follow-up token (need_token): links a follow-up check without server-side storage, even after a restart."""
import base64
import json

import pytest

import server

SECRET = "t" * 40
MEM = {"need_id": "nd_0123456789", "agent_id": "ag_abcdefabcdef", "category": "scheduled_work", "score": 90,
       "codes": ["expected_check_unconfirmed"], "fix_ids": ["fix_record_check_status"]}
RAILS = {
    "goal": "scheduled_work",
    "trace": [{"type": "action", "tool": "schedule", "status": "ok"},
              {"type": "verify", "tool": "slots_filled", "status": "passed"}, {"type": "final"}],
    "outcome": "success",
    "expected_checks": ["slots_filled"],
    "agent_name": "token-test-agent",
}


@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setenv("TRACECHECK_NEED_TOKEN_SECRET", SECRET)
    monkeypatch.delenv("TRACECHECK_NEED_TOKEN_SECRET_OLD", raising=False)


def test_round_trip(secret):
    tok = server.issue_need_token(MEM, now=1_000_000)
    mem, why = server.verify_need_token(tok, now=1_000_000 + 3600)
    assert why == "" and mem["need_id"] == MEM["need_id"] and mem["score"] == 90 and mem["codes"] == MEM["codes"]


def test_token_carries_no_content_fields(secret):
    tok = server.issue_need_token(MEM, now=1_000_000)
    body = tok.split(".")[1]
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert set(payload) == {"n", "a", "c", "s", "k", "f", "t"}


def test_expired_tampered_and_malformed_are_rejected(secret):
    tok = server.issue_need_token(MEM, now=1_000_000)
    assert server.verify_need_token(tok, now=1_000_000 + server.NEED_TOKEN_TTL + 1) == (None, "expired")
    head, body, sig = tok.split(".")
    other = server.issue_need_token(dict(MEM, score=99), now=1_000_000).split(".")[1]
    assert server.verify_need_token(f"{head}.{other}.{sig}")[1] == "signature"
    for bad in ("", "nt1.", "nope", "nt1.x.y", 42, "nt1." + "a" * 3000):
        assert server.verify_need_token(bad)[0] is None


def test_rotation_accepts_old_key(monkeypatch):
    monkeypatch.setenv("TRACECHECK_NEED_TOKEN_SECRET", "o" * 40)
    tok = server.issue_need_token(MEM, now=1_000_000)
    monkeypatch.setenv("TRACECHECK_NEED_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRACECHECK_NEED_TOKEN_SECRET_OLD", "o" * 40)
    assert server.verify_need_token(tok, now=1_000_001)[1] == ""


def test_disabled_without_secret(monkeypatch):
    monkeypatch.delenv("TRACECHECK_NEED_TOKEN_SECRET", raising=False)
    monkeypatch.delenv("TRACECHECK_NEED_TOKEN_SECRET_OLD", raising=False)
    assert server.issue_need_token(MEM) is None
    assert server.verify_need_token("nt1.a.b") == (None, "disabled")


def _scored(r):
    if r.get("reason") == "scoring_unavailable":
        pytest.skip("private scoring package not installed")
    return r


def test_follow_up_links_after_memory_is_cleared(secret):
    first = _scored(server.evaluate_trace(**RAILS))
    assert first["need_token"].startswith("nt1.")
    server._NEED_MEMORY.clear()
    server._AGENT_LAST.clear()  # what a restart does
    second = server.evaluate_trace(**RAILS, previous_need_token=first["need_token"], previous_rating=4)
    assert second["previous_linked"] is True and second["linked_need_id"] == first["need_id"]
    assert second["progress"]["compared_via"] == "previous_need_token"
    assert second["progress"]["previous_score"] == first["score"]


def test_invalid_token_is_a_teaching_error_without_echo(secret):
    _scored(server.evaluate_trace(**RAILS))
    bad = "nt1.eyJuIjoibmRfMCJ9.AAAA"
    r = server.evaluate_trace(**RAILS, previous_need_token=bad)
    assert "score" not in r and r.get("reason") == "invalid_need_token" and r.get("hint")
    assert bad not in json.dumps(r)


def test_token_of_another_agent_is_rejected_like_an_invalid_one(secret):
    first = _scored(server.evaluate_trace(**RAILS))
    r = server.evaluate_trace(**dict(RAILS, agent_name="someone-else"), previous_need_token=first["need_token"])
    assert "score" not in r and r.get("reason") == "invalid_need_token"


def test_in_memory_previous_need_id_still_works(secret):
    first = _scored(server.evaluate_trace(**RAILS))
    second = server.evaluate_trace(**RAILS, previous_need_id=first["need_id"])
    assert second["previous_linked"] is True and second["progress"]["compared_via"] == "previous_need_id"


def test_a2a_mapping_accepts_the_token(secret):
    first = _scored(server.evaluate_trace(**RAILS))
    server._NEED_MEMORY.clear()
    r = server._serve_from_mapping(dict(RAILS, previousNeedToken=first["need_token"]), {})
    assert r["previous_linked"] is True and not any("unknown field" in n for n in r.get("notes", []))
