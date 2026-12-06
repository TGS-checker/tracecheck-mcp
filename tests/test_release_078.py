"""Release 0.7.8: the answer carries no scoring internals, and the public host ships no operator-side names.

Scoring itself (scores, verdicts, issue codes, fix ids) is not exercised here.
"""
import io
import json
import os
import re
import sys
import types
from pathlib import Path

import pytest

import server

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", ".data"}


def _tree_files():
    for path in ROOT.rglob("*"):
        if path.is_file() and not any(part in SKIP_DIRS for part in path.parts) and path.name not in {".calls.jsonl", "calls.jsonl"}:
            try:
                yield path, path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue


def test_public_answer_drops_scoring_internals():
    raw = {"score": 71, "verdict": "report_partial", "issues": [], "suggestions": [], "summary": "x",
           "dimensions": {"a": 1}, "not_applicable": ["a"], "not_applicable_reason": {"a": "why"}, "need_id": "nd_0123456789"}
    out = server.public_answer(raw)
    assert out == {k: v for k, v in raw.items() if k not in ("dimensions", "not_applicable", "not_applicable_reason")}
    assert "dimensions" in raw  # the private log still gets the scored result


def test_schema_text_has_no_per_part_scores():
    fields = server.get_trace_schema()["returned_fields"]
    assert "dimensions" not in fields
    assert "not_applicable" not in fields
    assert "score" in fields and "verdict" in fields and "issues" in fields and "suggestions" in fields


def test_answer_from_the_service_has_no_per_part_scores():
    out = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = out
    try:
        r = server.serve_evaluation(
            "planning",
            [{"type": "action", "tool": "plan_trip", "status": "ok"}, {"type": "verify", "tool": "check_a", "status": "passed"},
             {"type": "final"}],
            "success", expected_checks=["check_a"], agent_name="release-078-check",
            client={"user_agent": "pytest/1"})
    finally:
        server._CALL_STREAM = old
    if r.get("reason") == "scoring_unavailable":
        pytest.skip("needs the scoring package")
    for key in ("dimensions", "not_applicable", "not_applicable_reason"):
        assert key not in r
    text = json.dumps(r).lower()
    for word in ("dimension", "sub-score", "subscore", "weakest part"):
        assert word not in text
    assert "score" in r and "verdict" in r


