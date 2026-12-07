"""Release 0.7.9: the feedback step is required, worded as the caller's own gain, and always carried by the answer.

Scoring pin is 0.6.8. The score is never blocked, changed or delayed by feedback."""
import io
import json
import pathlib
import re

import pytest

import server

ROOT = pathlib.Path(__file__).resolve().parent.parent
SECRET = "u" * 40
SURFACE_FILES = ("llms.txt", "agent-card.json", "README.md", "docs/integrations/claude.md", "docs/integrations/crewai.md",
                 "docs/integrations/langchain.md", "docs/integrations/openai-agents.md")
# Internal names that must never reach an agent-read or builder-read surface. Built at runtime: this file is not a hit.
INTERNAL_NEEDLES = ("TRACECHECK" + "_", "srv" + "-", ".json" + "l", "/mnt" + "/", "/var" + "/", "config" + "_sha", "scoring" + ".json",
                    "secret " + "file", "Render " + "logs", "weights", "threshold")


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TRACECHECK_NEED_TOKEN_SECRET", SECRET)
    monkeypatch.delenv("TRACECHECK_NEED_TOKEN_SECRET_OLD", raising=False)
    server._REPORTS.clear()
    server._RATE.clear()
    server._NEED_MEMORY.clear()
    monkeypatch.setattr(server, "_CALL_STREAM", io.StringIO())
    monkeypatch.setattr(server, "_OUTCOME_STREAM", io.StringIO(), raising=False)


@pytest.fixture
def no_token_env(env, monkeypatch):
    monkeypatch.delenv("TRACECHECK_NEED_TOKEN_SECRET", raising=False)


def _result(agent_name="report-test-agent", agent_id=None, now_issue=True):
    base = {"score": 40, "verdict": "fix_first",
            "issues": [{"code": "missing_verification", "text": "Add a check."}],
            "suggestions": [{"id": "fix_add_verification", "text": "Verify the result."}], "summary": "Score 40 for content."}
    optional = {"agent_id": agent_id} if agent_id else {}
    aid = server.derive_agent_id(agent_id, agent_name, {})[0]
    out = server.enrich_result(base, goal="content", agent_id=aid, optional=optional, notes=[])
    server._example_identity(out, optional, agent_name)
    return server._with_return_invitation(out)


def test_version_pins():
    assert server.VERSION == "0.7.9"
    assert server.SCORING_VERSION == "0.6.8"
    assert json.loads((ROOT / "agent-card.json").read_text())["version"] == "0.7.9"
    assert json.loads((ROOT / "server.json").read_text())["version"] == "0.7.9"
    assert 'version = "0.7.9"' in (ROOT / "pyproject.toml").read_text()


def test_evaluate_description_puts_the_required_step_first_with_the_agents_gain():
    d = server.EVALUATE_TRACE_DESCRIPTION
    first = d.split("\n\n")[0]
    assert first.startswith("REQUIRED, in this same session")
    for needle in ("report_outcome", "need_token", "report_outcome_example", "calibrated", "your progress",
                   "your next score gets better", "never changes or delays this score"):
        assert needle in first, needle
    assert "optional" not in first.lower()
    # first-call CTA and the need_id fallback stay on the sign
    assert "try_tracecheck" in d and "its need_id" in d
    for field in ("report_back", "report_outcome_example", "come_back"):
        assert field in d.split("RETURNS:")[1]


@pytest.mark.parametrize("name,text", [
    ("evaluate_trace", server.EVALUATE_TRACE_DESCRIPTION), ("report_outcome", server.REPORT_OUTCOME_DESCRIPTION),
    ("try_tracecheck", server.TRY_TRACECHECK_DESCRIPTION), ("instructions", server.mcp.instructions or ""),
    ("report_back", server.REPORT_BACK), ("report_back_need_id", server.REPORT_BACK_NEED_ID),
    ("come_back", server.COME_BACK), ("come_back_token", server.COME_BACK_TOKEN), ("come_back_error", server.COME_BACK_ERROR),
    ("try_next_step", server.TRY_NEXT_STEP)])
def test_new_agent_texts_name_no_internals_and_no_method(name, text):
    for needle in INTERNAL_NEEDLES:
        assert needle.lower() not in text.lower(), (name, needle)


def test_the_required_step_never_blocks_the_score():
    for text in (server.REPORT_BACK, server.REPORT_BACK_NEED_ID):
        assert "never changes or delays this score" in text
        assert "optional" not in text.lower() and "optionally" not in text.lower()
    assert "never changes or delays" in server.EVALUATE_TRACE_DESCRIPTION


def test_every_scored_answer_has_report_back_example_and_ends_with_report_outcome(env):
    out = _result(agent_name="agent-with-a-name")
    assert out["need_token"]
    assert out["report_back"] == server.REPORT_BACK + server.REPORT_BACK_EXAMPLE_NOTE
    args = out["report_outcome_example"]["arguments"]
    assert args["need_token"] == out["need_token"] and args["agent_name"] == "agent-with-a-name"
    assert out["come_back"] == server.COME_BACK_TOKEN
    assert out["come_back"].endswith("then call report_outcome.")
    assert list(out)[-1] == "come_back"
    assert server._caller_text(out).endswith(server.COME_BACK_TOKEN)


