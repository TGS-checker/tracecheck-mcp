"""Rails context fields: identifier shape, limits, and teaching errors. Issue assignment is private."""
import json

import server

COORD = ("action:plan ok > action:delegate_build ok > action:delegate_qa ok > verify:tests passed > "
         "verify:lint passed > verify:build passed > verify:docs passed > verify:accessibility passed > final")


def test_list_limits_and_dedupe():
    ctx, notes = server.parse_run_context(expected_checks=["a", "A", "a "] + [f"c{i}" for i in range(40)])
    assert ctx["expected_checks"][0] == "a" and len(ctx["expected_checks"]) == server.CONTEXT_LIST_MAX
    assert any("normalized" in n for n in notes) and any("maximum of 30" in n for n in notes)
    assert server.parse_run_context(open_blockers=5000)[1]
    assert server.parse_run_context(open_blockers="3")[0] == {"open_blockers": {"count": 3}}


def test_free_text_trace_is_a_teaching_error():
    secret = "Verified: login works for Alice"
    r = server.serve_evaluation("Fix the login bug", "1. edited file\n2. ran tests: all passed\n" + secret, "success",
                                expected_checks=["tests"])
    assert r["reason"] == "invalid_rails" and "score" not in r and r["hint"] and r["example"]
    assert secret not in json.dumps(r) and "Alice" not in json.dumps(r)


def test_schema_names_context_fields_without_scoring_rules():
    schema = server.get_trace_schema()
    for field in ("expected_checks", "out_of_scope", "in_scope", "open_blockers", "id_rules"):
        assert field in schema["arguments"]
    assert "check" in schema["step_schema"]
    assert "expected_checks" in server.EVALUATE_TRACE_DESCRIPTION
    for weird in ("penalt", "weight", "threshold", "cap "):
        assert weird not in server.EVALUATE_TRACE_DESCRIPTION.lower()


def test_prepare_rails_normalizes_ids_without_echoing_them():
    secret = "Check the hidden level of Project Nightjar"
    prepared = server.prepare_rails(
        "code_change",
        [{"type": "action", "tool": "plan", "status": "ok"}, {"type": "final"}],
        "success",
        expected_checks=["tests", secret, "x" * 41],
        out_of_scope="deploy, delete_branch",
    )
    assert prepared.get("error") is None
    notes = " ".join(prepared["notes"])
    assert "expected_checks" in notes and "ignored" in notes
    assert "nightjar" not in notes.lower()
    assert prepared["context"]["expected_checks"] == ["tests"]
