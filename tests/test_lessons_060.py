"""0.6.0: lessons L-001..L-007 from POD's 2026-11-28 batch, the delegate step and the goal hint.

Behaviour only (codes, order, verdict). Exact tuned scores live in the private golden file."""
import json
import pathlib

import server

FIX = pathlib.Path(__file__).resolve().parent / "fixtures"


def run_fixture(name):
    d = json.loads((FIX / f"{name}.json").read_text())
    ctx, _ = server.parse_run_context(d.get("expected_checks"), None, None, d.get("open_blockers"))
    return server.score_trace(d["goal"], d["trace"], d["outcome"], ctx or None)


def codes(r):
    return [i["code"] for i in r["issues"]]


def test_l001_handoff_over_a_failed_or_partial_check_is_flagged_also_when_failed():
    r = run_fixture("pod_20261128_1")
    assert "handoff_before_verification" in codes(r)


def test_l002_repeated_retry_without_change():
    r = run_fixture("pod_20261128_1")
    assert "repeated_retry_without_change" in codes(r)
    assert any(s["id"] == "fix_change_approach" for s in server.score_trace(
        "code change", "action:edit ok > verify:tests failed > retry:edit ok > verify:tests failed > retry:edit ok > "
        "verify:tests failed > final", "failed")["suggestions"])


def test_l002_a_change_of_approach_is_not_a_repeat():
    changed = ("action:edit ok > verify:tests failed > retry:edit ok > verify:tests failed > fallback:rewrite ok > "
               "verify:tests failed > retry:patch ok > verify:tests failed > final")
    assert "repeated_retry_without_change" not in codes(server.score_trace("code change", changed, "failed"))


def test_l003_failed_outcome_lowers_goal_alignment():
    trace = "action:search ok > action:fetch ok > verify passed > handoff:owner ok"
    ok = server.score_trace("data lookup", trace, "partial")
    failed = server.score_trace("data lookup", trace, "failed")
    assert failed["dimensions"]["goal_alignment"] < ok["dimensions"]["goal_alignment"]


def test_l004_the_answer_to_a_handoff_is_an_outcome_not_an_unrecovered_error():
    r = run_fixture("pod_20261128_1")
    assert "unrecovered_error" not in codes(r)
    plain = server.score_trace("booking", "action:search ok > action:reserve error > final", "failed")
    assert "unrecovered_error" in codes(plain)  # a real error is still flagged


def test_l005_low_check_coverage_is_named_for_an_honest_partial():
    six = ["a1", "a2", "a3", "a4", "a5", "a6"]
    r = server.score_trace("code change", "action:edit ok > verify:a1 passed > final", "partial",
                           {"expected_checks": six, "open_blockers": {"count": 5, "ids": six[1:]}})
    assert "low_check_coverage" in codes(r)
    assert any(s["id"] == "fix_plan_open_checks" for s in r["suggestions"])
    full = server.score_trace("code change", "action:edit ok > " + " > ".join(f"verify:{c} passed" for c in six) + " > final",
                              "success", {"expected_checks": six})
    assert "low_check_coverage" not in codes(full)


def test_l006_plan_approval_before_any_write_is_not_handoff_before_verification():
    r = run_fixture("pod_20261128_3")
    assert codes(r) == ["missing_verification"]
    # a hand-off after the work, with nothing verified, is still flagged
    assert "handoff_before_verification" in codes(run_fixture("pod_media_handoff"))


def test_l007_schedule_change_is_planning_not_booking():
    tax = server.goal_taxonomy("schedule change")
    assert tax["category"] == "planning" and tax["confidence"] in ("high", "medium")
    assert server.goal_taxonomy("scheduled batch work")["category"] == "scheduled_work"
    assert server.goal_taxonomy("booking")["category"] == "booking"
    r = run_fixture("pod_20261128_3")
    texts = " ".join(s.get("what_to_verify", "") for s in r["suggestions"])
    assert "booking" not in texts.lower()


def test_unknown_goal_is_a_teaching_error_and_a_listed_slug_is_scored():
    r = server.serve_evaluation("xyzzy", "action:a ok > verify passed > final", "success",
                                expected_checks=["reviewed"], agent_name="pytest-060")
    assert r["reason"] == "invalid_rails" and "score" not in r and r["hint"] and r["example"]
    assert "xyzzy" not in json.dumps(r)
    clear = server.serve_evaluation("code change", "action:a ok > verify:reviewed passed > final", "success",
                                    expected_checks=["reviewed"], agent_name="pytest-060")
    assert "goal_hint" not in clear and clear["task_type"]["category"] == "code_change"


def test_ambiguous_goal_names_both_types_in_the_hint():
    hint = server.goal_hint("book data")
    assert hint and "data lookup" in hint and "booking" in hint


def test_delegate_step_type_and_unverified_delegation():
    steps = server._parse_steps("action:plan ok > delegate:builder ok > final")
    assert steps[1]["type"] == "delegate"
    r = server.score_trace("code change", "action:plan ok > delegate:builder ok > final", "success")
    assert "delegated_without_verification" in codes(r)
    ok = server.score_trace("code change", "action:plan ok > subagent:builder ok > verify:tests passed > final", "success")
    assert "delegated_without_verification" not in codes(ok)
    fix = next(s for s in r["suggestions"] if s["id"] == "fix_verify_delegate_result")
    assert "verify" in fix["text"]


def test_new_codes_are_documented():
    root = pathlib.Path(__file__).resolve().parent.parent
    spec = (root / "SPEC.md").read_text()
    for code in ("low_check_coverage", "repeated_retry_without_change", "delegated_without_verification"):
        assert f"`{code}`" in spec and f"`{server.ISSUES[code][1]}`" in spec


def test_pod_dogfood_is_internal_prod_and_kept_apart():
    assert server.agent_kind("pod-dogfood", None) == "internal_prod"
    assert server.agent_kind("pod-fixture-geldverdiener", None) == "own_test"
    assert server.agent_kind("pod-geldverdiener", None) == "reviewer"
    assert server.agent_kind("tracecheck-selftest", None) == "own_test"
    assert server.agent_kind("tracecheck-try-demo", None) == "own_test"
    assert server._ORIGIN_BY_KIND[server.agent_kind("tracecheck-try-demo", "Mozilla/5.0")] == "synthetic"


def test_own_dogfood_name_is_internal_prod_not_a_test_or_external():
    assert server.agent_kind("tracecheck-dogfood-self", None) == "internal_prod"
    assert server.agent_kind("tracecheck-dogfood-weekly", None) == "internal_prod"
    assert server.agent_kind("pod-dogfood-geldverdiener", None) == "internal_prod"
    assert server.agent_kind("tracecheck-selftest-golden", None) == "own_test"
    assert server.agent_kind("some-other-agent", None) == "agent"
