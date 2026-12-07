"""Public texts describe WHAT TraceCheck does, never HOW (no weights, thresholds, detection rules)."""
import json
import pathlib
import re

import server

ROOT = pathlib.Path(__file__).resolve().parent.parent
LEAKS = [r"weight\s*0\.\d", r"\bweights?\b", r"capped at", r"~\s*60", r"real repeat", r"benefit of the doubt", r"below\s+~?\s*\d+", r"dimension " r"weights"]


def _check(text: str, where: str):
    for pat in LEAKS:
        assert not re.search(pat, text, re.I), f"{where} leaks scoring detail: {pat}"


def test_schema_has_no_weights_or_rules():
    _check(json.dumps(server.get_trace_schema()), "get_trace_schema")


def test_tool_descriptions_and_instructions():
    _check(server.EVALUATE_TRACE_DESCRIPTION, "evaluate_trace description")
    _check(server.mcp.instructions or "", "instructions")


def test_public_files():
    for name in ["README.md", "llms.txt", "agent-card.json", "server.json", "docs/self-check.md", "SPEC.md", "ARCHITECTURE.md", "SECURITY.md", "docs/hosting.md", "docs/integrations/claude.md", "docs/integrations/langchain.md", "docs/integrations/openai-agents.md", "docs/integrations/crewai.md", "docs/data-policy.md", "docs/first-call.md", "pyproject.toml"]:
        _check((ROOT / name).read_text(), name)


def test_registry_description_short():
    desc = json.loads((ROOT / "server.json").read_text())["description"]
    assert len(desc) <= 100


def test_well_known_matches_registry_description():
    desc = json.loads((ROOT / "server.json").read_text())["description"]
    assert server.REGISTRY_DESCRIPTION == desc
    for kw in ("self-check", "trace evaluation", "reliability score", "loop detection", "missing verification"):
        assert kw in desc.lower() or kw in server.EVALUATE_TRACE_DESCRIPTION.lower()


def test_signboards_lead_with_agent_incentive():
    """First line is the visiting agent's own stake, not an instruction from us."""
    assert (server.mcp.instructions or "").startswith('Your "done" is only your own word')
    # 0.7.9: the feedback step comes first, and it is worded as the agent's own gain; the "done" hook follows at once.
    assert server.EVALUATE_TRACE_DESCRIPTION.startswith("REQUIRED, in this same session: after you read the answer, call report_outcome")
    first, _, rest = server.EVALUATE_TRACE_DESCRIPTION.partition("\n\n")
    assert "What you gain" in first and "never changes or delays this score" in first
    assert rest.startswith('Your "done" is only your own word')
    assert server.SERVER_CARD_DESCRIPTION.startswith("Your 'done' is only your word")
    assert 'Would your "done" survive' in server.TRY_TRACECHECK_DESCRIPTION
    assert "A check you never report on cannot get sharper" in server.REPORT_OUTCOME_DESCRIPTION
    current = {
        "README.md": (ROOT / "README.md").read_text(),
        "llms.txt": (ROOT / "llms.txt").read_text(),
        "agent-card.json": (ROOT / "agent-card.json").read_text(),
        "docs/use-cases.md": (ROOT / "docs/use-cases.md").read_text(),
        "docs/first-call.md": (ROOT / "docs/first-call.md").read_text(),
    }
    for name, text in current.items():
        assert "Use TraceCheck before you report" not in text, name
        assert "only your" in text.lower(), name


def test_readme_does_not_overshare_internals():
    """README is what directories mirror: no version changelog, no log-file internals, no scoring method."""
    text = (ROOT / "README.md").read_text()
    assert "## What's new" not in text
    assert "deterministic" not in text.lower()
    assert "no llm" not in text.lower()
    assert "calls.jsonl" not in text
    assert "TRACECHECK_" + "CALL" not in text
    assert "event schema" not in text.lower()
    assert "Render logs" not in text
    assert "https://github.com/TGS-checker/tracecheck-mcp/releases" in text
    assert "docs/data-policy.md" in text


def _internal_path_needles():
    # Built at runtime so this test file is not itself a hit.
    return ("/" + "workspace/", "/" + "home/box", "Second" + "Brain")


def _iter_public_text_files():
    skip_parts = {".git", ".venv", "__pycache__", ".pytest_cache"}
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip_parts for part in path.parts):
            continue
        try:
            yield path, path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


def test_public_tree_has_no_internal_paths():
    """No box or private-knowledge paths anywhere in the public tree, including code."""
    needles = _internal_path_needles()
    hits = []
    for path, text in _iter_public_text_files():
        rel = str(path.relative_to(ROOT))
        for needle in needles:
            if needle in text:
                hits.append(f"{rel}: {needle}")
    assert not hits, "internal path leftovers:\n" + "\n".join(hits)


def test_signboards_do_not_name_log_env():
    """Signboards and tool descriptions must not name the log-file env var. hosting.md may."""
    env_name = "TRACECHECK_" + "LOG_FILE"
    for name in ("README.md", "llms.txt", "agent-card.json", "server.json"):
        assert env_name not in (ROOT / name).read_text(), name
    for label, text in (
        ("evaluate_trace", server.EVALUATE_TRACE_DESCRIPTION),
        ("try_tracecheck", server.TRY_TRACECHECK_DESCRIPTION),
        ("report_outcome", server.REPORT_OUTCOME_DESCRIPTION),
        ("instructions", server.mcp.instructions or ""),
        ("server_card", server.SERVER_CARD_DESCRIPTION),
        ("registry", server.REGISTRY_DESCRIPTION),
    ):
        assert env_name not in text, label


# Scoring-method leftovers (named sub-scores, weights, thresholds, config hashes)
# are scanned by a private tool outside this repository. This file only checks
# generic patterns such as internal paths and env names.


def test_public_tree_does_not_name_log_env_outside_host_docs():
    """The log-path env var may appear in the host, Dockerfile, hosting docs and tests, not in examples or signboards."""
    env_name = "TRACECHECK_" + "LOG_FILE"
    allowed_exact = {"docs/hosting.md", "docs/data-policy.md", "server.py", "Dockerfile"}
    allowed_prefixes = ("tests/", "scripts/")
    hits = []
    for path, text in _iter_public_text_files():
        rel = str(path.relative_to(ROOT)).replace("\\", "/")
        if rel in allowed_exact or rel.startswith(allowed_prefixes):
            continue
        if env_name in text:
            hits.append(rel)
    assert not hits, "log-env leftovers:\n" + "\n".join(hits)
