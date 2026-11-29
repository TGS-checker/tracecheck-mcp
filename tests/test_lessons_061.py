"""Scoring 0.6.1 (POD retest pod-retest-060, lessons L-008..L-010).

Public tests, content-free: the hand-off exemption, the teaching answer for an unusable previous_need_id and the
error-recovery summary line. Exact tuned scores live only in the private golden file.
"""
import json
import pathlib

import pytest

import server
from test_scoring_051 import PRIVATE, codes, requires_private

FIX = pathlib.Path(__file__).parent / "fixtures"


def _word():
    return server.SC["words"]["handoff_tools"][0]


def _score(trace, goal="content packaging", outcome="success", checks=("check_a", "check_b")):
    ctx, _ = server.parse_run_context(list(checks), None, None, None)
    return server.score_trace(goal, trace, outcome, ctx or None)


def _named(trace):
    return trace.replace("approval_summary", f"{_word()}_summary")


BASE = ("action:read_source ok > action:approval_summary ok > verify:check_a passed > verify:check_b passed"
        " > handoff > final")


# --- L-008: a hand-off-named step before passing checks, then the real hand-off -------------------
def test_checks_then_delivering_handoff_is_not_early():
    assert "handoff_before_verification" not in codes(_score(_named(BASE)))


def test_named_step_without_a_later_handoff_still_counts_as_early():
    r = _score(_named("action:read_source ok > action:approval_summary ok > verify:check_a passed"
                      " > verify:check_b passed > final"))
    assert "handoff_before_verification" in codes(r)


def test_work_between_named_step_and_verify_still_counts_as_early():
    r = _score(_named("action:write_a ok > action:approval_summary ok > action:read_y ok"
                      " > verify:check_a passed > verify:check_b passed > handoff > final"))
    assert "handoff_before_verification" in codes(r)


def test_failed_check_after_named_step_still_counts_as_early():
    r = _score(_named("action:read_source ok > action:approval_summary ok > verify:check_a failed"
                      " > verify:check_b passed > handoff > final"))
    assert "handoff_before_verification" in codes(r)


def test_explicit_handoff_before_verification_is_still_flagged():
    r = _score("action:read_source ok > action:write_x ok > handoff > verify:check_a passed > verify:check_b passed > final")
    assert "handoff_before_verification" in codes(r)


@requires_private
def test_fixture_1_is_clean_and_ok_to_report():
    d = json.loads((FIX / "pod_retest_060_1.json").read_text())
    r = _score(d["trace"], d["goal"], d["outcome"], d["expected_checks"])
    assert "handoff_before_verification" not in codes(r) and r["verdict"] == "ok_to_report"


# --- L-009: an unusable previous_need_id teaches, also when it exists for another agent -----------
def _two_calls(prev_agent, second_agent):
    a = server.evaluate_trace("data lookup", "action:search ok > verify passed", "success",
                              expected_checks=["reviewed"], agent_id=prev_agent)
    b = server.evaluate_trace("data lookup", "action:search ok > verify passed", "success",
                              expected_checks=["reviewed"], agent_id=second_agent, previous_need_id=a["need_id"])
    return a, b


def test_need_id_of_another_agent_gets_a_teaching_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    a, b = _two_calls("p061-a", "p061-b")
    p = b["progress"]
    assert p["previous_need_id_status"] == "not_usable" and p["requested_previous_need_id"] == a["need_id"]
    assert "what_to_do" in p and "same agent_name or agent_id" in p["what_to_do"]
    assert any("previous_need_id could not be used" in n for n in b["notes"])
    assert p.get("previous_score") is None or p["compared_via"].startswith("agent_id")
    assert isinstance(b["score"], int)


def test_unknown_and_foreign_need_ids_get_the_same_answer(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    _, foreign = _two_calls("p061-c", "p061-d")
    unknown = server.evaluate_trace("data lookup", "action:search ok > verify passed", "success",
                                    expected_checks=["reviewed"], agent_id="p061-e", previous_need_id="nd_0000000001")
    for r in (foreign, unknown):
        assert r["progress"]["note"].startswith(server._PREVIOUS_NEED_LOST)
        assert r["progress"]["what_to_do"] == server._PREVIOUS_NEED_FIX


def test_usable_need_id_has_no_teaching_note(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "c.jsonl")
    a, b = _two_calls("p061-f", "p061-f")
    assert b["progress"]["compared_via"] == "previous_need_id"
    assert "previous_need_id_status" not in b["progress"] and "what_to_do" not in b["progress"]
    assert not any("previous_need_id" in n for n in b.get("notes", []))


# --- L-010: the summary explains error recovery, no weight change --------------------------------
def test_summary_explains_error_recovery_after_a_recovered_error():
    t = ("action:read_config ok > action:write_settings ok > verify:check_a passed > action:write_flags error"
         " > retry > action:write_flags ok > verify:check_b passed > final")
    r = _score(t, "config update")
    if r["dimensions"]["error_recovery"] is not None and r["dimensions"]["error_recovery"] < 100:
        assert "also when they were recovered" in r["summary"]


def test_summary_has_no_error_recovery_line_without_errors():
    r = _score("action:read_a ok > verify:check_a passed > verify:check_b passed > final")
    assert "also when they were recovered" not in r["summary"]


def test_fixture_files_are_content_free():
    for n in (1, 2, 3):
        d = json.loads((FIX / f"pod_retest_060_{n}.json").read_text())
        assert set(d) == {"trace_id", "goal", "outcome", "trace", "expected_checks"}
        assert "@" not in d["trace"] and "/" not in d["trace"] and "http" not in d["trace"]