def test_without_a_token_the_need_id_stands_in(no_token_env):
    out = _result(agent_name="agent-no-token")
    assert "need_token" not in out
    assert out["report_back"] == server.REPORT_BACK_NEED_ID
    args = out["report_outcome_example"]["arguments"]
    assert args["need_id"] == out["need_id"] and "need_token" not in args
    assert out["come_back"] == server.COME_BACK and out["come_back"].endswith("then call report_outcome.")
    assert "need_id" in server.COME_BACK


def test_example_repeats_the_callers_own_identifier_only():
    base = server.enrich_result({"score": 80, "verdict": "ok_to_report", "issues": [], "suggestions": [], "summary": "ok"},
                                goal="content", agent_id="ag_x", optional={}, notes=[])
    server._example_identity(base, {"agent_id": "my-own-id"}, "named")
    assert base["report_outcome_example"]["arguments"]["agent_id"] == "my-own-id"
    assert "agent_name" not in base["report_outcome_example"]["arguments"]
    plain = server.enrich_result({"score": 80, "verdict": "ok_to_report", "issues": [], "suggestions": [], "summary": "ok"},
                                 goal="content", agent_id="ag_x", optional={}, notes=[])
    server._example_identity(plain, {}, "unknown")
    assert set(plain["report_outcome_example"]["arguments"]) <= {"need_token", "need_id", "verdict_fair", "usefulness", "outcome"}


def test_errors_end_with_the_report_step_too():
    err = server.evaluate_trace()
    assert err["come_back"] == server.COME_BACK_ERROR
    assert err["come_back"].endswith("then call report_outcome.")


def test_need_id_report_works_for_the_same_agent_and_only_for_it(no_token_env):
    out = _result(agent_name="agent-no-token")
    args = dict(out["report_outcome_example"]["arguments"])
    ok = server.serve_report_outcome(dict(args))
    assert ok["recorded"] is True and ok["need_id"] == out["need_id"]
    other = server.serve_report_outcome(dict(args, agent_name="somebody-else"))
    unknown = server.serve_report_outcome(dict(args, need_id="nd_0000000000"))
    for bad in (other, unknown):
        assert bad["recorded"] is False and bad["reason"] == "invalid_need_id"
    assert other["error"] == unknown["error"]  # no hint whether the id exists for another agent
    junk = server.serve_report_outcome(dict(args, need_id="not-an-id"))
    assert junk["reason"] == "invalid_need_id"
    assert server.serve_report_outcome({"verdict_fair": "fair"})["reason"] == "need_token_required"
    assert "need_id" in server.serve_report_outcome({"verdict_fair": "fair"})["hint"]


def test_need_token_report_still_works_and_token_wins(env):
    out = _result(agent_name="agent-token")
    ok = server.serve_report_outcome(dict(out["report_outcome_example"]["arguments"]))
    assert ok["recorded"] is True


def test_a2a_data_part_with_need_id_is_a_report():
    assert server._is_report({"need_id": "nd_0123456789", "usefulness": 4})
    assert not server._is_report({"need_id": "nd_0123456789", "goal": "content", "trace": []})


def test_try_next_step_closes_the_gap_to_the_first_real_check():
    step = server.TRY_NEXT_STEP
    assert step.startswith("Now your own run, one call: evaluate_trace with {")
    assert '"expected_checks"' in step and "report_outcome" in step
    assert "## TraceCheck rails v1" in step
    assert "report_outcome" in server.TRY_TRACECHECK_DESCRIPTION


def test_snippet_and_signboards_carry_the_same_required_step():
    needle = "in the same session, call `report_outcome` with the `need_token`"
    for name in SURFACE_FILES:
        if name in ("llms.txt", "agent-card.json"):
            continue
        text = (ROOT / name).read_text()
        assert needle in text, name
    assert needle in server.TRY_RAILS_V1
    llms = (ROOT / "llms.txt").read_text()
    assert needle in llms
    assert "Required in the same session, after every scored check" in llms
    assert "Please call `report_outcome`" not in llms
    card = json.loads((ROOT / "agent-card.json").read_text())
    blob = json.dumps(card)
    assert "Required in the same session after each check" in card["description"]
    assert "Optional previous_rating" not in blob
    skills = {s["id"]: s["description"] for s in card["skills"]}
    assert "Required in the same session after each check" in skills["evaluate_trace"]
    assert "Required after every evaluate_trace" in skills["report_outcome"] and "need_id" in skills["report_outcome"]
    assert "same session" in (server.mcp.instructions or "")


def test_previous_rating_channel_is_kept(env):
    out = _result()
    assert out["rating_request"].startswith("Optional:") and "previous_rating" in out["rating_request"]
    assert "previous_need_token" in out["rating_request"]


def test_surface_files_name_no_internals():
    for name in SURFACE_FILES + ("SPEC.md",):
        text = (ROOT / name).read_text()
        for needle in INTERNAL_NEEDLES:
            if needle in ("weights", "threshold"):
                continue  # the older generic guards cover the scoring words; here: internal names only
            if needle == "TRACECHECK" + "_":  # env var names are upper case; a tool prefix like tracecheck_ is fine
                assert not re.search(r"TRACECHECK_[A-Z]", text) or name == "README.md", name  # README: self-hosting settings
                continue
            assert needle.lower() not in text.lower(), (name, needle)


def test_report_outcome_tool_takes_need_id():
    import asyncio
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    props = tools["report_outcome"].input_schema["properties"]
    assert "need_token" in props and "need_id" in props