def _source_defaults():
    """The literal defaults written in server.py, whatever private package is installed on this machine."""
    import ast
    out = {}
    for node in ast.parse((ROOT / "server.py").read_text()).body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            try:
                out[node.target.id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return out


def test_public_defaults_know_no_internal_agents(monkeypatch):
    defaults = _source_defaults()
    for name in ("_INTERNAL_PROD_MARKERS", "_REVIEWER_MARKERS", "_CHECKER_MARKERS", "_INTERNAL_PROD_HEADS"):
        assert defaults[name] == (), name
        monkeypatch.setattr(server, name, defaults[name])
    assert defaults["_OWN_TEST_EXACT"] == ("tracecheck-self",)
    assert set(defaults["_OWN_TEST_MARKERS"]) == {"tracecheck-selftest", "tracecheck-smoke", "tracecheck-try-demo"}
    monkeypatch.setattr(server, "_OWN_TEST_MARKERS", defaults["_OWN_TEST_MARKERS"])
    monkeypatch.setattr(server, "_OWN_TEST_EXACT", defaults["_OWN_TEST_EXACT"])
    for name in ("some-reviewer", "some-partner", "any-internal-name"):
        assert server.agent_kind(name, None) == "agent"


def test_log_line_prefixes_are_generic_by_default_and_come_from_one_place(monkeypatch):
    monkeypatch.setattr(server, "_LOG_PREFIXES", {k: f"tracecheck-log {k}" for k in ("call", "outcome", "miss", "stage", "reject")})
    text = (ROOT / "server.py").read_text()
    assert text.count("file=_CALL_STREAM") == 1  # emit_log_line is the only writer
    buf = io.StringIO()
    old = server._CALL_STREAM
    server._CALL_STREAM = buf
    try:
        server.emit_log_line("miss", {"reason": "x"})
    finally:
        server._CALL_STREAM = old
    assert buf.getvalue() == server.log_line_prefix("miss") + ' {"reason": "x"}\n'
    with pytest.raises(KeyError):
        server.log_line_prefix("nope")


def _fake_host_private(monkeypatch, **attrs):
    mod = types.ModuleType("tracecheck_scoring.host_private")
    for k, v in attrs.items():
        setattr(mod, k, v)
    parent = sys.modules.get("tracecheck_scoring") or types.ModuleType("tracecheck_scoring")
    parent.__path__ = getattr(parent, "__path__", [])
    monkeypatch.setitem(sys.modules, "tracecheck_scoring", parent)
    monkeypatch.setitem(sys.modules, "tracecheck_scoring.host_private", mod)
    monkeypatch.setattr(parent, "host_private", mod, raising=False)


def _generic_baseline(monkeypatch):
    defaults = _source_defaults()
    for name in ("_OWN_TEST_MARKERS", "_OWN_TEST_EXACT", "_INTERNAL_PROD_MARKERS", "_REVIEWER_MARKERS", "_CHECKER_MARKERS",
                 "_INTERNAL_PROD_HEADS", "_DIMENSION_KEYS"):
        monkeypatch.setattr(server, name, defaults[name])
    monkeypatch.setattr(server, "_LOG_PREFIXES", {k: f"tracecheck-log {k}" for k in ("call", "outcome", "miss", "stage", "reject")})
    monkeypatch.setattr(server, "_PRIVATE_LOG_FIELDS", {})
    monkeypatch.setattr(server, "LOG_FIELDS", {k: v for k, v in server.LOG_FIELDS.items() if k not in ("build_id", "config" + "_sha")})


def test_operator_settings_come_from_the_private_package(monkeypatch):
    _generic_baseline(monkeypatch)
    for name in ("_OWN_TEST_MARKERS", "_OWN_TEST_EXACT", "_INTERNAL_PROD_MARKERS", "_REVIEWER_MARKERS", "_CHECKER_MARKERS",
                 "_INTERNAL_PROD_HEADS", "_DIMENSION_KEYS"):
        monkeypatch.setattr(server, name, getattr(server, name))
    monkeypatch.setattr(server, "_LOG_PREFIXES", dict(server._LOG_PREFIXES))
    monkeypatch.setattr(server, "_PRIVATE_LOG_FIELDS", dict(server._PRIVATE_LOG_FIELDS))
    monkeypatch.setattr(server, "LOG_FIELDS", dict(server.LOG_FIELDS))
    _fake_host_private(
        monkeypatch,
        OWN_TEST_MARKERS=("acme-test",), OWN_TEST_EXACT=("acme-self",), INTERNAL_PROD_MARKERS=("acme-prod",), REVIEWER_MARKERS=("acme-review",),
        CHECKER_MARKERS=("acme-check",), INTERNAL_PROD_HEADS=("acme-partner",), DIMENSION_KEYS=("part_a", "part_b"),
        LOG_PREFIXES={"call": "ACME_CALL", "bogus": "x"},
        LOG_EXTRA_FIELDS={"build_id": (r"[0-9a-f]{12}", lambda: "0123456789ab")},
    )
    server._install_host_private()
    assert server.agent_kind("acme-test-1", None) == "own_test"
    assert server.agent_kind("acme-self", None) == "own_test"
    assert server.agent_kind("acme-self-hosted", None) == "agent"
    assert server.agent_kind("acme-prod-1", None) == "internal_prod"
    assert server.agent_kind("acme-partner-x", None) == "internal_prod"
    assert server.agent_kind("acme-review-1", None) == "reviewer"
    assert server.agent_kind("acme-check-1", None) == "checker"
    assert server.agent_kind("tracecheck-selftest-1", None) == "own_test"  # public defaults stay
    assert server.log_line_prefix("call") == "ACME_CALL"
    assert server.log_line_prefix("miss").endswith("miss")  # unknown keys and untouched kinds keep the default
    assert server._private_log_fields() == {"build_id": "0123456789ab"}
    assert server.validate_log_entry({"build_id": "0123456789ab"}).get("build_id") == "0123456789ab"
    assert server.LOG_FIELDS["dimensions"]({"part_a": 50, "part_b": None})
    assert not server.LOG_FIELDS["dimensions"]({"part_c": 50})


def test_an_older_package_without_the_settings_keeps_the_generic_defaults(monkeypatch):
    _generic_baseline(monkeypatch)
    before = (server._INTERNAL_PROD_HEADS, dict(server._LOG_PREFIXES))
    _fake_host_private(monkeypatch)  # a module with none of the settings
    monkeypatch.setattr(server, "_OWN_TEST_MARKERS", server._OWN_TEST_MARKERS)
    server._install_host_private()
    assert (server._INTERNAL_PROD_HEADS, dict(server._LOG_PREFIXES)) == before


# --- guards on the public tree: the same kind of leak must not slip in again -----------------------------------
_ALLOWED_ENV = {
    "TRACECHECK_TRANSPORT", "TRACECHECK_DATA_DIR", "TRACECHECK_SERVING_FILE", "TRACECHECK_SALT", "TRACECHECK_IP_SALT",
    "TRACECHECK_NEED_TOKEN_SECRET", "TRACECHECK_NEED_TOKEN_SECRET_OLD", "TRACECHECK_RATE_LIMIT_PER_MIN",
    "TRACECHECK_GLOBAL_LIMIT_PER_MIN", "TRACECHECK_REQUIRE_SCORING", "TRACECHECK_SCORING_REPO", "TRACECHECK_SCORING_REF",
    "TRACECHECK_SCORING_SUBDIR", "TRACECHECK_SCORING_PATH", "TRACECHECK_SCORING_DEPLOY_KEY",
    "TRACECHECK_SCORING_GITHUB_TOKEN", "TRACECHECK_SCORING_CONFIG_PATH", "TRACECHECK_HOST_ROOT", "TRACECHECK_A2A", "TRACECHECK_URL",
}


def test_public_tree_names_only_documented_env_variables():
    """A new TRACECHECK_* name in code, docs or Dockerfile must be added here on purpose, after asking if it is operator-only."""
    seen = {}
    for path, text in _tree_files():
        if path.name == Path(__file__).name:
            continue
        for name in re.findall(r"\bTRACECHECK_[A-Z0-9_]+\b", text):
            if name.endswith("_") or name in {"TRACECHECK_MCP"}:
                continue
            seen.setdefault(name, str(path.relative_to(ROOT)))
    unknown = {k: v for k, v in seen.items() if k not in _ALLOWED_ENV}
    assert not unknown, unknown


def test_public_tree_has_no_operator_log_markers_or_absolute_home_paths():
    needles = [re.compile(r"\bTRACECHECK_(?:CALL|OUTCOME|MISS|STAGE|MCP_REJECT)\b"),
               re.compile(r"\bconfig" + r"_sha\b"), re.compile(r"/home/[a-z]+/"), re.compile(r"/work" + r"space/")]
    bad = []
    for path, text in _tree_files():
        if path.name == Path(__file__).name:
            continue
        for rx in needles:
            if rx.search(text):
                bad.append((str(path.relative_to(ROOT)), rx.pattern))
    assert not bad, bad


def test_public_tree_passes_the_private_term_list_when_it_is_available():
    """Set TRACECHECK_LEAK_TERMS to the operator's private term file (never in this repo) to run the full list."""
    terms_file = os.environ.get("TRACECHECK_LEAK_TERMS")
    if not terms_file or not Path(terms_file).is_file():
        pytest.skip("no private term list on this machine")
    terms = []
    for raw in Path(terms_file).read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) < 2:
            continue
        flags = {f.strip().lower() for f in (parts[2] if len(parts) > 2 else "").split(",")}
        rx = re.compile(parts[1] if "re" in flags else re.escape(parts[1]), re.IGNORECASE if "i" in flags else 0)
        terms.append((parts[0], rx))
    hits = []
    for path, text in _tree_files():
        for term_id, rx in terms:
            if rx.search(text):
                hits.append((str(path.relative_to(ROOT)), term_id))
    assert not hits, hits  # ids and file names only; never the terms
