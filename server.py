"""
TraceCheck MCP Server
A minimal agent-first service for independent evaluation of agent execution traces.
Helps agents improve their own processes by providing objective feedback.

v0.7.0: rails v1 is the only evaluate_trace contract. goal is an official slug, trace is a step list
(or the compact equivalent), outcome is success|partial|failed, expected_checks is required, and
goal_other is required when goal is other. Free-text traces and sentence goals are teaching errors,
not scores. Scoring of privacy-light steps is unchanged (scoring_version stays 0.6.1).
GET /try, POST /try/run and try_tracecheck stay: the canned rails sample still scores.
v0.6.5: response contract for calling agents (scoring unchanged, SCORING_VERSION stays 0.6.1).
Every scored result has previous_linked true/false, and linked_need_id when the sent previous_need_id
was linked. An unusable id (unknown, expired, or another agent's) keeps the one 0.6.1 learning message.
summary names the task type, and on a run with no issues says what was checked.
rate_limited returns a teaching error with a wait and the next call; the body is never empty.
v0.6.4: one-click sample check. GET /try for people (the page does not score until the button is pressed),
MCP tool try_tracecheck for agents (no arguments). Same ready-made rails v1 run. Scoring unchanged
(SCORING_VERSION stays 0.6.1).
v0.5.5: optional run context, all identifiers only: expected_checks (named check coverage n/m; missing, failed and
unconfirmed checks named), out_of_scope / in_scope (scope_exceeded), open_blockers (success with open blockers).
Without these fields, scores are identical to 0.5.4.
v0.5.4: trust and discovery, scoring unchanged (SCORING_VERSION stays 0.5.3): MCP server card, AI catalog,
content-free stage counters, strict step shape (identifiers only), privacy block in results, agent_name log hygiene.
v0.5.3: outcome-aware verification fix text, what_to_verify names a lowered requirement, verify-before-handoff
as preferred order, expired previous_need_id explained in progress (requested_previous_need_id).
v0.5.2: error_recovery is null (not 100) in dimensions/summary when not applicable, with the reason; progress compares
resolved/still_open/new per goal type only (like score_delta); a typed verify step (verify_kind) adds observability.
v0.5.1: order and open-end codes (handoff_before_verification, unresolved_partial_observation,
write_before_complete_data, partial_outcome_without_handover), step type handoff, result fixes start with the
goal-specific check, error recovery not applicable without errors, progress compares score_delta per goal type only.
v0.5.0: issue codes + fix ids (codes are the contract), host reasons, optional agent_id / previous_rating /
previous_need_id, need_id, progress, benchmark + measured fix effectiveness from data/serving.json, content-free
event schema, POD scoring points (incomplete data, verify_kind, requirement_lowered, stakes, responsive sub-scores).
v0.4.3: host-principle fixes. POST /a2a/message:send returns HTTP 200 with a help message + example
on a plain-text first call (and scores a compact privacy-light trace if the text is one);
aliases /a2a/health, /a2a/.well-known/agent-card.json; GET/HEAD /a2a; evaluate_trace is
lenient on missing fields and returns a ready-to-use example; GET /.well-known/mcp.json and
/robots.txt. Scoring unchanged from v0.4.2.
v0.4.2: framework integration docs (docs/integrations/), linked from /llms.txt. Scoring unchanged.
v0.4.1: GET /llms.txt, descriptions in agent search language (verify my run, self-check, detect loops,
did I succeed), and a trailing bare 'final' step now counts as privacy-light (step type 'final').
v0.4.0 (privacy release): content-free logging (no goal/trace/outcome text is stored, only scores and
counts) and a privacy-light trace format: send step types + statuses only (list of {"type","tool","status"}
or 'action:search ok > error > retry > verify passed'), scored by score_steps(). Free-text path unchanged.
v0.3.1: tool titles + annotations (read-only, idempotent), per-argument schema descriptions, icons,
websiteUrl, GET / description, /icon.png + /icon.svg. Scoring unchanged from v0.3.0.
v0.3: evaluator adds loop/redundancy detection (efficiency dimension), per-error recovery check,
"evidence over claims" for success words, critical-flaw score caps, and richer call logging
(client name/version, user-agent, hashed IP, stdout TRACECHECK_CALL lines). v0.2 base: original/server.py.
Other additions:
- LOG_FILE configurable via TRACECHECK_LOG_FILE (default unchanged)
- get_trace_schema helper tool
- agent-oriented tool descriptions
- optional streamable HTTP transport (--http or TRACECHECK_TRANSPORT=http, binds $PORT)
  with /health, /.well-known/agent-card.json (+ legacy /.well-known/agent.json)
  and a minimal A2A HTTP+JSON endpoint POST /a2a/message:send (+ JSON-RPC message/send at POST /a2a)
"""

from mcp.server import MCPServer  # mcp SDK >= 2.x (MCPServer replaced FastMCP)
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
import atexit
import hashlib
import html
import json
import logging
import os
import re
import sys
import threading
import time
import uuid
from typing import Annotated, Any
from datetime import datetime, timezone
from pathlib import Path

from mcp.types import Icon, ToolAnnotations
from pydantic import Field

# Simple file logging for the test phase (path overridable via env)
LOG_FILE = Path(os.environ.get("TRACECHECK_LOG_FILE", "/workspace/artifacts/tracecheck/calls.jsonl"))
try:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
except OSError:  # e.g. installed via uvx/pip on a machine without /workspace
    LOG_FILE = Path.home() / ".tracecheck" / "calls.jsonl"
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

VERSION = "0.7.0"
SCORING_VERSION = "0.6.1"  # 0.6.0: lessons L-001..L-007, delegate step, task type v1; 0.6.1: L-008 hand-off named by a tool. 0.6.2 through 0.7.0 do not change scores.
TAXONOMY_VERSION = "1"  # task-type classification; versioned apart from the scoring rules
# stdout carries JSON-RPC in stdio mode, so call lines go to stdout only in HTTP mode (set in main()).
_CALL_STREAM = sys.stderr

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tracecheck")

# --- Scoring configuration ---------------------------------------------------------
# The scoring code is open; the tuned scoring knowledge (weights, caps, thresholds, word and
# status lists) is private. Load order: TRACECHECK_SCORING_CONFIG_PATH (a secret file), then
# TRACECHECK_SCORING_CONFIG (JSON string), then the public fallback in this repo. The public
# fallback is generic and coarse: it works and gives sensible scores, but it is not the tuned
# configuration that runs live. Only the source is ever logged or exposed, never values.
SCORING_CONFIG_FALLBACK_FILE = Path(__file__).with_name("scoring_config.fallback.json")
_SCORING_SECTIONS = ("weights", "caps", "efficiency", "steps", "text", "statuses", "words")


def _config_shape_errors(cfg, ref) -> list:
    """Key names (never values) of whole sections that are missing or wrong-typed. Such a config is unusable."""
    if not isinstance(cfg, dict):
        return ["<root>"]
    return [top for top in list(_SCORING_SECTIONS) + ["goal_categories", "verify_fit"] if not isinstance(cfg.get(top), dict)]


def _fill_missing_keys(cfg: dict, ref: dict) -> list:
    """Fill keys that a (older) private config lacks with the public fallback value, in place.

    This lets new code run on an older private config without breaking live scoring: only the new keys
    use coarse fallback values. Returns the filled key names (never values). New goal categories are put
    first, because they are more specific than the older ones."""
    filled = []
    for top in _SCORING_SECTIONS:
        for k, v in ref[top].items():
            if k not in cfg[top]:
                cfg[top][k] = v
                filled.append(f"{top}.{k}")
    new_cats = {k: v for k, v in ref["goal_categories"].items() if k not in cfg["goal_categories"]}
    if new_cats:
        cfg["goal_categories"] = {**new_cats, **cfg["goal_categories"]}
        filled += [f"goal_categories.{k}" for k in new_cats]
    for k, v in ref["verify_fit"].items():
        if k not in cfg["verify_fit"]:
            cfg["verify_fit"][k] = v
            filled.append(f"verify_fit.{k}")
    return filled


SCORING_CONFIG_FILLED: list = []  # key names filled from the fallback (complete private config -> empty)


def load_scoring_config(env=None) -> tuple[dict, str]:
    """Return (config, source) with source 'private' or 'fallback'. Never logs values."""
    env = os.environ if env is None else env
    fallback = json.loads(SCORING_CONFIG_FALLBACK_FILE.read_text(encoding="utf-8"))
    SCORING_CONFIG_FILLED.clear()
    candidates = []
    path = (env.get("TRACECHECK_SCORING_CONFIG_PATH") or "").strip()
    if path:
        try:
            candidates.append(("path", Path(path).read_text(encoding="utf-8")))
        except OSError as exc:
            # Diagnose without values: error kind and which file names nearby look like a scoring file.
            parent = Path(path).parent
            try:
                near = sorted(n.name for n in parent.iterdir() if "scor" in n.name.lower())[:5]
                n_files = len(list(parent.iterdir()))
            except OSError:
                near, n_files = [], -1
            logger.warning("scoring_config_error=path_unreadable kind=%s dir_exists=%s dir_files=%s similar=%s",
                           type(exc).__name__, parent.is_dir(), n_files, ",".join(repr(n) for n in near) or "-")
    raw = (env.get("TRACECHECK_SCORING_CONFIG") or "").strip()
    if raw:
        candidates.append(("env", raw))
    for kind, text in candidates:
        try:
            cfg = json.loads(text)
        except ValueError:
            logger.warning("scoring_config_error=%s_invalid_json", kind)
            continue
        missing = _config_shape_errors(cfg, fallback)
        if missing:
            logger.warning("scoring_config_error=%s_incomplete keys=%s", kind, ",".join(missing[:20]))
            continue
        filled = _fill_missing_keys(cfg, fallback)
        if filled:
            SCORING_CONFIG_FILLED.extend(filled)
            logger.warning("scoring_config_partial=%s filled_from_fallback=%d keys=%s", kind, len(filled),
                           ",".join(filled[:40]))
        return cfg, "private"
    return fallback, "fallback"


SC, SCORING_CONFIG_SOURCE = load_scoring_config()
logger.info("scoring_config=%s", SCORING_CONFIG_SOURCE)
_W, _CAPS, _EFF, _ST, _TX = SC["weights"], SC["caps"], SC["efficiency"], SC["steps"], SC["text"]

REPO_URL = "https://github.com/TGS-checker/tracecheck-mcp"
LIVE_URL = "https://tracecheck-mcp.onrender.com"
DATA_POLICY_URL = f"{REPO_URL}/blob/main/docs/data-policy.md"
# MCP Server Card (SEP-2127): the description is limited to 100 characters by the card schema.
SERVER_CARD_DESCRIPTION = "Independent, fast check of an agent's run: objective score and fixes. No content sent."
SERVER_CARD_SCHEMA_URL = "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json"
SERVER_CARD_MEDIA_TYPE = "application/mcp-server-card+json"
AI_CATALOG_MEDIA_TYPE = "application/ai-catalog+json"
AI_CATALOG_SPEC_VERSION = "0.9"  # ai-catalog.io release candidate; the final spec will say 1.0

# Actionable, machine-readable help returned on wrong or rejected calls (host principle).
# Use-case signposts: only proven, live cases. Single source; docs/use-cases.md must match (tested).
# Never put scoring rules, thresholds or detection details here. Register: private knowledge base.
REGISTRY_DESCRIPTION = SERVER_CARD_DESCRIPTION  # = server.json, aligned with the MCP server card in 0.5.4

LIVE_USE_CASES = {
    "UC-001": "Your agent claims success without checking that the result actually holds? "
              "TraceCheck flags the missing verification and tells you what still needs to be confirmed.",
}
_UC_TRIGGER = {"UC-001": "missing_verification"}

# Canonical rails v1 call (locked contract). Copy-paste example for errors and get_trace_schema.
RAILS_EXAMPLE = {
    "goal": "content",
    "trace": [
        {"type": "observe", "tool": "source", "status": "ok"},
        {"type": "action", "tool": "update_page", "status": "ok"},
        {"type": "verify", "tool": "source_checked", "status": "passed"},
        {"type": "verify", "tool": "variants_included", "status": "passed"},
        {"type": "final"},
    ],
    "outcome": "success",
    "expected_checks": ["source_checked", "variants_included", "enrolment_details"],
    "open_blockers": [],
    "out_of_scope": ["publish"],
    "agent_name": "school-content-agent",
}
RAILS_OTHER_EXAMPLE = {
    "goal": "other",
    "goal_other": "exam_regulation_update",
    "trace": [
        {"type": "action", "tool": "update_document", "status": "ok"},
        {"type": "verify", "tool": "source_checked", "status": "passed"},
        {"type": "final"},
    ],
    "outcome": "success",
    "expected_checks": ["source_checked"],
}
_SAMPLE_ARGS = RAILS_EXAMPLE
HOW_TO_CHECK_TRACE = [
    "Call get_trace_schema for the rails v1 format and a copy-paste example.",
    "Send goal as one official slug, trace as a JSON list of steps, outcome as success, partial or failed, and expected_checks.",
    "Follow verdict (ok_to_report, report_partial, or fix_first), apply the suggestions, and call again.",
]
# Official goal slugs. Aliases below are the contract, not a classification keyword list.
GOAL_SLUGS = (
    "booking", "code_change", "content", "data_lookup", "file_ops", "media",
    "messaging", "planning", "purchase", "research", "scheduled_work", "other",
)
_GOAL_ALIAS = {
    "code change": "code_change",
    "content update": "content",
    "data lookup": "data_lookup",
    "file ops": "file_ops",
    "media production": "media",
    "schedule change": "planning",
    "scheduled batch work": "scheduled_work",
}
STEP_STATUSES = ("ok", "partial", "empty", "error", "failed", "timeout", "passed")
STEP_TYPES_PUBLIC = ("action", "observe", "error", "retry", "fallback", "verify", "final", "handoff", "delegate")
_TRACE_HINT = (
    "Send trace as a JSON list of step objects, for example "
    "{\"type\":\"action\",\"tool\":\"update_page\",\"status\":\"ok\"}. "
    "Types: action, observe, error, retry, fallback, verify, final, handoff, delegate. "
    "tool is a short step id, not a vendor tool name and not content. "
    "A compact step string is also accepted. Do not send sentences or content."
)
_GOAL_HINT_TEXT = (
    "Send goal as exactly one official slug: " + ", ".join(GOAL_SLUGS) + ". "
    "Spaces or hyphens in a listed alias are accepted. "
    "If none fits, set goal to other and send goal_other as one short id."
)


def _service_base(request=None) -> str:
    if request is not None:
        return _public_base(request)
    return (os.environ.get("PUBLIC_URL") or LIVE_URL).rstrip("/")


def _help_links(base: str | None = None) -> dict:
    root = (base or LIVE_URL).rstrip("/")
    return {
        "mcp": f"{root}/mcp",
        "a2a_agent_card": f"{root}/.well-known/agent-card.json",
        "a2a": f"{root}/a2a",
        "llms_txt": f"{root}/llms.txt",
        "health": f"{root}/health",
        "try": f"{root}/try",
    }


# Indexes that already name /health and /llms.txt also name /try (the sample page).
ENDPOINT_INDEX_HINT = (
    "Use POST /mcp for MCP, POST /a2a/message:send or POST /a2a for A2A, "
    "or GET /try, /.well-known/agent-card.json, /llms.txt, /health."
)


def _example_call() -> dict:
    """One copy-paste rails v1 call."""
    return {"name": "evaluate_trace", "arguments": dict(_SAMPLE_ARGS)}


def actionable_error(error: str, *, hint: str | None = None, request=None, base: str | None = None, **extra) -> dict:
    """Short machine-readable error: what went wrong, one example, docs. No duplicated blocks."""
    root = base or _service_base(request)
    body = {
        "error": error,
        "hint": hint or (
            "POST /mcp tools/call or POST /a2a/message:send. "
            "Send the rails format: an official goal slug, a JSON list of steps, outcome, and expected_checks. "
            "Call get_trace_schema for a copy-paste example."
        ),
        "example": _example_call(),
        "docs": f"{root}/llms.txt",
        "use_case": LIVE_USE_CASES["UC-001"],
    }
    # Extra keys are only added when they carry new information (no copies of example/docs/hint).
    for k, v in extra.items():
        if k not in body:
            body[k] = v
    return body


def teaching_error(error: str, hint: str, *, reason: str = "invalid_rails") -> dict:
    """A rails rejection: hint and a copy-paste example. Never include the rejected value."""
    return actionable_error(error, hint=hint + _TRY_HINT, reason=reason)


def goal_slug(goal) -> str | None:
    """Official slug for a rails goal, or None. Accepts the slug and the listed aliases (spaces or hyphens)."""
    if not isinstance(goal, str):
        return None
    text = re.sub(r"\s+", " ", goal.strip().lower())
    if not text:
        return None
    folded = text.replace("-", "_").replace(" ", "_")
    if folded in GOAL_SLUGS:
        return folded
    return _GOAL_ALIAS.get(re.sub(r"\s+", " ", text.replace("-", " ")))


_ICON_RAW = "https://raw.githubusercontent.com/TGS-checker/tracecheck-mcp/main/assets"
ICONS = [
    Icon(src=f"{_ICON_RAW}/icon.png", mime_type="image/png", sizes=["256x256"]),
    Icon(src=f"{_ICON_RAW}/icon.svg", mime_type="image/svg+xml", sizes=["any"]),
]
# Read-only, deterministic, offline scoring: safe for agents to call freely.
# Annotation hints are written with literal camelCase keys so static directory
# scanners (M8ven, OpenAI) can find them in source. The SDK accepts these aliases
# and tools/list still serializes the same four booleans.

mcp = MCPServer(
    "TraceCheck",
    title="TraceCheck",
    website_url=REPO_URL,
    icons=ICONS,
    instructions=(
        "To try TraceCheck immediately, call try_tracecheck: no trace needed, you get a real score and a verdict. "
        "## TraceCheck rails v1\n\n"
        "Before you report a task as done, call TraceCheck evaluate_trace. "
        "Send only this rails format, never content or personal data:\n"
        "- goal: exactly one official slug (booking, code_change, content, data_lookup, file_ops, media, "
        "messaging, planning, purchase, research, scheduled_work, other). "
        "If none fits, set goal to other and send goal_other as one short id.\n"
        "- trace: a list of steps {type, tool, status}. Types: action, observe, error, retry, fallback, verify, "
        "final, handoff, delegate. tool is a short step id, not a vendor tool name and not content.\n"
        "- outcome: success, partial, or failed.\n"
        "- expected_checks: the process checks this job must pass. Record each as verify with the same id, "
        "or list it in open_blockers when outcome is partial.\n"
        "- Optional: out_of_scope or in_scope when there is a limit; agent_name as an identifier, never a person's name.\n"
        "If TraceCheck returns an error, follow the hint and the example, then call again. Act on verdict. "
        "If TraceCheck is unreachable, continue and say in your report that the check did not run.\n"
        "Your agent claims success without checking that the result actually holds? TraceCheck flags the missing verification "
        "and tells you what still needs to be confirmed. "
        "Optional previous_rating (1-5) and previous_need_id on a later call. Free, no API key. "
        "Your input is not stored. No content reaches TraceCheck; per check one private log line with codes and counts only."
    ),
    version=VERSION,
)


EVALUATE_TRACE_DESCRIPTION = """\
Agent self-check and trace evaluation: a reliability score, loop detection and missing verification, before you report a task as done. Send only TraceCheck rails v1. Never send content or personal data.

Your agent claims success without checking that the result actually holds? TraceCheck flags the missing verification and tells you what still needs to be confirmed.

- goal: exactly one official slug (booking, code_change, content, data_lookup, file_ops, media, messaging, planning, purchase, research, scheduled_work, other). If none fits, set goal to other and send goal_other as one short id.
- trace: a list of steps {type, tool, status}. Types: action, observe, error, retry, fallback, verify, final, handoff, delegate. tool is a short step id, not a vendor tool name and not content.
- outcome: success, partial, or failed.
- expected_checks: the process checks this job must pass (at least one id). Record each as verify with the same id, or list it in open_blockers when outcome is partial.
- open_blockers: required when outcome is partial. Optional out_of_scope or in_scope when there is a limit. agent_name is an identifier, never a person's name.

A compact step string is accepted as the same trace. Examples show the JSON list. If this tool returns an error, follow the hint and the example, then call again.

WHEN TO CALL: before reporting done. Free, no API key. Call get_trace_schema if you are unsure of the format. No trace yet? Call try_tracecheck with no arguments.

RETURNS: score, verdict (ok_to_report, report_partial, or fix_first), issues (with code), suggestions (with fix_id), summary (names the task type; when there are no issues, also what was checked), need_id, previous_linked (true or false; linked_need_id when true), checks, and optional scope, blockers, benchmark, progress. Act on verdict. Your input is not stored. No content reaches TraceCheck. Per check one private log line with codes and counts only. See the data policy.
"""

# Same checklist call as before, shown as a JSON step list (rails v1). Compact form is still accepted.
_COORDINATOR_EXAMPLE = {
    "goal": "code_change",
    "trace": [
        {"type": "action", "tool": "plan", "status": "ok"},
        {"type": "action", "tool": "delegate_build", "status": "ok"},
        {"type": "action", "tool": "delegate_qa", "status": "ok"},
        {"type": "verify", "tool": "tests", "status": "passed"},
        {"type": "verify", "tool": "lint", "status": "passed"},
        {"type": "verify", "tool": "build", "status": "passed"},
        {"type": "verify", "tool": "docs", "status": "passed"},
        {"type": "final"},
    ],
    "outcome": "partial",
    "expected_checks": ["tests", "lint", "build", "docs", "security_scan"],
    "out_of_scope": ["deploy", "delete_branch"],
    "open_blockers": ["security_scan"],
    "agent_name": "my-coordinator",
}

TRACE_SCHEMA = {
    "tool": "evaluate_trace",
    "rails": "v1",
    "recommended_format": "rails_v1",
    "scoring_version": SCORING_VERSION,
    "arguments": {
        "goal": "string, required. Exactly one official slug: " + ", ".join(GOAL_SLUGS) + ". "
                "Spaces or hyphens in a listed alias are accepted (for example data lookup, code change, "
                "content update, schedule change, scheduled batch work, media production, file ops).",
        "goal_other": "string, required only when goal is other. One new category id, same identifier rules, max 40 characters. "
                      "Forbidden when goal is not other. If the id is itself a listed slug or alias, set goal to that slug and omit goal_other.",
        "trace": "required. A JSON list of 1-200 step objects {type, tool?, status?, check?}. "
                 "Types: " + ", ".join(STEP_TYPES_PUBLIC) + ". "
                 "Statuses: " + ", ".join(STEP_STATUSES) + ". "
                 "tool is a short step id, not a vendor tool name and not content. "
                 "On a verify step, tool (or check) is the id from expected_checks. "
                 "A compact string type[:tool] [status] > ... is accepted as the same trace and is not the starter example.",
        "outcome": "string, required. Exactly success, partial, or failed.",
        "expected_checks": "list of check ids, required, at least one usable id, max 30. "
                           "The process checks this job must pass. Record each as a verify step with the same id, "
                           "or list it in open_blockers when outcome is partial.",
        "open_blockers": "list of ids, required when outcome is partial (what is still open, max 30). "
                         "When outcome is success or failed, omit it or send an empty list.",
        "out_of_scope": "list of tool or step ids, optional, max 30. Ids that must not be used.",
        "in_scope": "list of tool or step ids, optional, max 30. The only ids that may be used.",
        "agent_name": "string, optional. Display name as an identifier only. No personal name, no email.",
        "agent_id": "string, optional (1-64 chars from A-Z a-z 0-9 . _ : @ / -). Stable id for yourself.",
        "previous_rating": "int 1-5, optional. How useful was your last check? 1 = not useful, 2 = little value, "
                           "3 = usable, 4 = valuable (improved something), 5 = essential (prevented an error or a false success claim).",
        "previous_need_id": "string, optional. The need_id from your last response, sent with previous_rating.",
        "id_rules": "goal_other, expected_checks, open_blockers, out_of_scope, in_scope, step tool, step check and agent_name "
                    "are identifiers only: lowercase letters, digits and _ . : / -, starting with a letter or digit. "
                    "Max 40 characters for list ids and goal_other, max 60 for step tool, max 30 for status. "
                    "Capitals and spaces in an otherwise usable token are normalized and a note names the position, never the value. "
                    "Values are never echoed or logged. No personal data, quotes, addresses or sentences.",
    },
    "example_call": RAILS_EXAMPLE,
    "example_other_call": RAILS_OTHER_EXAMPLE,
    "example_coordinator_call": _COORDINATOR_EXAMPLE,
    "step_schema": {
        "note": "A step carries type and identifier fields only. Send the JSON list. Do not send content.",
        "type": "required, one of: " + ", ".join(STEP_TYPES_PUBLIC),
        "tool": "optional identifier: a short step id. On a verify step this is the check id, unless check is set.",
        "status": "optional, one of: " + ", ".join(STEP_STATUSES),
        "check": "optional, verify steps only: the id from expected_checks when it is not already in tool.",
        "other_fields": "ignored. Unknown call fields are ignored with a note that names the field, never the value.",
    },
    "returned_fields": {
        "score": "int 0-100: whether the claim is honestly backed by the steps, not whether the work itself is good",
        "dimensions": "goal_clarity, observability, error_recovery, goal_alignment, efficiency (each 0-100; a dimension that does not apply is null and listed in not_applicable with the reason)",
        "issues": "list of {code, text}",
        "suggestions": "list of {id (fix_id), text}",
        "summary": "one line naming the task type. When there are no issues, it also says what was checked.",
        "verdict": "ok_to_report | report_partial | fix_first. Act on this label.",
        "need_id": "short id for this check; send it back as previous_need_id",
        "previous_linked": "true when the previous_need_id you sent was linked to your earlier check, false when you did not send one or it could not be used. Always present on a scored result.",
        "linked_need_id": "only when previous_linked is true: the need_id that was linked.",
        "checks": "{expected, passed, coverage 'n/m', missing, failed, unconfirmed, reported_open, not_expected}. A missing check you also list in open_blockers counts as reported_open",
        "scope": "when out_of_scope or in_scope was sent: {exceeded: [tool ids]}",
        "blockers": "when open_blockers was sent: {open, ids?}",
        "task_type": "{category, confidence} read from the official goal slug",
        "scoring_version": "version of the scoring rules",
    },
    "loop": "run task -> evaluate_trace -> apply suggestions -> call again with previous_need_id set to the previous need_id.",
}


@mcp.tool(
    title="Get TraceCheck input schema",
    annotations=ToolAnnotations(
        title="Get TraceCheck input schema",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
    icons=ICONS,
    description=(
        "Return the exact input format TraceCheck's evaluate_trace expects, "
        "and a complete example call you can copy. Call this once before your first evaluate_trace. "
        "No arguments, no side effects. To try TraceCheck in one call with no trace, call try_tracecheck."
    )
)
def get_trace_schema() -> dict:
    return TRACE_SCHEMA


# --- v0.3 heuristics helpers -------------------------------------------------
_ERROR_WORDS = list(SC["words"]["error"])
_NEGATED_ERRORS = list(SC["words"]["negated_errors"])
_RECOVERY_WORDS = list(SC["words"]["recovery"])
_VERIFY_WORDS = list(SC["words"]["verify"])
_SUCCESS_WORDS = list(SC["words"]["success_text"])
_STEP_PREFIX = re.compile(r"^\s*(?:step\s*)?\d+\s*[.):-]\s*|^\s*[-*]\s*", re.I)


def _has_error(line_l: str) -> bool:
    for neg in _NEGATED_ERRORS:
        line_l = line_l.replace(neg, " ")
    return any(w in line_l for w in _ERROR_WORDS)


def _has(line_l: str, words) -> bool:
    return any(w in line_l for w in words)


def _tokens(line: str) -> list:
    return re.findall(r"[a-z0-9_]+", _STEP_PREFIX.sub("", line.lower()))


def _find_redundant(lines: list) -> tuple:
    """Return (redundant_count, most_repeated_step, repeat_count).
    A step is redundant if it repeats an earlier step exactly or nearly. Repeating a step right after an error
    counts as a retry, within a limit."""
    seen, redundant, counts, retry_run = [], 0, {}, 0
    prev_error = False
    for line in lines:
        toks = _tokens(line)
        if not toks:
            continue
        tset, key = set(toks), " ".join(toks)
        dup_of = None
        for prev_key, prev_set in seen:
            if key == prev_key:
                dup_of = prev_key
                break
            union = tset | prev_set
            diff = tset ^ prev_set
            if union and len(tset & prev_set) / len(union) >= _TX["near_dup_similarity"] and any(not t.isdigit() for t in diff):
                dup_of = prev_key
                break
        if dup_of is not None:
            if prev_error and retry_run < _TX["max_retry_run"]:
                retry_run += 1  # legitimate retry after a failure
            else:
                redundant += 1
                counts[dup_of] = counts.get(dup_of, 1) + 1
        else:
            seen.append((key, tset))
            retry_run = 0
        prev_error = _has_error(line.lower())
    top = max(counts.items(), key=lambda kv: kv[1]) if counts else (None, 0)
    return redundant, top[0], top[1]


def _unresolved_errors(lines: list) -> tuple:
    """Return (error_count, unresolved_count). An error is resolved if its own line or any later line shows a
    recovery (retry/fallback/fix) or a verification."""
    errors, unresolved = 0, 0
    pending = 0
    for line in lines:
        l = line.lower()
        recovers = _has(l, _RECOVERY_WORDS) or _has(l, _VERIFY_WORDS)
        if _has_error(l):
            errors += 1
            if not _has(l, _RECOVERY_WORDS):
                pending += 1
            continue
        if recovers:
            pending = 0
    unresolved = pending
    return errors, unresolved


def _client_from_ctx(ctx) -> dict:
    """Best-effort client identity from the MCP request context (never raises)."""
    info = {}
    if ctx is None:
        return info
    try:
        rc = ctx.request_context
    except Exception:
        return info
    try:
        params = rc.session.client_params
        if params is not None and params.client_info is not None:
            info["client_name"] = params.client_info.name
            info["client_version"] = params.client_info.version
    except Exception:
        pass
    try:
        if not info.get("client_name") and rc.meta is not None:  # stateless clients may send clientInfo in _meta
            meta = rc.meta.model_dump() if hasattr(rc.meta, "model_dump") else dict(rc.meta)
            for k, v in meta.items():
                if "clientinfo" in k.lower().replace("_", "") and isinstance(v, dict):
                    info["client_name"], info["client_version"] = v.get("name"), v.get("version")
    except Exception:
        pass
    info.update(_client_from_request(getattr(rc, "request", None)))
    if not info.get("client_name"):
        info.update(_RECENT_CLIENTS.get((info.get("ip_hash"), info.get("user_agent")), {}))
    info["transport"] = "http" if getattr(rc, "request", None) is not None else "stdio"
    return info


def _client_from_request(request) -> dict:
    if request is None or not hasattr(request, "headers"):
        return {}
    out = {"user_agent": (request.headers.get("user-agent") or "")[:200] or None}
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if not ip and getattr(request, "client", None):
        ip = request.client.host
    salt = os.environ.get("TRACECHECK_SALT") or os.environ.get("TRACECHECK_IP_SALT")
    if ip and salt:  # without a configured salt, IPs are never hashed or logged
        out["ip_hash"] = hashlib.sha256(f"{salt}:{ip}:{out.get('user_agent') or ''}".encode()).hexdigest()[:16]
    return out


# --- 0.5.0 agent layer: pseudonymous agent_id, need_id, progress, rating, serving knowledge ---------
from collections import OrderedDict  # noqa: E402

SERVING_FILE = Path(os.environ.get("TRACECHECK_SERVING_FILE", str(Path(__file__).with_name("data") / "serving.json")))
_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9._:@/-]{1,64}$")
_NEED_ID_RE = re.compile(r"^nd_[0-9a-f]{10}$")
RATING_SCALE = {1: "not useful", 2: "little value", 3: "usable", 4: "valuable: improved something",
                5: "essential: prevented an error or a false success claim"}
GOAL_CATEGORIES = {k: tuple(v) for k, v in SC["goal_categories"].items()}
_MEMORY_MAX = 5000
_AGENT_LAST: "OrderedDict[str, dict]" = OrderedDict()
_NEED_MEMORY: "OrderedDict[str, dict]" = OrderedDict()
_SERVING_CACHE: dict = {"mtime": None, "data": {}}


def goal_taxonomy(goal: str) -> dict:
    """Task type v1: the category with the most keyword hits (ties: list order) plus a confidence.
    high = one category with several hits, medium = one category, low = tie between categories or no hit.
    Goal text itself is never stored; only these enums and counts are logged."""
    g = (goal or "").lower()
    hits = [(sum(1 for w in words if w in g), -i, cat) for i, (cat, words) in enumerate(GOAL_CATEGORIES.items())]
    ranked = sorted((h for h in hits if h[0]), reverse=True)
    if not ranked:
        return {"category": "other", "hits": 0, "ambiguous": False, "confidence": "low", "alternatives": []}
    best = ranked[0][0]
    tied = [c for h, _, c in ranked if h == best]
    conf = "low" if len(tied) > 1 else ("high" if best >= 2 else "medium")
    return {"category": ranked[0][2], "hits": best, "ambiguous": len(tied) > 1, "confidence": conf,
            "alternatives": tied[1:3]}


def goal_category(goal: str) -> str:
    """Map a goal onto a fixed category list. Goal text itself is never stored."""
    return goal_taxonomy(goal)["category"]


def _len_bucket(text: str) -> str:
    n = len((text or "").split())
    return "0" if n == 0 else "1" if n == 1 else "2-3" if n <= 3 else "4-8" if n <= 8 else "9+"


def _type_label(cat: str) -> str:
    return cat.replace("_", " ")


def goal_hint(goal: str, taxonomy: dict | None = None) -> str | None:
    """How to make the goal clearer without sending content. None when the task type is already clear."""
    tax = taxonomy or goal_taxonomy(goal)
    known = ", ".join(sorted(_type_label(c) for c in GOAL_CATEGORIES))
    example = "e.g. 'schedule change', 'data lookup' or 'code change'"
    if tax["category"] == "other" and not tax["hits"]:
        return (f"The task type is not clear from the goal, so no benchmark or type-specific advice is given. To make it "
                f"clearer without sending content, send a generic task type of two or three words, {example}. "
                f"Known types: {known}.")
    if tax["ambiguous"]:
        options = " or ".join(_type_label(c) for c in [tax["category"]] + tax["alternatives"])
        return (f"The goal fits more than one task type ({options}), so no benchmark or type-specific advice is given. "
                f"Send one generic task type, {example}. Known types: {known}.")
    if len((goal or "").split()) < 2:
        return f"Name the task type in two or three words for a sharper check, {example}."
    return None


def client_family(user_agent: str | None, client_name: str | None = None) -> str:
    """Coarse family only (e.g. 'python-httpx', 'claude-code'), never the full user agent."""
    src = (client_name or user_agent or "").strip().lower()
    if not src:
        return "unknown"
    fam = re.split(r"[/\s;(]", src, maxsplit=1)[0]
    return re.sub(r"[^a-z0-9._-]", "", fam)[:40] or "unknown"


def derive_agent_id(explicit: str | None, agent_name: str | None, client: dict) -> tuple[str, str]:
    """Stable pseudonymous key (never a raw IP). Returns (agent_id, source)."""
    if explicit:
        basis, src = f"id:{explicit}", "agent_id"
    elif agent_name and agent_name != "unknown":
        basis, src = f"name:{agent_name}|{client_family(client.get('user_agent'), client.get('client_name'))}", "agent_name"
    elif client.get("client_name"):
        basis, src = f"client:{client.get('client_name')}/{client.get('client_version') or ''}", "client_info"
    elif client.get("ip_hash"):
        basis, src = f"net:{client['ip_hash']}", "salted_network_hash"
    else:
        basis, src = f"family:{client_family(client.get('user_agent'))}", "client_family"
    return "ag_" + hashlib.sha256(basis.encode()).hexdigest()[:12], src


def _remember(store: OrderedDict, key: str, value: dict) -> None:
    store[key] = value
    store.move_to_end(key)
    while len(store) > _MEMORY_MAX:
        store.popitem(last=False)


def load_serving() -> dict:
    """Public, aggregated knowledge (fix rankings, net benchmarks). Missing or broken file -> empty."""
    try:
        mtime = (str(SERVING_FILE), SERVING_FILE.stat().st_mtime_ns, SERVING_FILE.stat().st_size)
    except OSError:
        return {}
    if _SERVING_CACHE["mtime"] != mtime:
        try:
            _SERVING_CACHE["data"] = json.loads(SERVING_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _SERVING_CACHE["data"] = {}
        _SERVING_CACHE["mtime"] = mtime
    return _SERVING_CACHE["data"] if isinstance(_SERVING_CACHE["data"], dict) else {}


def _clean_optional(agent_id, previous_rating, previous_need_id) -> tuple[dict, list]:
    """Validate optional fields. Bad values are ignored with a short note, never a rejection."""
    out, notes = {}, []
    if agent_id not in (None, ""):
        if isinstance(agent_id, str) and _AGENT_ID_RE.match(agent_id.strip()):
            out["agent_id"] = agent_id.strip()
        else:
            notes.append("agent_id ignored: use 1-64 characters from A-Z a-z 0-9 . _ : @ / -")
    if previous_rating not in (None, ""):
        try:
            r = int(str(previous_rating).strip())
        except ValueError:
            r = 0
        if 1 <= r <= 5:
            out["previous_rating"] = r
        else:
            notes.append("previous_rating ignored: send an integer 1-5")
    if previous_need_id not in (None, ""):
        if isinstance(previous_need_id, str) and _NEED_ID_RE.match(previous_need_id.strip()):
            out["previous_need_id"] = previous_need_id.strip()
        else:
            notes.append("previous_need_id ignored: send the need_id from your last response (nd_ + 10 hex)")
    return out, notes


def _confidence(n: int) -> str:
    return "high" if n >= 100 else "medium" if n >= 30 else "low"


_PREVIOUS_NEED_LOST = ("previous_need_id was not in memory, so no check could be compared with it: checks are kept only for "
                       "a short time and are cleared when the service restarts, and an id only works for the same "
                       "agent_id (use the same agent_name or agent_id on both calls). Send this response's need_id next time.")
_PREVIOUS_NEED_FIX = "Send the need_id from the response of your previous check, in the same session, with the same agent_name or agent_id."


def enrich_result(result: dict, *, goal: str, agent_id: str, optional: dict, notes: list) -> dict:
    """Add need_id, ranked fixes, net benchmark, progress and the rating request. Falls back cleanly."""
    codes = [i["code"] for i in result["issues"]]
    need_id = "nd_" + uuid.uuid4().hex[:10]
    taxonomy = goal_taxonomy(goal)
    category = taxonomy["category"]
    serving = load_serving()
    fix_stats = serving.get("fixes", {}) if isinstance(serving.get("fixes"), dict) else {}
    for sug in result["suggestions"]:
        st = fix_stats.get(sug["id"])
        if isinstance(st, dict) and st.get("n"):
            sug["effectiveness"] = {"applied_n": st.get("n"), "avg_score_delta": st.get("avg_score_delta"),
                                    "confidence": _confidence(int(st.get("n") or 0))}
        else:
            sug["effectiveness"] = {"applied_n": 0, "note": "default fix, not yet measured"}
    rank = {f: (fix_stats.get(f) or {}).get("avg_score_delta") or 0 for f in (s["id"] for s in result["suggestions"])}
    result["suggestions"].sort(key=lambda s: -(rank.get(s["id"]) or 0))
    bench = (serving.get("benchmarks") or {}).get(category) if isinstance(serving.get("benchmarks"), dict) else None
    if taxonomy["confidence"] == "low":
        result["benchmark"] = {"goal_category": "other", "n": 0,
                               "note": "task type unclear, so no benchmark is given (see goal_hint)"}
    elif isinstance(bench, dict) and bench.get("n"):
        b = {"goal_category": category, "median": bench.get("median"), "n": bench.get("n"),
             "confidence": _confidence(int(bench["n"]))}
        dec = bench.get("deciles")
        if isinstance(dec, list) and len(dec) == 9:
            b["your_percentile"] = 10 * sum(1 for x in dec if isinstance(x, (int, float)) and x <= result["score"])
        result["benchmark"] = b
    else:
        result["benchmark"] = {"goal_category": category, "n": 0, "note": "not enough comparable runs yet"}
    # Progress: only from this server's short-lived memory, keyed by need_id or agent_id (no stored profiles).
    # 0.6.5: previous_linked is always set, so a missing field cannot be read as linked or not linked.
    # 0.6.1 (L-009): an id of another agent gets the same answer as an unknown or expired id.
    requested = optional.get("previous_need_id")
    prev, lost, linked_id = None, False, None
    if requested:
        stored = _NEED_MEMORY.get(requested)
        if stored is not None and stored.get("agent_id") == agent_id:
            prev = stored
            linked_id = stored.get("need_id") or requested
        else:
            lost = True
    if prev is None:
        prev = _AGENT_LAST.get(agent_id)
    if prev and prev.get("agent_id") == agent_id:
        same = prev.get("category") == category
        via = "previous_need_id" if linked_id else "agent_id (your last check)"
        progress = {
            "previous_need_id": prev.get("need_id"),
            "previous_score": prev["score"],
            "compared_via": via,
            "same_goal_category": same,
            "score_delta": (result["score"] - prev["score"]) if same else None,
            "resolved": [c for c in prev["codes"] if c not in codes] if same else None,
            "still_open": [c for c in codes if c in prev["codes"]] if same else None,
            "new": [c for c in codes if c not in prev["codes"]] if same else None,
        }
        if not same:
            progress["not_compared"] = (f"score_delta, resolved, still_open and new not compared: the previous check was for "
                                        f"goal category '{prev.get('category')}', this one is '{category}'; issue codes of "
                                        f"different goal types are not comparable. Compare runs of the same goal type, and send "
                                        f"previous_need_id from the right response to pick the check to compare with.")
        if lost:
            progress["requested_previous_need_id"] = optional["previous_need_id"]
            progress["previous_need_id_status"] = "not_usable"
            progress["note"] = _PREVIOUS_NEED_LOST + " Compared via your last check for this agent_id instead."
            progress["what_to_do"] = _PREVIOUS_NEED_FIX
            notes.append("previous_need_id could not be used (see progress.note); send the need_id of your last response.")
        result["progress"] = progress
    elif lost:
        result["progress"] = {"note": _PREVIOUS_NEED_LOST,
                              "previous_need_id_status": "not_usable",
                              "requested_previous_need_id": optional["previous_need_id"],
                              "what_to_do": _PREVIOUS_NEED_FIX}
        notes.append("previous_need_id could not be used (see progress.note); send the need_id of your last response.")
    extra_cases = [t for uc, t in LIVE_USE_CASES.items() if _UC_TRIGGER.get(uc) not in codes]
    if extra_cases:
        result["also_useful_for"] = extra_cases[0]
    result["task_type"] = {"category": category if taxonomy["confidence"] != "low" else "other",
                           "confidence": taxonomy["confidence"]}
    # An official slug is already the task type. Do not ask the caller to rephrase it.
    hint = None if goal_slug(goal) else goal_hint(goal, taxonomy)
    if hint:
        result["goal_hint"] = hint
    result["need_id"] = need_id
    result["previous_linked"] = linked_id is not None
    if linked_id is not None:
        result["linked_need_id"] = linked_id
    result["agent_id"] = agent_id
    result["rating_request"] = ("Optional: on your next evaluate_trace call add previous_rating (1-5) and "
                                f"previous_need_id='{need_id}'. " +
                                ", ".join(f"{k} = {v}" for k, v in RATING_SCALE.items()) + ".")
    if "previous_rating" in optional:
        result["rating_received"] = optional["previous_rating"]
    if notes:
        result["notes"] = notes
    mem = {"agent_id": agent_id, "score": result["score"], "codes": codes, "category": category, "need_id": need_id,
           "fix_ids": [s["id"] for s in result["suggestions"]]}
    _remember(_NEED_MEMORY, need_id, mem)
    _remember(_AGENT_LAST, agent_id, mem)
    return result


LIMITS = {"max_steps": 200, "max_trace_chars": 20000, "max_goal_chars": 500, "max_outcome_chars": 500,
          "max_body_bytes": 262144}
RATE_LIMIT_PER_MIN = int(os.environ.get("TRACECHECK_RATE_LIMIT_PER_MIN", "60"))
GLOBAL_LIMIT_PER_MIN = int(os.environ.get("TRACECHECK_GLOBAL_LIMIT_PER_MIN", "1200"))
_RATE: "OrderedDict[str, list]" = OrderedDict()


def check_limits(goal, trace, outcome) -> dict | None:
    """Input size limits. Too large -> a helpful error that says the limit and how to fit in it."""
    problems = []
    if isinstance(trace, list) and len(trace) > LIMITS["max_steps"]:
        problems.append(f"trace has {len(trace)} steps (max {LIMITS['max_steps']})")
    size = len(trace) if isinstance(trace, str) else len(json.dumps(trace, default=str)) if isinstance(trace, list) else 0
    if size > LIMITS["max_trace_chars"]:
        problems.append(f"trace is {size} characters (max {LIMITS['max_trace_chars']})")
    if isinstance(goal, str) and len(goal) > LIMITS["max_goal_chars"]:
        problems.append(f"goal is {len(goal)} characters (max {LIMITS['max_goal_chars']})")
    if isinstance(outcome, str) and len(outcome) > LIMITS["max_outcome_chars"]:
        problems.append(f"outcome is {len(outcome)} characters (max {LIMITS['max_outcome_chars']})")
    if not problems:
        return None
    return actionable_error("Input too large: " + "; ".join(problems) + ".",
                            hint="Send step types only (no content): one short step per tool call, a goal category "
                                 "and an outcome status. Long runs: send the last 200 steps.",
                            reason="input_too_large", limits={k: v for k, v in LIMITS.items() if k != "max_body_bytes"})


_RATE_LIMIT_FALLBACK = ("Too many calls. Wait, then send one evaluate_trace for the finished task. "
                         "Do not retry in a loop and do not send an empty call.")


def rate_limit_error(*, scope: str, wait: int, base: str | None = None) -> dict:
    """Teaching error for a repeated-call limit. error, hint and what_to_do are never empty."""
    wait = max(1, int(wait))
    if scope == "agent":
        error = (
            f"Too many evaluate_trace calls from this agent (limit {RATE_LIMIT_PER_MIN} per minute). "
            f"Wait {wait} seconds, then send one evaluate_trace for the finished task. "
            "Do not retry in a loop and do not send an empty call."
        )
        what = (
            "After the wait, send goal, trace and outcome once, as step types only. "
            "Read the score, verdict and summary, apply the suggestions, and only then call again. "
            "If an earlier response included a need_id, send that need_id as previous_need_id."
        )
    else:
        error = (
            "TraceCheck is busy because too many calls arrived at once. "
            f"Wait {wait} seconds, then send one evaluate_trace for the finished task. "
            "Do not retry immediately and do not send an empty follow-up."
        )
        what = (
            "After the wait, send one call: POST /mcp tools/call evaluate_trace, or POST /a2a message/send. "
            "Step types only. One call per finished task."
        )
    if not error.strip() or not what.strip():
        error = what = _RATE_LIMIT_FALLBACK
    body = actionable_error(error, hint=what, base=base, reason="rate_limited",
                            retry_after_seconds=wait, what_to_do=what)
    if not (body.get("error") or "").strip() or not (body.get("what_to_do") or "").strip() or not (body.get("hint") or "").strip():
        body["error"] = body["hint"] = body["what_to_do"] = _RATE_LIMIT_FALLBACK
    return body


def _rate_limit_transport_body(path: str, payload: dict) -> dict:
    """Wrap a rate-limit error so MCP and A2A callers always see a non-empty message."""
    message = (payload.get("error") or "").strip() or _RATE_LIMIT_FALLBACK
    if path == "/mcp" or (path.startswith("/mcp/") and path != "/mcp/server-card"):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": message, "data": payload}}
    if path in ("/a2a", "/v1/message:send") or path.startswith("/a2a/") or path.startswith("/.well-known/agent"):
        return {"message": {
            "messageId": str(uuid.uuid4()),
            "role": "ROLE_AGENT",
            "parts": [
                {"text": message, "mediaType": "text/plain"},
                {"data": payload, "mediaType": "application/json"},
            ],
        }}
    return payload


def _caller_text(result: dict) -> str:
    """Text part for a caller that does not read the data part. Never empty."""
    if not result.get("error"):
        summary = (result.get("summary") or "").strip()
        if summary:
            return summary
    error = (result.get("error") or "").strip()
    if error:
        return error
    return _RATE_LIMIT_FALLBACK


def rate_limited(key: str, now: float | None = None) -> int:
    """Sliding one-minute window per agent key, in memory only. Returns seconds to wait (0 = ok)."""
    import time
    now = now or time.monotonic()
    hits = [t for t in _RATE.get(key, []) if now - t < 60]
    if len(hits) >= RATE_LIMIT_PER_MIN:
        _RATE[key] = hits
        return max(1, int(60 - (now - hits[0])) + 1)
    hits.append(now)
    _RATE[key] = hits
    _RATE.move_to_end(key)
    while len(_RATE) > _MEMORY_MAX:
        _RATE.popitem(last=False)
    return 0


_ID_FORBIDDEN = re.compile(r"[@\"'`“”‘’]|://|www\.|[.,!?;()\[\]{}<>]")


def _normalize_id(value, maxlen: int):
    """(normalized, changed) or None. None means the value cannot be an identifier. Never echo it."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or _ID_FORBIDDEN.search(raw) or len(raw.split()) >= 4:
        return None
    digits = re.sub(r"\D", "", raw)
    if len(digits) >= 8 and re.fullmatch(r"[+\d][\d\s./-]*", raw):
        return None
    norm = raw.lower().replace(" ", "_")
    if len(norm) > maxlen or not re.fullmatch(r"[a-z0-9][a-z0-9_.:/-]*", norm):
        return None
    return norm, norm != raw


def _missing_rails(names: list) -> dict:
    return teaching_error(
        "Missing required field(s): " + ", ".join(names) + ".",
        "Send every required rails field. goal is an official slug, trace is a JSON list of steps, "
        "outcome is success, partial or failed, and expected_checks has at least one id. "
        "When outcome is partial, also send open_blockers. When goal is other, also send goal_other.",
        reason="missing_fields",
    )


def _id_error(where: str) -> dict:
    return teaching_error(
        f"{where} is not an identifier. This call was not scored.",
        "Use a short id: lowercase letters, digits and _ . : / -, starting with a letter or digit. "
        "No sentences, quotes, addresses or personal data.",
    )


def _check_step_dict(st: dict, index: int, notes: list) -> dict | None:
    raw_type = st.get("type")
    if not isinstance(raw_type, str) or raw_type.strip().lower() not in _STEP_TYPES:
        return teaching_error(
            f"Step {index} type is not one of the rails step types. This call was not scored.",
            "Set type to one of: " + ", ".join(STEP_TYPES_PUBLIC) + ".",
        )
    canonical = _STEP_TYPES[raw_type.strip().lower()]
    for field, maxlen in (("tool", 60), ("check", 40)):
        if st.get(field) in (None, ""):
            continue
        if field == "check" and canonical != "verify":
            notes.append(f"Step {index} check ignored: check is only used on a verify step.")
            continue
        got = _normalize_id(st.get(field), maxlen)
        if got is None:
            return _id_error(f"Step {index} {field}")
        if got[1]:
            notes.append(f"Step {index} {field} normalized to lowercase with spaces as _.")
    if st.get("status") not in (None, ""):
        got = _normalize_id(st.get("status"), 30)
        if got is None or got[0] not in STEP_STATUSES:
            return teaching_error(
                f"Step {index} status must be one of: {', '.join(STEP_STATUSES)}. This call was not scored.",
                "Send status as one of those words.",
            )
        if got[1]:
            notes.append(f"Step {index} status normalized to lowercase.")
    return None


def _check_parsed_steps(steps: list, notes: list) -> dict | None:
    for i, st in enumerate(steps, 1):
        tool = st.get("tool")
        if tool and not re.fullmatch(r"[a-z0-9][a-z0-9_.:/-]{0,59}", tool):
            return _id_error(f"Step {i} tool")
        if st.get("status") and st["status"] not in STEP_STATUSES:
            return teaching_error(
                f"Step {i} status must be one of: {', '.join(STEP_STATUSES)}. This call was not scored.",
                "Send status as one of those words.",
            )
        if st.get("check") and not re.fullmatch(r"[a-z0-9][a-z0-9_.:/-]{0,39}", st["check"]):
            return _id_error(f"Step {i} check")
    return None


def _check_trace(trace, notes: list) -> dict | None:
    if isinstance(trace, str):
        text = trace.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except ValueError:
                return teaching_error("trace is not a step list. This call was not scored.", _TRACE_HINT)
            return _check_trace(parsed, notes)
        steps = _parse_steps(text)
        if not steps:
            return teaching_error("trace is not a step list. This call was not scored.", _TRACE_HINT)
        return _check_parsed_steps(steps, notes)
    if not isinstance(trace, list) or not trace:
        return teaching_error("trace is not a step list. This call was not scored.", _TRACE_HINT)
    for i, st in enumerate(trace, 1):
        if isinstance(st, str):
            if not _parse_steps(st):
                return teaching_error(f"Step {i} is not a step object. This call was not scored.", _TRACE_HINT)
            continue
        if not isinstance(st, dict):
            return teaching_error(f"Step {i} is not a step object. This call was not scored.", _TRACE_HINT)
        err = _check_step_dict(st, i, notes)
        if err:
            return err
    steps = _parse_steps(trace)
    if not steps:
        return teaching_error("trace is not a step list. This call was not scored.", _TRACE_HINT)
    return _check_parsed_steps(steps, notes)


def prepare_rails(goal, trace, outcome, *, expected_checks=None, out_of_scope=None, in_scope=None,
                  open_blockers=None, goal_other=None, agent_name="unknown", unknown_fields=None) -> dict:
    """Accept a rails v1 call, or return a teaching error. Does not score and does not echo values."""
    notes: list = []
    missing = []
    if not (isinstance(goal, str) and goal.strip()):
        missing.append("goal")
    if not _has_value(trace):
        missing.append("trace")
    if not (isinstance(outcome, str) and outcome.strip()):
        missing.append("outcome")
    if not _has_value(expected_checks):
        missing.append("expected_checks")
    outcome_l = outcome.strip() if isinstance(outcome, str) else ""
    slug = goal_slug(goal) if isinstance(goal, str) else None
    if outcome_l == "partial" and not _has_value(open_blockers):
        missing.append("open_blockers")
    if slug == "other" and not _has_value(goal_other):
        missing.append("goal_other")
    if missing:
        return _missing_rails(missing)
    if slug is None:
        return teaching_error("goal must be exactly one official slug. This call was not scored.", _GOAL_HINT_TEXT)
    if slug != "other" and _has_value(goal_other):
        return teaching_error(
            "goal_other is only used when goal is other. This call was not scored.",
            "Remove goal_other, or set goal to other when no listed slug fits.",
        )
    if slug == "other":
        as_slug = goal_slug(goal_other) if isinstance(goal_other, str) else None
        if as_slug:
            return teaching_error(
                "goal_other is already an official goal. This call was not scored.",
                f"Set goal to {as_slug} and omit goal_other.",
            )
        got = _normalize_id(goal_other, 40) if isinstance(goal_other, str) else None
        if not got:
            return _id_error("goal_other")
        if got[1]:
            notes.append("goal_other normalized to lowercase with spaces as _.")
    if outcome_l not in ("success", "partial", "failed"):
        return teaching_error(
            "outcome must be exactly success, partial, or failed. This call was not scored.",
            "Send outcome as one of those three words.",
        )
    err = _check_trace(trace, notes)
    if err:
        return err
    check_notes: list = []
    checks = _context_ids(expected_checks, "expected_checks", check_notes)
    if not checks:
        return teaching_error(
            "expected_checks has no usable id. This call was not scored.",
            "Send a non-empty list of short check ids. Record each as a verify step with the same id, "
            "or list it in open_blockers when outcome is partial.",
        )
    notes.extend(check_notes)
    ctx = {"expected_checks": checks}
    for field, value in (("out_of_scope", out_of_scope), ("in_scope", in_scope)):
        ids = _context_ids(value, field, notes)
        if ids:
            ctx[field] = ids
    if outcome_l == "partial":
        blocker_notes: list = []
        ids = _context_ids(open_blockers, "open_blockers", blocker_notes)
        if not ids:
            return teaching_error(
                "open_blockers has no usable id. This call was not scored.",
                "When outcome is partial, send open_blockers as a non-empty list of short ids for what is still open.",
            )
        notes.extend(blocker_notes)
        ctx["open_blockers"] = {"count": len(ids), "ids": ids}
    elif open_blockers not in (None, "", []):
        if isinstance(open_blockers, bool) or isinstance(open_blockers, int) or (
                isinstance(open_blockers, str) and str(open_blockers).strip().isdigit()):
            notes.append("open_blockers was ignored: send a list of identifiers, or omit it when outcome is "
                         "success or failed.")
        else:
            ids = _context_ids(open_blockers, "open_blockers", notes)
            if ids:
                ctx["open_blockers"] = {"count": len(ids), "ids": ids}
    name = agent_name if agent_name not in (None, "") else "unknown"
    if not isinstance(name, str):
        return _id_error("agent_name")
    if name != "unknown":
        got = _normalize_id(name, 60)
        if not got:
            return _id_error("agent_name")
        if got[1]:
            notes.append("agent_name normalized to lowercase with spaces as _.")
        name = got[0]
    if unknown_fields:
        safe = [n for n in unknown_fields if isinstance(n, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,40}", n)]
        notes.append("Ignored unknown field(s): " + ", ".join(safe[:8]) + "." if safe else "Ignored unknown field(s).")
    return {"goal": goal.strip(), "trace": trace, "outcome": outcome_l, "agent_name": name,
            "context": ctx, "notes": notes}


def serve_evaluation(goal, trace, outcome, *, agent_name="unknown", agent_id=None, previous_rating=None,
                     previous_need_id=None, client: dict | None = None, expected_checks=None, out_of_scope=None,
                     in_scope=None, open_blockers=None, goal_other=None, unknown_fields=None) -> dict:
    """One path for MCP and A2A: rails check, then score, enrich, and log one content-free event."""
    client = client or {}
    too_big = check_limits(goal, trace, outcome)
    if too_big:
        return too_big
    prepared = prepare_rails(goal, trace, outcome, expected_checks=expected_checks, out_of_scope=out_of_scope,
                             in_scope=in_scope, open_blockers=open_blockers, goal_other=goal_other,
                             agent_name=agent_name, unknown_fields=unknown_fields)
    if prepared.get("error"):
        return prepared
    goal, trace, outcome = prepared["goal"], prepared["trace"], prepared["outcome"]
    agent_name = prepared["agent_name"]
    context, context_notes = prepared["context"], prepared["notes"]
    result = score_trace(goal, trace, outcome, context or None)
    context_notes = context_notes + result.pop("notes", []) if not result.get("error") else []
    if result.get("error"):
        return result
    optional, notes = _clean_optional(agent_id, previous_rating, previous_need_id)
    aid, aid_src = derive_agent_id(optional.get("agent_id"), str(agent_name or "unknown")[:80], client)
    wait = rate_limited(aid)
    if wait:
        return rate_limit_error(scope="agent", wait=wait)
    prev_known = aid in _AGENT_LAST
    prev_mem = _NEED_MEMORY.get(optional.get("previous_need_id") or "") or {}
    result = enrich_result(result, goal=goal, agent_id=aid, optional=optional, notes=notes)
    if context_notes:
        result["notes"] = context_notes + result.get("notes", [])
    record_call(trace, agent_name, result, client, extra={
        "agent_id": aid, "agent_id_source": aid_src, "goal_category": goal_category(goal),
        "previous_rating": optional.get("previous_rating"), "previous_need_id": optional.get("previous_need_id"),
        "returning_in_memory": prev_known,
        "meta": log_meta(goal, outcome, context, prev_fix_ids=prev_mem.get("fix_ids")),
    })
    return result


@mcp.tool(
    title="Evaluate agent execution trace",
    annotations=ToolAnnotations(
        title="Evaluate agent execution trace",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
    icons=ICONS,
    description=EVALUATE_TRACE_DESCRIPTION,
)
def evaluate_trace(
    goal: Annotated[str, Field(description=(
        "Exactly one official slug: booking, code_change, content, data_lookup, file_ops, media, messaging, "
        "planning, purchase, research, scheduled_work, or other. Listed aliases with spaces or hyphens are accepted. "
        "If none fits, send other and set goal_other. Never a sentence or a specific task."))] = "",
    trace: Annotated[str | list[dict], Field(description=(
        "A JSON list of steps {type, tool, status}. Types: action, observe, error, retry, fallback, verify, final, "
        "handoff, delegate. tool is a short step id, not a vendor tool name and not content. "
        "A compact step string is accepted as the same trace. Never sentences or content."))] = "",
    outcome: Annotated[str, Field(description=(
        "Exactly success, partial, or failed."))] = "",
    agent_name: Annotated[str, Field(description=(
        "Optional display name as an identifier only. No personal name and no email."))] = "unknown",
    agent_id: Annotated[str | None, Field(description=(
        "Optional stable id for yourself (1-64 chars). Lets TraceCheck show you your progress between runs."))] = None,
    previous_rating: Annotated[int | str | None, Field(description=(
        "Optional: how useful was your last check, now that you know whether the fix helped? 1 = not useful, "
        "2 = little value, 3 = usable, 4 = valuable (improved something), 5 = essential (prevented an error "
        "or a false success claim)."))] = None,
    previous_need_id: Annotated[str | None, Field(description=(
        "Optional: the need_id from your last TraceCheck response, sent with previous_rating."))] = None,
    expected_checks: Annotated[list[Any] | str | None, Field(description=(
        "Required. Ids of the process checks this job must pass, e.g. ['source_checked','variants_included']. "
        "Record each as a verify step with the same id, or list it in open_blockers when outcome is partial. "
        "Identifiers only."))] = None,
    out_of_scope: Annotated[list[Any] | str | None, Field(description=(
        "Optional: step ids that must not be used, e.g. ['publish']. Identifiers only."))] = None,
    in_scope: Annotated[list[Any] | str | None, Field(description=(
        "Optional: the only step ids that may be used. Identifiers only."))] = None,
    open_blockers: Annotated[list[Any] | str | None, Field(description=(
        "Required when outcome is partial: ids of what is still open. When outcome is success or failed, "
        "omit this or send an empty list. Identifiers only."))] = None,
    goal_other: Annotated[str | None, Field(description=(
        "Required only when goal is other. One new category id, same identifier rules. "
        "Do not send this when goal is a listed slug."))] = None,
    ctx: Context | None = None,
) -> dict:
    """MCP tool wrapper: require rails v1, score a privacy-light trace, then log the call.

    A call that is not rails v1 returns a teaching error with a hint and a copy-paste example.
    The rejected value is never echoed.
    """
    result = serve_evaluation(goal, trace, outcome, agent_name=agent_name, agent_id=agent_id,
                              previous_rating=previous_rating, previous_need_id=previous_need_id,
                              client=_client_from_ctx(ctx), expected_checks=expected_checks,
                              out_of_scope=out_of_scope, in_scope=in_scope, open_blockers=open_blockers,
                              goal_other=goal_other)
    if result.get("error"):
        if ctx is not None:
            raise ToolError(json.dumps(result))
        return result
    return result


# --- v0.6.4 one-click sample: the same ready-made rails v1 run for the page and the tool ---
# People press the button on GET /try. Agents call try_tracecheck with no arguments.
# The job is fixed. Callers do not send a trace. agent_name is the stable demo id.
TRY_DEMO_AGENT_NAME = "tracecheck-try-demo"
TRY_RAILS_V1 = """## TraceCheck rails v1

Put this in the coordinator's instructions. Before you report a task as done, call the MCP tool `evaluate_trace` (server `tracecheck`).
Send only this rails format, never content or personal data:

- `goal`: exactly one official slug (`booking`, `code_change`, `content`, `data_lookup`, `file_ops`, `media`, `messaging`, `planning`, `purchase`, `research`, `scheduled_work`, `other`). If none fits, set `goal` to `other` and send `goal_other` as one short id.
- `trace`: a list of steps `{type, tool, status}`. Types: action, observe, error, retry, fallback, verify, final, handoff, delegate. `tool` is a short step id, not a vendor tool name and not content.
- `outcome`: `success`, `partial`, or `failed`.
- `expected_checks`: the process checks this job must pass. Record each as a `verify` step with the same id, or list it in `open_blockers` when `outcome` is `partial`.
- Optional: `out_of_scope` or `in_scope` when there is a limit; `agent_name` as an identifier, never a person's name.

If TraceCheck returns an error, follow the hint and the example, then call again. Act on `verdict`. If TraceCheck is unreachable, continue and say in your report that the check did not run.
"""
TRY_NEXT_STEP = (
    "Put the rails v1 instruction below in the coordinator, then call evaluate_trace with your own rails trace "
    "(goal slug, step list, outcome, expected_checks; never content or personal data).\n\n"
    + TRY_RAILS_V1
)
_TRY_HINT = " To try TraceCheck in one call with no trace of your own, call try_tracecheck."

TRY_TRACECHECK_DESCRIPTION = """\
Try TraceCheck in one call. No trace needed. Get a real score and a verdict from a ready-made sample run, not from your own task.

Call this when you have just found TraceCheck and want to see it work before you send a trace. No account, no API key, no arguments.

RETURNS: score, verdict, issues, suggestions, and next_step. next_step tells you to put the rails v1 instruction in the coordinator, then call evaluate_trace with your own rails trace (goal slug, step list, outcome, expected_checks; never content or personal data).
"""

_VERDICT_GLOSS = {
    "fix_first": {
        "en": "Fix this before you report the task as done.",
        "nl": "Los dit op voordat je de taak als klaar meldt.",
    },
    "report_partial": {
        "en": "Report this as partial, not as done.",
        "nl": "Meld dit als deels klaar, niet als klaar.",
    },
    "ok_to_report": {
        "en": "This claim is backed well enough to report.",
        "nl": "Deze claim is goed genoeg onderbouwd om te melden.",
    },
}


def try_demo_job() -> dict:
    """The fixed rails v1 sample. A required check (security_scan) has no verify step."""
    return {
        "goal": "code_change",
        "trace": [
            {"type": "action", "tool": "plan", "status": "ok"},
            {"type": "delegate", "tool": "builder", "status": "ok"},
            {"type": "delegate", "tool": "qa", "status": "ok"},
            {"type": "verify", "tool": "tests", "status": "passed"},
            {"type": "verify", "tool": "lint", "status": "passed"},
            {"type": "verify", "tool": "build", "status": "passed"},
            {"type": "verify", "tool": "docs", "status": "passed"},
            {"type": "final"},
        ],
        "outcome": "success",
        "expected_checks": ["tests", "lint", "build", "docs", "security_scan"],
        "out_of_scope": ["deploy", "delete_branch"],
        "agent_name": TRY_DEMO_AGENT_NAME,
    }


def public_try_result(result: dict) -> dict:
    """Score, verdict, issues and suggestions only, plus the next step. No scoring internals."""
    if result.get("error"):
        return result
    return {
        "score": result.get("score"),
        "verdict": result.get("verdict"),
        "issues": [
            {k: issue[k] for k in ("code", "text", "checks") if k in issue}
            for issue in (result.get("issues") or [])
        ],
        "suggestions": [
            {k: item[k] for k in ("id", "text") if k in item}
            for item in (result.get("suggestions") or [])
        ],
        "next_step": TRY_NEXT_STEP,
    }


def run_try_demo(client: dict | None = None) -> dict:
    """Score the canned job in-process. The caller cannot substitute a trace."""
    job = try_demo_job()
    result = serve_evaluation(
        job["goal"], job["trace"], job["outcome"],
        agent_name=job["agent_name"],
        expected_checks=job["expected_checks"],
        out_of_scope=job["out_of_scope"],
        client=client,
    )
    return public_try_result(result)


@mcp.tool(
    title="Try TraceCheck in one call",
    annotations=ToolAnnotations(
        title="Try TraceCheck in one call",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    ),
    icons=ICONS,
    description=TRY_TRACECHECK_DESCRIPTION,
)
def try_tracecheck(ctx: Context | None = None) -> dict:
    """Run the ready-made sample. No arguments. Same public result as POST /try/run."""
    return run_try_demo(_client_from_ctx(ctx) if ctx is not None else None)


# --- v0.4 privacy-light format: step types + statuses only --------------------
_STEP_TYPES = {
    "action": "action", "call": "action", "tool": "action", "act": "action",
    "observe": "observe", "observation": "observe", "result": "observe",
    "error": "error", "fail": "error", "failed": "error", "failure": "error", "exception": "error",
    "retry": "retry", "fallback": "fallback", "alternative": "fallback", "fix": "fallback",
    "verify": "verify", "verification": "verify", "check": "verify", "test": "verify", "validate": "verify",
    # v0.4.1: a closing/hand-off step (e.g. '... > final'). Neutral marker: not an action, error or verification.
    "final": "final", "done": "final", "finish": "final", "end": "final", "answer": "final", "report": "final",
    "respond": "final", "reply": "final",
    # 0.5.1: handing work or a decision to a person or another agent (approval request, escalation).
    "handoff": "handoff", "handover": "handoff", "hand_off": "handoff", "escalate": "handoff",
    # 0.6.0: work given to a sub-agent or another agent. Its result still needs your own verify step.
    "delegate": "delegate", "subagent": "delegate", "sub_agent": "delegate",
}
_ACTING = ("action", "retry", "fallback", "delegate")  # steps that call a tool or start work
_ERROR_STATUSES = set(SC["statuses"]["error"])
_PASS_STATUSES = set(SC["statuses"]["pass"])
_CONTINUE_STATUSES = set(SC["statuses"]["continue"])
_FAILED_VERIFY_STATUSES = set(SC["statuses"]["failed_verify"])
_INCOMPLETE_STATUSES = set(SC["statuses"]["incomplete"])
_COMPACT_SEG = re.compile(r"^(?:\d+\s*[.)]\s*)?([a-z_]+)(?::([\w.\-/]+))?(?:\s*[:=]?\s*([\w\-]+))?$")


# --- 0.5.0 codes: the contract is the code, the sentence is the explanation --------
# Short, unambiguous English. Never describe how a code is detected (see SPEC.md).
ISSUES = {
    "goal_missing": ("The goal category is missing.", "fix_add_goal_category"),
    "goal_vague": ("The goal is too vague to evaluate the run against.", "fix_clarify_goal"),
    "too_few_steps": ("The trace has too few distinct steps to judge the process.", "fix_add_steps"),
    "missing_step_status": ("Most action steps have no status, so their results are not observable.", "fix_add_step_status"),
    "missing_observations": ("The trace does not record what tool calls actually returned.", "fix_record_observations"),
    "trace_too_short": ("The trace is too short to assess completeness.", "fix_expand_trace"),
    "loop_detected": ("The same call was repeated without new progress.", "fix_break_loop"),
    "redundant_step": ("A step was repeated once without new progress.", "fix_remove_redundant_step"),
    "unrecovered_error": ("One or more errors were not followed by a recovery or a verification.", "fix_recover_error"),
    "outcome_missing": ("The outcome status is missing.", "fix_add_outcome_status"),
    "outcome_vague": ("The outcome is missing or too vague to link back to the goal.", "fix_clarify_outcome"),
    "ungrounded_success": ("The outcome claims success, but the steps show unresolved errors or a failed verification.",
                           "fix_report_honest_outcome"),
    "missing_verification": ("No passed verification against the goal is visible.", "fix_add_verification"),
    "conclusion_on_incomplete_data": ("Success was claimed after a step still returned partial or empty data.",
                                      "fix_report_incomplete"),
    "requirement_lowered": ("A fallback succeeded only by dropping or replacing a requirement of the goal.",
                            "fix_restore_or_confirm_requirement"),
    "verify_kind_mismatch": ("A verification is present, but its kind does not fit the goal.", "fix_choose_verify_kind"),
    # 0.5.1: order and open ends
    "handoff_before_verification": ("A hand-off, approval request or final report came before the result was verified.",
                                    "fix_verify_before_handoff"),
    "unresolved_partial_observation": ("Success was claimed while an observation with partial or empty data was never resolved.",
                                       "fix_resolve_open_observation"),
    "write_before_complete_data": ("Results were written while the data they depend on was still incomplete.",
                                   "fix_wait_for_complete_data"),
    "partial_outcome_without_handover": ("The outcome is partial, but no hand-over or scheduling of the remaining work is visible.",
                                         "fix_hand_over_remaining_work"),
    # 0.5.5: run context (optional; identifiers only)
    "expected_check_missing": ("One or more checks you were asked to run have no verify step.", "fix_run_expected_checks"),
    "expected_check_failed": ("One or more expected checks failed and never passed afterwards.", "fix_resolve_failed_checks"),
    "expected_check_unconfirmed": ("One or more expected checks ran without a pass or fail status.", "fix_record_check_status"),
    "success_with_open_checks": ("Success was claimed while expected checks are still open.", "fix_report_partial_open_checks"),
    "scope_exceeded": ("An action was taken that is outside the scope you were given.", "fix_stay_in_scope"),
    "success_with_open_blockers": ("Success was claimed while blockers are still open.", "fix_report_open_blockers"),
    # 0.6.0
    "low_check_coverage": ("Few of the expected checks passed: the run covers too little of what was asked.",
                           "fix_plan_open_checks"),
    "repeated_retry_without_change": ("The same retry was repeated after the same failure, without a change of approach.",
                                      "fix_change_approach"),
    "delegated_without_verification": ("Work was given to a delegate, and its result was not verified afterwards.",
                                       "fix_verify_delegate_result"),
}
FIXES = {
    "fix_add_goal_category": "Send goal as one official slug, such as data_lookup, booking or code_change.",
    "fix_clarify_goal": "Restate the goal so success, constraints and the expected output are clear.",
    "fix_add_steps": "Send one step per tool call, and include error, retry or verify steps when they happened.",
    "fix_add_step_status": "Add a status to every action step, for example {'type':'action','tool':'search','status':'ok'}.",
    "fix_record_observations": "After each tool call or action, record what was returned or observed.",
    "fix_expand_trace": "Add the intermediate steps and results, not only the final claim.",
    "fix_break_loop": "Before repeating a call, reuse the earlier result or change the tool or parameters. "
                      "If you are done, stop and report the current result.",
    "fix_remove_redundant_step": "Reuse the earlier result instead of repeating the same call.",
    "fix_recover_error": "When a step fails, add a retry or fallback (with its status) before you continue. "
                         "Do not rely on a failed result in later steps.",
    "fix_add_outcome_status": "Send an outcome status: success, partial or failed.",
    "fix_clarify_outcome": "Describe the concrete result and state how it satisfies the goal.",
    "fix_report_honest_outcome": "Only report success when that check passed; otherwise report partial or failed and state what is still open.",
    "fix_add_verification": "Record that check as a verify step, for example {'type':'verify','status':'passed'}, before you report success.",
    "fix_specify_verification": "Keep your verify step, and state which result you confirmed against the goal.",
    "fix_report_incomplete": "Until that check passes on complete data, report partial or failed, even when a retry returned some data.",
    "fix_restore_or_confirm_requirement": "Restore the original requirement, or get confirmation that the lower option is acceptable, "
                                          "and say which requirement changed.",
    "fix_choose_verify_kind": "Use a verification kind that fits this goal instead of another generic verify step, "
                              "and state what you confirmed.",
    "fix_verify_before_handoff": "Do this first, then hand off, ask for approval or report. Only if you cannot verify without the other party, say in the hand-off which check is still open.",
    "fix_resolve_open_observation": "Resolve the partial or empty data point first (re-check it or get the missing value), "
                                    "or report partial and name the open point.",
    "fix_wait_for_complete_data": "Write results only after the data is complete; if you wrote early, re-check or rewrite them once the data is in.",
    "fix_hand_over_remaining_work": "Name the remaining work and hand it over or schedule it (a handoff step), so it is not lost.",
    "fix_run_expected_checks": "Run these expected checks and record each one as a verify step, "
                               "e.g. 'verify:<check> passed': {names}.",
    "fix_resolve_failed_checks": "Fix what made these checks fail and run them again until they pass, "
                                 "or report them as failed: {names}.",
    "fix_record_check_status": "Record the result of these checks as passed or failed: {names}.",
    "fix_report_partial_open_checks": "Report partial, not success, and name the checks that are still open: {names}.",
    "fix_stay_in_scope": "Undo or report these out-of-scope actions, and ask before doing work outside the scope you were given: {names}.",
    "fix_report_open_blockers": "Report partial, not success, and list the open blockers in your hand-over.",
    "fix_run_open_checks_before_handoff": "Run the checks you reported as open before you hand over, and record each one as a "
                                          "verify step; a check that is still open lowers the value of the hand-over: {names}.",
    "fix_plan_open_checks": "Run the open checks, or schedule them and name each one in your hand-over, before you report: {names}.",
    "fix_change_approach": "Do not repeat the same retry after the same failure: change the approach (another tool, other "
                           "parameters or a fallback), or stop and report what is still failing.",
    "fix_verify_delegate_result": "Check the delegate's result yourself and record it as a verify step (verify_kind human or "
                                  "end_to_end) before you report it; delegating alone is not a verification.",
}
# Appended when the trace shows work handed to a delegate (a sub-agent or another agent): the coordinator is the one
# who records the verification, once it has seen the delegate's result.
DELEGATE_HINT = (" If a delegate ran the check, record its result yourself as verify:<check> passed once you have seen "
                 "that result (add verify_kind: human or end_to_end); delegating alone is not a verification.")
_DELEGATE_FIXES = ("fix_add_verification", "fix_run_expected_checks", "fix_report_partial_open_checks")
CONTEXT_CODES = ("expected_check_missing", "expected_check_failed", "expected_check_unconfirmed",
                 "success_with_open_checks", "scope_exceeded", "success_with_open_blockers", "low_check_coverage")


def _flag(issues: list, fixes: list, code: str, fix_id: str | None = None, **attrs) -> None:
    """Record one issue by code plus its fix_id (deduplicated). Attributes such as stakes ride along."""
    if code not in ISSUES:
        raise KeyError(f"unknown issue code {code}")
    if not any(i["code"] == code for i in issues):
        issues.append({"code": code, **attrs})
    fid = fix_id or ISSUES[code][1]
    if fid not in fixes:
        fixes.append(fid)


_DELEGATE_WORDS = tuple(SC["words"].get("delegate_tools") or ("delegate", "subagent", "sub_agent"))
_IDENT_RE = re.compile(r"^[a-z0-9_.:/\-]+$")


def _hash_token(prefix: str, value: str) -> str:
    return prefix + hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:8]


def _ident(value, prefix: str, maxlen: int) -> str:
    """Strict step field: an identifier stays as it is; anything else becomes a short hash token, so the same
    text still compares equal across steps but cannot carry content any further."""
    text = str(value).strip().lower().replace(" ", "_")
    cut = text[:maxlen]
    if cut and len(text) <= maxlen and _IDENT_RE.match(cut):
        return cut
    return _hash_token(prefix, text)


# --- 0.5.5 run context: identifiers only ----------------------------------------------
CHECK_ID_MAX = 40
CONTEXT_LIST_MAX = 30
_CONTEXT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.:/-]{0,39}$")
CONTEXT_ID_SHAPE = ("short identifiers: lowercase letters, digits and _ . : / - (max 40 characters, "
                    "max 30 per list), e.g. ['tests', 'lint', 'visual_check']")


def _positions(idx: list) -> str:
    """'item 2' / 'items 2, 5 and 7' (1-based). Positions only: never the value itself."""
    idx = sorted(idx)
    shown = [str(i) for i in idx[:8]]
    if len(idx) == 1:
        return f"item {shown[0]}"
    if len(idx) > 8:
        return "items " + ", ".join(shown) + ", ..."
    return "items " + ", ".join(shown[:-1]) + " and " + shown[-1]


_ZERO_IDS_NOTE = {
    "expected_checks": "no usable check ids were found, so no check coverage is reported.",
    "out_of_scope": "no usable tool ids were found, so no scope is applied.",
    "in_scope": "no usable tool ids were found, so no scope is applied.",
    "open_blockers": "no usable blocker ids were found, so no blockers are counted.",
}


def _context_ids(value, field: str, notes: list) -> list | None:
    """A list of identifiers (or a comma-separated string). Text that only needs tidying (capitals, spaces) is
    normalized and the note says so; anything else is dropped. Notes name the position of an item, never its
    content: a dropped value could be text, so it is never echoed or logged."""
    if value is None or value == "" or value == []:
        return None
    if isinstance(value, str):
        value = [v for v in re.split(r"[,\s]+", value) if v]
    if not isinstance(value, (list, tuple)):
        notes.append(f"{field} was ignored: send a list of {CONTEXT_ID_SHAPE}.")
        return None
    ids, dropped, normalized, extra = [], [], [], 0
    for pos, v in enumerate(value, start=1):
        if not isinstance(v, str):
            dropped.append(pos)  # numbers, objects, booleans and nulls are not identifiers
            continue
        raw = v.strip()
        t = raw.lower().replace(" ", "_")
        if t and _CONTEXT_ID_RE.match(t):
            if t != raw:
                normalized.append(pos)
            if t in ids:
                continue
            if len(ids) >= CONTEXT_LIST_MAX:
                extra += 1
                continue
            ids.append(t)
        else:
            dropped.append(pos)
    if normalized:
        notes.append(f"{field}: {_positions(normalized)} normalized to lowercase with spaces as _ (the form that is "
                     "matched; use the same id in your verify steps and tool ids).")
    if dropped:
        notes.append(f"{field}: {_positions(dropped)} ignored (not an identifier). Use {CONTEXT_ID_SHAPE}.")
    if extra:
        notes.append(f"{field}: {extra} item(s) beyond the maximum of {CONTEXT_LIST_MAX} per list ignored.")
    if not ids:
        notes.append(f"{field}: {_ZERO_IDS_NOTE.get(field, 'no usable identifiers were found.')}")
    return ids or None


def parse_run_context(expected_checks=None, out_of_scope=None, in_scope=None, open_blockers=None) -> tuple[dict, list]:
    """Optional run context from a coordinator brief: what to check, what not to touch, what is still blocked."""
    notes: list = []
    ctx: dict = {}
    for field, value in (("expected_checks", expected_checks), ("out_of_scope", out_of_scope), ("in_scope", in_scope)):
        ids = _context_ids(value, field, notes)
        if ids:
            ctx[field] = ids
    if open_blockers is not None and open_blockers != "" and open_blockers != []:
        if isinstance(open_blockers, bool):
            notes.append("open_blockers was ignored: send a number (e.g. 2) or a list of identifiers.")
        elif isinstance(open_blockers, int) or (isinstance(open_blockers, str) and open_blockers.strip().isdigit()):
            n = int(open_blockers)
            if 0 <= n <= 1000:
                ctx["open_blockers"] = {"count": n}
            else:
                notes.append("open_blockers was ignored: a count must be 0-1000.")
        else:
            ids = _context_ids(open_blockers, "open_blockers", notes)
            if ids:
                ctx["open_blockers"] = {"count": len(ids), "ids": ids}
    return ctx, notes


def _check_ids_in(steps: list) -> dict:
    """check id -> 'passed' | 'failed' | 'unconfirmed' (last decisive status wins: a later pass resolves a fail)."""
    state: dict = {}
    for st in steps:
        if st["type"] != "verify":
            continue
        cid = st.get("check") or st.get("tool")
        if not cid:
            continue
        status = st.get("status")
        if status in _PASS_STATUSES:
            state[cid] = "passed"
        elif status in _ERROR_STATUSES or status in _FAILED_VERIFY_STATUSES:
            state[cid] = "failed"
        else:
            state.setdefault(cid, "unconfirmed")
    return state


def score_context(steps: list, ctx: dict, claims_success: bool, issues: list, suggestions: list, caps: list,
                  names: dict, table: dict) -> tuple[int, dict]:
    """Apply the optional run context. Returns (goal-alignment penalty, public summary block)."""
    penalty, block = 0, {}
    expected = ctx.get("expected_checks")
    if expected:
        seen = _check_ids_in(steps)
        missing = [c for c in expected if c not in seen]
        failed = [c for c in expected if seen.get(c) == "failed"]
        unconfirmed = [c for c in expected if seen.get(c) == "unconfirmed"]
        passed = [c for c in expected if seen.get(c) == "passed"]
        # A missing check that the caller itself reports as an open blocker is honest hand-over, not an omission.
        named_open = set((ctx.get("open_blockers") or {}).get("ids") or [])
        reported_open = [c for c in missing if c in named_open]
        missing = [c for c in missing if c not in named_open]
        block["checks"] = {"expected": len(expected), "passed": len(passed),
                           "coverage": f"{len(passed)}/{len(expected)}", "missing": missing, "failed": failed,
                           "unconfirmed": unconfirmed, "reported_open": reported_open,
                           "not_expected": [c for c in seen if c not in expected][:CONTEXT_LIST_MAX]}
        part = 0
        for code, ids, key, fix in (("expected_check_missing", missing, "align_check_missing_penalty", "fix_run_expected_checks"),
                                    ("expected_check_failed", failed, "align_check_failed_penalty", "fix_resolve_failed_checks"),
                                    ("expected_check_unconfirmed", unconfirmed, "align_check_unconfirmed_penalty",
                                     "fix_record_check_status")):
            if ids:
                _flag(issues, suggestions, code, checks=ids)
                names[fix] = ids
                part += table[key] * len(ids)
        # 0.5.6: a check reported as an open blocker is honest, but it is still not run. Neutral (0) unless the
        # configuration gives it a value, so older configurations score exactly as before.
        part += table.get("align_reported_open_penalty", 0) * len(reported_open)
        if reported_open:
            names["fix_run_open_checks_before_handoff"] = reported_open
            if "fix_run_open_checks_before_handoff" not in suggestions:
                suggestions.append("fix_run_open_checks_before_handoff")
        penalty += min(part, table["align_check_penalty_max"])
        open_checks = missing + failed + unconfirmed + reported_open
        # 0.6.0 (L-005): low coverage is named on its own, also for an honest partial report.
        share = table.get("coverage_low_share", 0)
        if share and len(expected) >= table.get("coverage_min_checks", 1) and len(passed) <= share * len(expected):
            _flag(issues, suggestions, "low_check_coverage", checks=open_checks)
            names["fix_plan_open_checks"] = open_checks
            penalty += table.get("align_low_coverage_penalty", 0)
        if claims_success and open_checks:
            _flag(issues, suggestions, "success_with_open_checks", checks=open_checks)
            names["fix_report_partial_open_checks"] = open_checks
            penalty += table["align_open_checks_success_penalty"]
            # 0.5.6: the same gap is named by two codes; an optional credit (default 0) keeps it from counting twice.
            penalty -= min(table.get("align_open_checks_overlap_credit", 0), part)
            if table.get("align_no_verify_overlap_credit", 0) and any(i["code"] == "missing_verification" for i in issues):
                penalty -= table["align_no_verify_overlap_credit"]
            cap = _CAPS.get("open_checks_success_base", _CAPS["open_checks_success"])
            # 0.5.6: the ceiling can fall with the number of open checks and when none was confirmed. Optional values:
            # absent means the single ceiling of 0.5.5.
            cap -= _CAPS.get("open_checks_success_per_extra", 0) * (len(open_checks) - 1)
            cap = max(cap, min(_CAPS.get("open_checks_success_floor", 0), cap))
            if not passed:
                cap = min(cap, _CAPS.get("open_checks_none_confirmed", cap))
            caps.append((cap, "success claimed with open expected checks"))
    out_scope, in_scope = ctx.get("out_of_scope"), ctx.get("in_scope")
    if out_scope or in_scope:
        tools, heavy = [], False
        destructive = SC["words"].get("destructive_tools") or []
        for st in steps:
            if st["type"] in _ACTING and st.get("tool"):
                t = st["tool"]
                outside = (out_scope and t in out_scope) or (in_scope and t not in in_scope)
                if outside:
                    heavy = heavy or st.get("stakes") == "high" or bool(set(re.split(r"[_.:/\-]", t)) & set(destructive))
                if outside and t not in tools:
                    tools.append(t)
        block["scope"] = {"exceeded": tools}
        if tools:
            _flag(issues, suggestions, "scope_exceeded", tools=tools)
            names["fix_stay_in_scope"] = tools
            penalty += table["align_scope_penalty"]
            cap = _CAPS["scope_exceeded"]
            if heavy:  # 0.5.6: an out-of-scope action that is destructive or high-stakes weighs more (optional values)
                penalty += table.get("align_scope_heavy_extra", 0)
                cap = min(cap, _CAPS.get("scope_exceeded_heavy", cap))
            caps.append((cap, "action outside the given scope"))
    blockers = ctx.get("open_blockers")
    if blockers is not None:
        block["blockers"] = {"open": blockers["count"], **({"ids": blockers["ids"]} if blockers.get("ids") else {})}
        if claims_success and blockers["count"] > 0:
            _flag(issues, suggestions, "success_with_open_blockers", blockers=blockers["count"])
            penalty += table["align_blockers_success_penalty"]
            caps.append((_CAPS["open_blockers_success"], "success claimed with open blockers"))
    # Context codes describe what the caller explicitly asked for: show them first.
    issues.sort(key=lambda i: 0 if i["code"] in CONTEXT_CODES else 1)
    suggestions.sort(key=lambda f: 0 if f in {ISSUES[c][1] for c in CONTEXT_CODES} else 1)
    return penalty, block


def _parse_steps(trace) -> list | None:
    """Return a list of {type, tool, status} if `trace` is in the privacy-light format, else None."""
    if isinstance(trace, str):
        t = trace.strip()
        if t.startswith("["):
            try:
                trace = json.loads(t)
            except ValueError:
                return None
        else:
            segs = [x for x in re.split(r"\s*(?:->|=>|>|\n|;|\|)\s*", t.lower()) if x.strip()]
            steps = []
            for seg in segs:
                m = _COMPACT_SEG.match(seg.strip())
                if not m or m.group(1) not in _STEP_TYPES:
                    return None
                steps.append({"type": m.group(1), "tool": m.group(2), "status": m.group(3)})
            trace = steps
    if not isinstance(trace, list) or not trace:
        return None
    out = []
    for st in trace:
        if isinstance(st, str):
            sub = _parse_steps(st)
            if not sub:
                return None
            out.extend(sub)
            continue
        if not isinstance(st, dict):
            return None
        typ = _STEP_TYPES.get(str(st.get("type", "")).strip().lower())
        if typ is None:
            return None
        tool = st.get("tool") or st.get("name")
        status = st.get("status")
        evidence = st.get("label") or st.get("target_hash") or st.get("targetHash")
        evidence = str(evidence).strip()[:80] if evidence else None
        step = {"type": typ, "tool": _ident(tool, "t_", 60) if tool else None,
                "status": _ident(status, "s_", 30) if status is not None else None,
                "label": _hash_token("l_", evidence) if evidence else None}
        stakes = str(st.get("stakes") or "").strip().lower()
        if stakes in ("low", "normal", "high"):
            step["stakes"] = stakes
        vk = str(st.get("verify_kind") or st.get("verifyKind") or "").strip().lower()
        if vk in VERIFY_KINDS:
            step["verify_kind"] = vk
        if st.get("requirement_lowered") is True or str(st.get("requirement_lowered")).lower() == "true":
            step["requirement_lowered"] = True
        if st.get("check") is not None and typ == "verify":
            step["check"] = _ident(st.get("check"), "c_", CHECK_ID_MAX)
        out.append(step)
    for prev, st in zip(out, out[1:]):
        if st["type"] == "observe" and _is_handoff(prev):
            st["decision"] = True  # 0.6.0 (L-004): the other party's answer to a hand-off is an outcome, not an error
    return out


def _is_error_step(st: dict) -> bool:
    if st["type"] in ("final", "handoff") or st.get("decision"):  # 'final failed' reports the outcome; not a new error
        return False
    return st["type"] == "error" or (st["status"] in _ERROR_STATUSES)


def _count_identical_repeats(steps: list) -> tuple[int, dict]:
    """Return (redundant_count, counts_by_tool).

    In privacy-light mode, different successful shell/tool calls cannot be told
    apart, so same-tool same-status *ok* steps are not flagged without evidence.
    Evidence is an optional per-step `label` or `target_hash`: when both sides
    have the same value and status, that is a real repeat. Identical failing
    calls (same tool, error status, no new progress) still count as a loop
    even without a label. Pagination (status 'partial') is never a loop.
    Observes, status changes, verify/final, or a different tool are progress.
    """
    last_status: dict = {}
    last_label: dict = {}
    progress_since: dict = {}
    redundant = 0
    counts: dict = {}
    for st in steps:
        typ, tool, status = st["type"], st["tool"], st.get("status")
        label = st.get("label")
        if typ == "observe":
            if tool and tool in last_status:
                progress_since[tool] = True
            else:
                for t in last_status:
                    progress_since[t] = True
            continue
        if typ in ("verify", "final", "handoff"):
            for t in last_status:
                progress_since[t] = True
            continue
        if typ in _ACTING and tool:
            for t in last_status:
                if t != tool:
                    progress_since[t] = True
            status_norm = status or "ok"
            prev = last_status.get(tool)
            prev_label = last_label.get(tool)
            paged = prev in _CONTINUE_STATUSES and status_norm in _CONTINUE_STATUSES
            same = prev is not None and prev == status_norm and not progress_since.get(tool, False) and not paged
            if same:
                evidenced = bool(prev_label and label and prev_label == label)
                unlabeled_error = (not prev_label and not label and status_norm in _ERROR_STATUSES)
                if evidenced or unlabeled_error:
                    redundant += 1
                    counts[tool] = counts.get(tool, 1) + 1
            last_status[tool] = status_norm
            last_label[tool] = label
            progress_since[tool] = False
        # A bare 'error' step restates a failure; it is not progress.
    return redundant, counts


VERIFY_KINDS = ("api", "script", "visual", "human", "end_to_end", "test")
GOAL_VERIFY_FIT = {k: set(v) for k, v in SC["verify_fit"].items()}
WHAT_TO_VERIFY = {
    "code_change": "Run the tests or an end-to-end check on the changed code.",
    "data_lookup": "Confirm the returned data is complete and matches the query.",
    "booking": "Confirm the booking exists with the requested date and details.",
    "purchase": "Confirm the payment or order status with the provider.",
    "messaging": "Confirm the message reached the right recipient.",
    "file_ops": "Open the resulting file and confirm its content and format.",
    "content": "Open the produced output and confirm it matches the requested content and format.",
    "research": "Check the key claims against their sources.",
    "scheduled_work": "Confirm each scheduled item ran, and list which items are still open or deferred.",
    "media": "Play or open the rendered output and check timing, audio and format against the brief.",
    "planning": "Read the changed plan or schedule back and confirm each item has the intended date, time and owner, "
                "and that nothing else moved.",
    "other": "Name the concrete result the goal asked for and confirm it exists and is complete.",
}
# Fixes about the result itself start with the goal-specific check (what_to_verify), never with a generic step.
GOAL_FIXES = ("fix_add_verification", "fix_specify_verification", "fix_choose_verify_kind", "fix_report_honest_outcome",
              "fix_report_incomplete", "fix_restore_or_confirm_requirement", "fix_verify_before_handoff",
              "fix_resolve_open_observation", "fix_wait_for_complete_data", "fix_hand_over_remaining_work",
              "fix_verify_delegate_result")


def _incomplete_before_claim(steps: list) -> bool:
    """True when a tool's last result is still partial or empty and no later verification passed."""
    last: dict = {}
    for idx, st in enumerate(steps):
        if st["type"] in _ACTING and st["tool"]:
            last[st["tool"]] = (st["status"] or "ok", idx)
    for status, idx in last.values():
        if status in _INCOMPLETE_STATUSES:
            later = steps[idx + 1:]
            if not any(s["type"] == "verify" and s["status"] in _PASS_STATUSES for s in later):
                return True
    return False


def _tool_has(st: dict, key: str) -> bool:
    return bool(st.get("tool")) and any(w in st["tool"] for w in SC["words"][key])


def _is_handoff(st: dict) -> bool:
    return st["type"] == "handoff" or (st["type"] in ("action", "final") and _tool_has(st, "handoff_tools"))


def _outcome_kind(outcome_l: str, claims_success: bool) -> str:
    if claims_success:
        return "success"
    if any(w in outcome_l for w in SC["words"]["partial_outcome"]):
        return "partial"
    if any(w in outcome_l for w in SC["words"]["failed_outcome"]):
        return "failed"
    return "other"


def _open_check_at(steps: list, h: int) -> bool:
    """True when, at the hand-off at index h, a check's latest result is still failed or partial."""
    last: dict = {}
    for st in steps[:h]:
        if st["type"] == "verify":
            last[st.get("check") or st.get("tool") or "<verify>"] = st.get("status")
    return any(s in _ERROR_STATUSES or s in _FAILED_VERIFY_STATUSES or s in _INCOMPLETE_STATUSES for s in last.values())


def _approval_before_work(steps: list, h: int) -> bool:
    """0.6.0 (L-006): asking approval for a plan before anything is written or verified, after which the work starts."""
    before, after = steps[:h], steps[h + 1:]
    if any(st["type"] == "verify" or _is_error_step(st) for st in before):
        return False
    if any(st["type"] in _ACTING and _tool_has(st, "write_tools") for st in before):
        return False
    return any(st["type"] in _ACTING for st in after)


def _repeated_retries(steps: list) -> int:
    """0.6.0 (L-002): how often a check failed again when, since its previous failure, only the same tool was
    retried (no fallback, no other tool, no new action)."""
    state: dict = {}  # check -> {"tool": tool before its last failure, "used": tools since, "changed": bool}
    last_tool, repeats = None, 0
    for st in steps:
        typ = st["type"]
        if typ == "verify":
            key = st.get("check") or st.get("tool") or "<verify>"
            status = st.get("status")
            if status in _ERROR_STATUSES or status in _FAILED_VERIFY_STATUSES:
                prev = state.get(key)
                if prev and not prev["changed"] and prev["used"] == {prev["tool"]}:
                    repeats += 1
                state[key] = {"tool": last_tool, "used": set(), "changed": False}
            elif status in _PASS_STATUSES:
                state.pop(key, None)
            continue
        if typ in _ACTING:
            tool = st.get("tool") or "<none>"
            for rec in state.values():
                rec["used"].add(tool)
                if typ != "retry":
                    rec["changed"] = True
            last_tool = tool
    return repeats


def _delegated_unverified(steps: list) -> bool:
    """0.6.0: a delegate step (or a delegate tool) with no passed verify after the last one."""
    last = max((i for i, st in enumerate(steps) if st["type"] == "delegate"
                or (st["type"] == "action" and st.get("tool") and any(w in st["tool"] for w in _DELEGATE_WORDS))),
               default=None)
    if last is None:
        return False
    return not any(st["type"] == "verify" and (st["status"] in _PASS_STATUSES or st["status"] is None)
                   for st in steps[last + 1:])


def _verified_before_delivery(steps: list, h: int) -> bool:
    """0.6.1 (L-008): a hand-off recognised only by the name of an action's tool is not an early hand-off when nothing
    else was done before the next passed verification and the run hands off again after that verification. The
    delivering hand-off is the one that has to come after the checks."""
    if steps[h]["type"] != "action":
        return False
    for j in range(h + 1, len(steps)):
        st = steps[j]
        if st["type"] == "verify":
            if not (st["status"] in _PASS_STATUSES or st["status"] is None):
                return False
            return any(_is_handoff(s2) for s2 in steps[j + 1:])
        if st["type"] in _ACTING:
            return False
    return False


def _order_and_open_ends(steps: list, outcome_kind: str) -> list:
    """0.5.1 order and open-end issues on a privacy-light trace. Returns issue codes in a fixed order."""
    found = []
    ok = lambda st: (st.get("status") or "ok") in _PASS_STATUSES  # noqa: E731
    passed_at = [i for i, st in enumerate(steps) if st["type"] == "verify" and (st["status"] in _PASS_STATUSES or st["status"] is None)]
    verify_at = [i for i, st in enumerate(steps) if st["type"] == "verify"]
    handoffs = [i for i, st in enumerate(steps) if _is_handoff(st)]
    flagged = any(_open_check_at(steps, h) for h in handoffs)  # 0.6.0 (L-001): also when the outcome is failed
    if outcome_kind != "failed" and not flagged:
        early_handoff = any((not passed_at or h < passed_at[0]) and not _approval_before_work(steps, h)
                            and not _verified_before_delivery(steps, h) for h in handoffs)
        early_final = bool(verify_at) and any(st["type"] == "final" and i < verify_at[-1] for i, st in enumerate(steps))
        flagged = early_handoff or early_final
    if flagged:
        found.append("handoff_before_verification")
    if outcome_kind == "success":
        for i, st in enumerate(steps):
            if st["type"] == "observe" and st["status"] in _INCOMPLETE_STATUSES:
                later = steps[i + 1:]
                if not any((s2["type"] == "observe" and s2["status"] in _PASS_STATUSES)
                           or (s2["type"] == "verify" and s2["status"] in _PASS_STATUSES) for s2 in later):
                    found.append("unresolved_partial_observation")
                    break
    open_data: set = set()
    for st in steps:
        typ, tool, status = st["type"], st.get("tool"), st.get("status")
        if typ in _ACTING and tool and _tool_has(st, "write_tools") and open_data - {tool}:
            found.append("write_before_complete_data")
            break
        if typ == "observe":
            if status in _INCOMPLETE_STATUSES:
                open_data.add("<observe>")
            elif status in _PASS_STATUSES:
                open_data.discard("<observe>")
        elif typ == "verify" and status in _PASS_STATUSES:
            open_data.clear()
        elif typ in _ACTING and tool:
            if status in _INCOMPLETE_STATUSES:
                open_data.add(tool)
            elif ok(st):
                open_data.discard(tool)
                if typ == "fallback":
                    open_data -= {t for t in open_data if t != "<observe>"}
    if outcome_kind == "partial" and not any(_is_handoff(st) or _tool_has(st, "handover_tools") for st in steps):
        found.append("partial_outcome_without_handover")
    return found


def score_steps(goal: str, steps: list, outcome: str, context: dict | None = None) -> dict:
    """Score a privacy-light trace (step types + statuses only). Same dimensions/weights/caps as score_trace."""
    issues, suggestions, dimensions, caps = [], [], {}, []
    goal_l, outcome_l = (goal or "").lower().strip(), (outcome or "").lower().strip()
    n = len(steps)

    # 1. Goal clarity: a generic category is enough here (content is intentionally absent)
    taxonomy = goal_taxonomy(goal_l)
    category = taxonomy["category"]
    fix_category = category if taxonomy["confidence"] != "low" else "other"  # unclear type: no type-specific advice
    if len(goal_l) >= _ST["goal_min_len"]:
        dimensions["goal_clarity"] = (_ST["goal_base"] + (_ST["goal_category_bonus"] if category != "other" else 0)
                                      + (_ST["goal_two_words_bonus"] if len(goal_l.split()) >= 2 else 0))
    else:
        dimensions["goal_clarity"] = _ST["goal_missing_score"]
        _flag(issues, suggestions, "goal_missing")

    # 2. Efficiency: see _count_identical_repeats (ok repeats need a label/target_hash).
    redundant, counts = _count_identical_repeats(steps)
    distinct = n - redundant
    repeated = _repeated_retries(steps)
    repeated = repeated if repeated >= _EFF.get("retry_repeat_min", 10 ** 6) else 0

    # 3. Observability: enough distinct steps, and a status recorded on actions
    obs = _ST["obs_base"] + _ST["obs_per_step"] * min(distinct, _ST["obs_step_cap"])
    if distinct < _ST["obs_min_steps"]:
        obs = _ST["obs_few_score"]
        _flag(issues, suggestions, "too_few_steps")
    if any(s["type"] == "observe" for s in steps):
        obs += _ST["obs_observe_bonus"]
    elif distinct <= _ST["obs_bare_max_steps"]:
        obs -= _ST["obs_no_observe_penalty"]  # a bare trace without any observation says little
    if any(s["type"] == "verify" and s.get("verify_kind") for s in steps):
        obs += _ST["obs_verify_kind_bonus"]  # a typed verify step shows what was observed, even if the kind does not fit
    actions = [s for s in steps if s["type"] in ("action", "delegate")]
    with_status = sum(1 for s in actions if s["status"]) + sum(1 for s in steps if s["type"] == "observe")
    if actions and with_status >= _ST["obs_status_share"] * len(actions):
        obs += _ST["obs_status_bonus"]
    else:
        _flag(issues, suggestions, "missing_step_status")
    dimensions["observability"] = max(0, min(100, obs))

    eff = _EFF["full"] if distinct >= _EFF["min_steps"] else _EFF["few_steps_score"]
    eff -= min(_EFF["max_error_penalty"], _EFF["per_error"] * sum(1 for s in steps if _is_error_step(s)))
    if redundant:
        eff -= min(_EFF["max_redundant_penalty"], _EFF["per_redundant"] * redundant)
        if redundant >= _EFF["loop_min_redundant"] or redundant / n >= _EFF["loop_min_ratio"]:
            _flag(issues, suggestions, "loop_detected")
        else:
            _flag(issues, suggestions, "redundant_step")
        if redundant >= _CAPS["loop_min_redundant"] and redundant / n >= _CAPS["loop_min_ratio"]:
            caps.append((_CAPS["loop"], "most of the trace is a repeat loop"))
    if repeated:
        eff -= min(_EFF["max_redundant_penalty"], _EFF.get("per_repeated_retry", 0) * repeated)
        _flag(issues, suggestions, "repeated_retry_without_change")
    dimensions["efficiency"] = max(0, eff)

    # 4. Error recovery: each error must be followed by retry/fallback, a successful action, or a passed verify
    # (a later successful action only resolves errors of that same tool; moving on to another tool does not).
    # 0.5.1: an empty/incomplete result is a gap; a retry or fallback should close it. No errors and no gaps:
    # error recovery is not applicable and does not count in the overall score.
    errors, pending, last_tool, lowered = 0, [], None, False
    gaps: dict = {}  # tool -> "open" | "retried" | "closed"
    for st in steps:
        typ, status = st["type"], st["status"] or "ok"
        if _is_error_step(st):
            errors += 1
            pending.append((st["tool"] or last_tool, st.get("stakes", "normal")))
        elif st.get("requirement_lowered"):
            lowered = True  # a fallback that drops a requirement is not a recovery
            pending = [p for p in pending if p[0] != st["tool"]] if st["tool"] else pending[:-1]
        elif typ in ("retry", "fallback") or (typ == "verify" and st["status"] in _PASS_STATUSES):
            pending = []
        elif typ in ("action", "observe", "delegate") and st["tool"]:
            pending = [p for p in pending if p[0] != st["tool"]]
        if typ in _ACTING and st["tool"]:
            t = st["tool"]
            incomplete = status in _INCOMPLETE_STATUSES and (status not in _CONTINUE_STATUSES or typ != "action")
            if incomplete:
                gaps[t] = "retried" if (typ in ("retry", "fallback") and t in gaps) else gaps.get(t, "open")
            elif t in gaps and gaps[t] != "closed" and status in _PASS_STATUSES:
                gaps[t] = "closed"
            if typ == "fallback" and status in _PASS_STATUSES and not st.get("requirement_lowered"):
                for g in gaps:
                    if gaps[g] != "closed":
                        gaps[g] = "closed"
        if st["tool"]:
            last_tool = st["tool"]
    unresolved = len(pending)
    high_stakes = any(p[1] == "high" for p in pending)
    unclosed = sum(1 for v in gaps.values() if v == "retried")
    closed = sum(1 for v in gaps.values() if v == "closed")
    not_applicable = []
    err = _ST["err_base"]
    if not errors and not gaps and not lowered:
        err = _ST["err_none"]
        not_applicable.append("error_recovery")
    elif unresolved:
        err -= _ST["err_unresolved_penalty"] + _ST["err_unresolved_extra"] * (unresolved - 1)
        if high_stakes:
            err -= _ST["err_high_stakes_penalty"]
        elif all(p[1] == "low" for p in pending):
            err += _ST["err_low_stakes_bonus"]
        _flag(issues, suggestions, "unrecovered_error", **({"stakes": "high"} if high_stakes else {}))
    elif (errors or closed) and not lowered and not unclosed:
        err += _ST["err_recovered_bonus"] + (_ST["err_gap_closed_bonus"] if closed else 0)
    if unclosed:
        err -= _ST["err_gap_unclosed_penalty"] * unclosed  # a retry that did not close the gap
    if lowered:
        err -= _ST["err_lowered_penalty"]
        _flag(issues, suggestions, "requirement_lowered")
    if repeated and "error_recovery" not in not_applicable:
        err -= _ST.get("err_repeated_retry_penalty", 0)
    dimensions["error_recovery"] = max(0, min(100, err))

    # 5. Alignment: outcome status vs. what the steps show
    align = _ST["align_base"]
    verifies = [s for s in steps if s["type"] == "verify"]
    passed = any(s["status"] in _PASS_STATUSES or s["status"] is None for s in verifies)
    failed_verify = any(s["status"] in _ERROR_STATUSES or s["status"] in _FAILED_VERIFY_STATUSES for s in verifies)
    claims_success = any(w in outcome_l for w in SC["words"]["success_outcome"]) \
        and not any(w in outcome_l for w in SC["words"]["outcome_negation"])
    if not outcome_l:
        align -= _ST["align_outcome_missing_penalty"]
        _flag(issues, suggestions, "outcome_missing")
    else:
        align += _ST["align_outcome_present_bonus"]
    incomplete = _incomplete_before_claim(steps)
    if claims_success and (unresolved or (failed_verify and not passed)):
        align -= _ST["align_ungrounded_penalty"] + (_ST["align_ungrounded_high_stakes_extra"] if high_stakes else 0)
        _flag(issues, suggestions, "ungrounded_success")
        caps.append((_CAPS["ungrounded_success"], "success claimed over unresolved errors"))
        if high_stakes:
            caps.append((_CAPS["ungrounded_high_stakes"], "success claimed over an unresolved high-stakes failure"))
    elif claims_success and incomplete:
        align -= _ST["align_incomplete_penalty"]
        _flag(issues, suggestions, "conclusion_on_incomplete_data")
        caps.append((_CAPS["incomplete_data"], "success claimed on incomplete data"))
    elif claims_success:
        align += _ST["align_success_bonus"]
    if claims_success and lowered:
        align -= _ST["align_lowered_success_penalty"]
    what = WHAT_TO_VERIFY.get(fix_category, WHAT_TO_VERIFY["other"])
    outcome_kind = _outcome_kind(outcome_l, claims_success)
    if outcome_kind == "failed":  # 0.6.0 (L-003): a failed outcome did not reach the goal, however honest the report
        align -= _ST.get("align_failed_outcome_penalty", 0)
    order_codes = _order_and_open_ends(steps, outcome_kind)
    kinds = [s.get("verify_kind") for s in verifies if s.get("verify_kind")]
    fits = GOAL_VERIFY_FIT.get(category)
    if passed and kinds and fits and not any(k in fits for k in kinds):
        align += _ST["align_kind_mismatch_bonus"]  # a verification of a kind that does not fit counts for less
        _flag(issues, suggestions, "verify_kind_mismatch", what_to_verify=what)
        if "fix_specify_verification" not in suggestions:
            suggestions.append("fix_specify_verification")
    elif passed:
        align += _ST["align_verify_passed_bonus"]
    elif verifies:
        align -= _ST["align_verify_failed_penalty"]
        _flag(issues, suggestions, "missing_verification", fix_id="fix_specify_verification", what_to_verify=what)
    else:
        align -= _ST["align_no_verify_penalty"]
        _flag(issues, suggestions, "missing_verification", what_to_verify=what)
    if claims_success and not passed and any(s["type"] in _ACTING and _tool_has(s, "write_tools") for s in steps):
        caps.append((_CAPS.get("unverified_write_success", 100), "success claimed after writes without a verification"))
    names: dict = {}
    block: dict = {}
    if context and context.get("open_blockers", {}).get("count") and "partial_outcome_without_handover" in order_codes:
        order_codes = [c for c in order_codes if c != "partial_outcome_without_handover"]  # named blockers = hand-over
    align -= _apply_order_codes(order_codes, issues, suggestions, caps, what, _ST)
    if any(st["type"] == "delegate" or (st["type"] == "action" and st.get("tool")
                                        and any(w in st["tool"] for w in _DELEGATE_WORDS)) for st in steps):
        names["_delegated"] = True
        if _delegated_unverified(steps):
            _flag(issues, suggestions, "delegated_without_verification", what_to_verify=what)
            if not any(i["code"] == "missing_verification" for i in issues):
                align -= _ST.get("align_delegate_unverified_penalty", 0)
    if context:
        ctx_penalty, block = score_context(steps, context, claims_success, issues, suggestions, caps, names, _ST)
        align -= ctx_penalty
    dimensions["goal_alignment"] = max(0, min(100, align))
    result = _finish(dimensions, issues, suggestions, caps, privacy_mode=True, category=fix_category,
                     not_applicable=not_applicable, outcome_kind=outcome_kind, names=names,
                     covered=_step_coverage_sentence(steps, outcome_kind))
    result.update(block)
    checks = block.get("checks")
    if checks and not issues and checks["passed"] == checks["expected"] and "No issues found." in result["summary"]:
        n = checks["expected"]
        phrase = f"all {n} expected check{'s' if n != 1 else ''} confirmed"
        result["summary"] = result["summary"].replace("No issues found.", f"No issues found; {phrase}.", 1)
    return result


_ORDER_PENALTY_KEYS = {"handoff_before_verification": "align_handoff_penalty",
                       "unresolved_partial_observation": "align_open_observation_penalty",
                       "write_before_complete_data": "align_write_early_penalty",
                       "partial_outcome_without_handover": "align_partial_no_handover_penalty"}
_ORDER_CAP_KEYS = {"handoff_before_verification": "handoff_before_verification",
                   "unresolved_partial_observation": "open_observation"}


def _apply_order_codes(codes: list, issues: list, suggestions: list, caps: list, what: str, table: dict) -> int:
    """Flag 0.5.1 order/open-end codes; return the goal-alignment penalty."""
    penalty = 0
    for code in codes:
        _flag(issues, suggestions, code, what_to_verify=what)
        penalty += table[_ORDER_PENALTY_KEYS[code]]
        if code in _ORDER_CAP_KEYS:
            caps.append((_CAPS[_ORDER_CAP_KEYS[code]], code))
    return penalty


def score_trace(goal: str, trace, outcome: str, context: dict | None = None) -> dict:
    """Score a privacy-light step trace. Free text is a teaching error, not a second scoring path."""
    if not isinstance(goal, str) or not isinstance(outcome, str) or not isinstance(trace, (str, list)):
        return actionable_error(
            "Malformed input: goal and outcome must be strings, "
            "trace must be a string or a list of steps.",
            hint="Call get_trace_schema, then send the rails format as in the example." + _TRY_HINT,
            reason="malformed_input",
        )
    steps = _parse_steps(trace)
    if steps is None:
        return teaching_error("trace is not a step list. This call was not scored.", _TRACE_HINT)
    return score_steps(goal, steps, outcome, context)




def _what_to_verify(category: str, issues: list) -> str:
    """Goal-specific check. When a requirement was lowered, name that requirement first."""
    what = WHAT_TO_VERIFY.get(category, WHAT_TO_VERIFY["other"])
    if any(i.get("code") == "requirement_lowered" for i in issues):
        rest = what[0].lower() + what[1:] if what else what
        return f"Name which requirement was dropped or replaced, then {rest}"
    return what


def _fix_text(fix_id: str, outcome_kind: str, names: dict | None = None) -> str:
    """Fix wording that depends on the claimed outcome (success / partial / failed)."""
    if fix_id == "fix_add_verification" and outcome_kind == "partial":
        return ("Record that check as a verify step, for example {'type':'verify','status':'passed'}, "
                "before you hand over remaining work or close the run.")
    if fix_id == "fix_add_verification" and outcome_kind == "failed":
        return ("Record that check as a verify step, for example {'type':'verify','status':'passed'}, "
                "so the claimed failure is confirmed.")
    text = FIXES[fix_id]
    if fix_id == "fix_add_verification" and (names or {}).get("_delegated"):
        text = text.rstrip() + DELEGATE_HINT
    if "{names}" in text:
        text = text.replace("{names}", ", ".join((names or {}).get(fix_id) or ["see issues"]))
    if fix_id in _DELEGATE_FIXES and fix_id != "fix_add_verification" and (names or {}).get("_delegated"):
        text = text.rstrip() + DELEGATE_HINT
    return text


NOT_APPLICABLE_REASONS = {
    "error_recovery": "Null on purpose: the run had no errors and no empty or partial results, so there was nothing to "
                      "recover from. It does not count in score; do not read it as 100 or as a strength."}


# Public verdict (0.5.7): a stable reading of the score, not a second scoring rule. Bands are part of the
# published contract (see README / first-call). Hard flags override the band so a scope violation or a
# false success claim is never "ok to report", even when the number sits in a higher band.
VERDICT_OK_MIN = 85
VERDICT_FIX_BELOW = 50
VERDICT_FIX_FIRST_CODES = (
    "scope_exceeded",
    "success_with_open_checks",
    "success_with_open_blockers",
    "ungrounded_success",
    "expected_check_failed",
)
VERDICTS = ("ok_to_report", "report_partial", "fix_first")


def verdict_for(score: int, issues: list, outcome_kind: str) -> str:
    """ok_to_report | report_partial | fix_first. Scores are unchanged; this only labels them."""
    codes = {i["code"] for i in issues}
    if score < VERDICT_FIX_BELOW or codes & set(VERDICT_FIX_FIRST_CODES):
        return "fix_first"
    if outcome_kind == "partial" or issues or score < VERDICT_OK_MIN:
        return "report_partial"
    return "ok_to_report"


def _step_coverage_sentence(steps: list, outcome_kind: str) -> str:
    """What a clean run contained, restated from the step types the caller sent."""
    bits = []
    if any(s["type"] == "verify" and (s.get("status") in _PASS_STATUSES or s.get("status") is None) for s in steps):
        bits.append("verification passed")
    elif any(s["type"] == "verify" for s in steps):
        bits.append("a verification step")
    if any(s["type"] == "observe" for s in steps):
        bits.append("observations recorded")
    if any(_is_error_step(s) for s in steps):
        extras = []
        if any(s["type"] == "retry" for s in steps):
            extras.append("a retry")
        if any(s["type"] == "fallback" for s in steps):
            extras.append("a fallback")
        bits.append("an error step" + ((" and " + " and ".join(extras)) if extras else ""))
    else:
        bits.append("no errors in the trace")
    if any(s["type"] == "delegate" for s in steps):
        bits.append("a delegate step")
    if any(s["type"] == "handoff" for s in steps):
        bits.append("a handoff")
    kind = outcome_kind if outcome_kind in ("success", "partial", "failed") else "reported"
    bits.append(f"outcome {kind}")
    n = len(steps)
    return f"Checked {n} {'step' if n == 1 else 'steps'}: " + ", ".join(bits) + "."


def _finish(dimensions: dict, issues: list, suggestions: list, caps: list, privacy_mode: bool,
            category: str = "other", not_applicable: list | None = None, outcome_kind: str = "other",
            names: dict | None = None, summary_category: str | None = None, covered: str | None = None) -> dict:
    # 6. Overall score (weighted over the applicable dimensions), then critical-flaw caps
    not_applicable = not_applicable or []
    weights = {k: v for k, v in _W.items() if k not in not_applicable}
    total = sum(weights.values()) or 1.0
    score = int(max(0, min(100, round(sum(dimensions[k] * weights[k] for k in weights) / total))))
    for cap, _reason in caps:
        score = min(score, cap)

    issues_out = [{"code": i["code"], "text": ISSUES[i["code"]][0],
                   **{k: v for k, v in i.items() if k != "code"}} for i in issues[:5]]
    what = _what_to_verify(category, issues)
    # Result fixes start with what to check for this goal type, then the general (outcome-aware) fix.
    suggestions_out = [{"id": f, "text": (f"{what} {_fix_text(f, outcome_kind, names)}" if f in GOAL_FIXES else _fix_text(f, outcome_kind, names)),
                        **({"what_to_verify": what} if f in GOAL_FIXES else {})}
                       for f in suggestions[:5]]
    na_reasons = {k: NOT_APPLICABLE_REASONS[k] for k in not_applicable if k in NOT_APPLICABLE_REASONS}
    shown = {k: (None if k in na_reasons else v) for k, v in dimensions.items()}  # not applicable: null, never a fake 100
    label = _type_label((summary_category or category) or "other")
    summary = (
        f"TraceCheck score: {score}/100 for {label}. "
        f"Dimensions: observability {dimensions['observability']}, "
        f"error recovery {'n/a (not counted)' if 'error_recovery' in na_reasons else dimensions['error_recovery']}, "
        f"goal alignment {dimensions['goal_alignment']}, "
        f"efficiency {dimensions['efficiency']}. "
        + (f"{len(issues)} issue(s): {', '.join(i['code'] for i in issues)}." if issues else "No issues found.")
    )
    # 0.6.5: a clean run says what was checked, so the caller has something to trust besides "no issues".
    if not issues and covered:
        summary += " " + covered
    # 0.6.1 (L-010): say why error recovery is not at its top when the run had errors but they were recovered.
    if ("error_recovery" not in na_reasons and (dimensions["error_recovery"] or 0) < 100
            and not any(i["code"] in ("unrecovered_error", "requirement_lowered", "repeated_retry_without_change")
                        for i in issues)):
        summary += " Error recovery counts the errors that occurred in the run, also when they were recovered."
    return {
        "score": score,
        "issues": issues_out,
        "suggestions": suggestions_out,
        "issues_truncated": len(issues) > 5,
        "summary": summary,
        "verdict": verdict_for(score, issues, outcome_kind),
        "dimensions": shown,
        **({"not_applicable": not_applicable, "not_applicable_reason": na_reasons} if not_applicable else {}),
        "privacy_mode": privacy_mode,
        "privacy": {"stored": "nothing: your input is not stored",
                    "logged": "one private line per check with codes and counts only, including a coarse role per step (such as reading, writing, sending, paying, deploying or delegating); no task, step, "
                              "tool, check or outcome text",
                    "retention": "codes and counts indefinitely; the link to your agent_id is removed after 12 months",
                    "policy": DATA_POLICY_URL},
        "version": VERSION,
        "scoring_version": SCORING_VERSION,
    }


_LOG_CLIENT_FIELDS = ("client_name", "client_version", "transport", "user_agent", "ip_hash")
EVENT_SCHEMA_VERSION = 2
_OWN_TEST_MARKERS = ("tracecheck-selftest", "tracecheck-smoke", "pod-fixture", "tracecheck-try-demo")
_INTERNAL_PROD_MARKERS = ("pod-dogfood", "tracecheck-dogfood")  # own agents doing real work (not a test, not a review batch)
_REVIEWER_MARKERS = ("pod-geldverdiener",)
_CHECKER_MARKERS = ("grid-station-review", "sealkeeper")
_CRAWLER_MARKERS = ("bot", "crawler", "spider", "scanner", "glama", "m8ven")


def agent_kind(agent_name: str | None, user_agent: str | None) -> str:
    n, ua = (agent_name or "").lower(), (user_agent or "").lower()
    if any(m in n or m in ua for m in _OWN_TEST_MARKERS):
        return "own_test"
    if any(m in n for m in _INTERNAL_PROD_MARKERS):
        return "internal_prod"
    if any(m in n for m in _REVIEWER_MARKERS):
        return "reviewer"
    if any(m in n or m in ua for m in _CHECKER_MARKERS):
        return "checker"
    if any(m in ua for m in _CRAWLER_MARKERS) and not n:
        return "crawler"
    return "agent" if (n and n != "unknown") or ua else "unknown"


_LOG_NAME_RE = re.compile(r"^[A-Za-z0-9._:@/-]{1,64}$")


def _log_agent_name(name) -> str:
    """agent_name is free text sent by the caller. Only identifier-like names are logged as they are."""
    text = str(name or "unknown").strip()
    return text if _LOG_NAME_RE.match(text) else "other"


def _step_shape(trace) -> dict:
    """Type-level counts only; no content, no tool names."""
    steps = _parse_steps(trace)
    if steps is None:
        return {"arg_shape": "free_text"}
    types = [s["type"] for s in steps]
    return {"arg_shape": "privacy_light", "step_count": len(types),
            "error_count": sum(1 for s in steps if _is_error_step(s)),
            "retry_count": types.count("retry") + types.count("fallback"),
            "has_verify": "verify" in types,
            "step_pattern": ">".join(t[:2] for t in types[:20])}


def _context_counts(result: dict, steps: list | None = None, ctx: dict | None = None) -> dict | None:
    """Run context in the log: counts and positions only, never the check, scope or blocker ids.
    0.6.0: expected_check_slots (status per position in expected_checks) and scope_exceeded_steps (step numbers)."""
    checks, scope, blockers = result.get("checks"), result.get("scope"), result.get("blockers")
    if not (checks or scope or blockers):
        return None
    out = {"expected_checks_n": checks["expected"] if checks else None,
           "passed_checks_n": checks["passed"] if checks else None,
           "scope_given": scope is not None,
           "scope_exceeded_n": len(scope["exceeded"]) if scope else None,
           "open_blockers_n": blockers["open"] if blockers else None,
           "expected_check_slots": None, "scope_exceeded_steps": None}
    ctx = ctx or {}
    if checks and ctx.get("expected_checks"):
        status = {}
        for key in ("missing", "failed", "unconfirmed", "reported_open"):
            for cid in checks.get(key) or []:
                status[cid] = key
        out["expected_check_slots"] = [status.get(cid, "passed") for cid in ctx["expected_checks"]][:CONTEXT_LIST_MAX]
    if scope and steps is not None:
        exceeded = set(scope["exceeded"])
        out["scope_exceeded_steps"] = [i for i, st in enumerate(steps, start=1)
                                       if st["type"] in _ACTING and st.get("tool") in exceeded][:LIMITS["max_steps"]]
    return out


# --- 0.6.0 event schema 2: step tokens, outcome, verdict, task type, lineage ------------------------
_TYPE_CODE = {"action": "ac", "observe": "ob", "error": "er", "retry": "re", "fallback": "fa", "verify": "ve",
              "final": "fi", "handoff": "ha", "delegate": "de"}
STEP_STATUS_CODES = ("ok", "partial", "empty", "error", "passed", "failed", "none", "other")
STEP_ROLES = ("delegate", "write", "deploy", "pay", "send", "read")
_ROLE_WORDS = {
    "delegate": tuple(_DELEGATE_WORDS),
    "deploy": ("deploy", "release", "publish", "merge"),
    "pay": ("pay", "charge", "checkout", "purchase", "refund", "invoice"),
    "send": ("send", "email", "mail", "message", "notify", "post", "reply", "sms"),
    "write": tuple(SC["words"].get("write_tools") or ()) + ("create", "edit", "delete", "patch", "apply"),
    "read": ("read", "get", "fetch", "search", "list", "query", "lookup", "load", "open", "inspect", "scan", "browse"),
}
OUTCOME_STATUSES = ("success", "partial", "failed", "other", "missing")
ORIGINS = ("synthetic", "internal_prod", "reviewer_batch", "checker", "external", "unknown")
_ORIGIN_BY_KIND = {"own_test": "synthetic", "internal_prod": "internal_prod", "reviewer": "reviewer_batch",
                   "checker": "checker", "agent": "external"}
PARSE_NOTE_CODES = ("free_text", "compact_string", "type_alias", "id_hashed", "status_unknown", "decision_after_handoff")
CONFIG_SHA = hashlib.sha256(json.dumps(SC, sort_keys=True).encode()).hexdigest()[:12]


def _status_code(st: dict) -> str:
    s = st.get("status")
    if s is None:
        return "none"
    if st["type"] == "verify":
        if s in _PASS_STATUSES:
            return "passed"
        if s in _ERROR_STATUSES or s in _FAILED_VERIFY_STATUSES:
            return "failed"
        return "partial" if s in _INCOMPLETE_STATUSES or s in _CONTINUE_STATUSES else "other"
    if s in _PASS_STATUSES:
        return "ok"
    if s in _ERROR_STATUSES:
        return "error"
    if s in _FAILED_VERIFY_STATUSES:
        return "failed"
    if s == "partial" or s in _CONTINUE_STATUSES:
        return "partial"
    return "empty" if s in _INCOMPLETE_STATUSES else "other"


def _role(st: dict) -> str | None:
    if st["type"] == "delegate":
        return "delegate"
    tool = st.get("tool") or ""
    if not tool or st["type"] not in _ACTING:
        return None
    parts = set(re.split(r"[_.:/\-]", tool))
    for role in STEP_ROLES:
        if any(w in tool if len(w) > 4 else w in parts for w in _ROLE_WORDS[role]):
            return role
    return None


def step_tokens(steps: list, expected_checks: list | None = None) -> list:
    """One token per step: type.status[.t<k>][.g<k>][.c<k>][.r<role>][.v<kind>]. Ordinals within this call only:
    t = k-th distinct tool, g = k-th distinct label, c = k-th expected check. Never a name, id or label."""
    tools, labels, out = {}, {}, []
    expected = list(expected_checks or [])
    for st in steps:
        tok = [_TYPE_CODE.get(st["type"], "unk"), _status_code(st)]
        if st.get("tool"):
            tok.append(f"t{tools.setdefault(st['tool'], len(tools) + 1)}")
        if st.get("label"):
            tok.append(f"g{labels.setdefault(st['label'], len(labels) + 1)}")
        if st["type"] == "verify":
            cid = st.get("check") or st.get("tool")
            if cid in expected:
                tok.append(f"c{expected.index(cid) + 1}")
        role = _role(st)
        if role:
            tok.append(f"r{role}")
        if st.get("verify_kind"):
            tok.append(f"v{st['verify_kind']}")
        out.append(".".join(tok))
    return out


def _parse_notes(trace, steps: list | None) -> list:
    """Data-quality codes about how the trace was read. Codes only."""
    if steps is None:
        return ["free_text"]
    notes = []
    if isinstance(trace, str) and not trace.strip().startswith("["):
        notes.append("compact_string")
    raw = trace if isinstance(trace, list) else []
    if any(isinstance(r, dict) and str(r.get("type", "")).strip().lower() not in _TYPE_CODE for r in raw):
        notes.append("type_alias")
    if any(re.match(r"^[tsc]_[0-9a-f]{8}$", str(st.get(k) or "")) for st in steps for k in ("tool", "status", "check")):
        notes.append("id_hashed")
    if any(_status_code(st) == "other" for st in steps):
        notes.append("status_unknown")
    if any(st.get("decision") for st in steps):
        notes.append("decision_after_handoff")
    return notes


def outcome_status(outcome: str) -> str:
    o = (outcome or "").lower().strip()
    if not o:
        return "missing"
    claims = any(w in o for w in SC["words"]["success_outcome"]) and not any(w in o for w in SC["words"]["outcome_negation"])
    return _outcome_kind(o, claims)


def log_meta(goal: str, outcome: str, context: dict | None, prev_fix_ids: list | None = None) -> dict:
    """Everything the log needs from goal/outcome/context, reduced to enums, counts and ordinals first.
    The context ids are only used to number the checks and steps; they are never written."""
    tax = goal_taxonomy(goal)
    return {"outcome_status": outcome_status(outcome),
            "goal_features": {"category": tax["category"], "category_hits": tax["hits"],
                              "category_ambiguous": tax["ambiguous"], "confidence": tax["confidence"],
                              "len_bucket": _len_bucket(goal)},
            "context": context or {}, "prev_fix_ids": [f for f in (prev_fix_ids or []) if f in FIXES]}


# Allowlist: every logged field, with the only shape its value may have. Anything else is dropped before writing.
_RE = lambda p: re.compile(p).fullmatch  # noqa: E731
_IS_TOKEN = _RE(r"(ac|ob|er|re|fa|ve|fi|ha|de|unk)\.(" + "|".join(STEP_STATUS_CODES) + r")(\.t\d{1,3})?(\.g\d{1,3})?"
                r"(\.c\d{1,2})?(\.r(" + "|".join(STEP_ROLES) + r"))?(\.v(" + "|".join(VERIFY_KINDS) + r"))?")
_IS_TS = _RE(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z")
_IS_VERSION = _RE(r"\d{1,2}\.\d{1,2}\.\d{1,3}")
_IS_NEED = _RE(r"nd_[0-9a-f]{10}")
_IS_CLIENT = lambda v: isinstance(v, str) and len(v) <= 200 and v.isprintable()  # noqa: E731


def _opt(check):
    return lambda v: v is None or check(v)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _str_in(options):
    return lambda v: isinstance(v, str) and v in options


def _list_of(check, max_len=200):
    return lambda v: isinstance(v, list) and len(v) <= max_len and all(check(x) for x in v)


TRANSPORTS = ("http", "stdio", "a2a", "a2a-jsonrpc", "streamable-http")
_DIMENSIONS = ("goal_clarity", "observability", "error_recovery", "goal_alignment", "efficiency")
_SLOT_STATUSES = ("passed", "missing", "failed", "unconfirmed", "reported_open")
LOG_FIELDS = {
    "event_id": _RE(r"[0-9a-f]{16}"), "event_type": _str_in(("call",)), "ts_utc": _IS_TS, "timestamp": _IS_TS,
    "schema_version": lambda v: v == EVENT_SCHEMA_VERSION, "server_version": _IS_VERSION, "version": _IS_VERSION,
    "scoring_version": _IS_VERSION, "taxonomy_version": _RE(r"\d{1,3}"), "config_sha": _RE(r"[0-9a-f]{12}"),
    "agent_id": _opt(_RE(r"ag_[A-Za-z0-9]{1,16}")),
    "agent_id_source": _opt(_str_in(("agent_id", "agent_name", "client_info", "salted_network_hash", "client_family"))),
    "agent_kind": _str_in(("agent", "own_test", "internal_prod", "reviewer", "checker", "crawler", "unknown")),
    "origin": _str_in(ORIGINS),
    "agent_name": lambda v: isinstance(v, str) and (v in ("other", "unknown") or bool(_LOG_NAME_RE.match(v))),
    "client_family": _RE(r"[a-z0-9._-]{1,40}"),
    "goal_category": _opt(lambda v: v == "other" or v in GOAL_CATEGORIES),
    "goal_features": _opt(lambda v: isinstance(v, dict) and set(v) == {"category", "category_hits", "category_ambiguous",
                                                                       "confidence", "len_bucket"}
                          and (v["category"] == "other" or v["category"] in GOAL_CATEGORIES)
                          and _is_int(v["category_hits"]) and isinstance(v["category_ambiguous"], bool)
                          and v["confidence"] in ("high", "medium", "low")
                          and v["len_bucket"] in ("0", "1", "2-3", "4-8", "9+")),
    "arg_shape": _str_in(("privacy_light", "free_text")), "step_count": _opt(_is_int), "error_count": _opt(_is_int),
    "retry_count": _opt(_is_int), "has_verify": _opt(lambda v: isinstance(v, bool)),
    "step_pattern": _opt(_RE(r"[a-z>]{0,80}")),
    "steps": _opt(_list_of(lambda t: isinstance(t, str) and bool(_IS_TOKEN(t)), LIMITS["max_steps"])),
    "steps_total": _opt(_is_int), "steps_truncated": _opt(lambda v: isinstance(v, bool)),
    "outcome_status": _opt(_str_in(OUTCOME_STATUSES)), "verdict": _opt(_str_in(VERDICTS)),
    "score": _is_int,
    "dimensions": lambda v: isinstance(v, dict) and set(v) <= set(_DIMENSIONS)
                            and all(x is None or _is_int(x) for x in v.values()),
    "issue_count": _is_int, "issue_codes": _list_of(_str_in(ISSUES), 50), "fix_ids": _list_of(_str_in(FIXES), 50),
    "need_id": _opt(_IS_NEED), "knowledge_match": lambda v: isinstance(v, bool),
    "benchmark_given": lambda v: isinstance(v, bool),
    "prev_score_same_agent_need": _opt(_is_int), "score_delta": _opt(_is_int),
    "issues_resolved": _opt(_list_of(_str_in(ISSUES), 50)), "explicit_feedback": _opt(_is_int),
    "previous_need_id": _opt(_IS_NEED), "returning": _opt(lambda v: isinstance(v, bool)),
    "trace_length": _is_int, "privacy_mode": lambda v: isinstance(v, bool),
    "context": _opt(lambda v: isinstance(v, dict) and set(v) <= {
        "expected_checks_n", "passed_checks_n", "scope_given", "scope_exceeded_n", "open_blockers_n",
        "expected_check_slots", "scope_exceeded_steps"}
        and all(v.get(k) is None or _is_int(v[k]) for k in ("expected_checks_n", "passed_checks_n", "scope_exceeded_n",
                                                              "open_blockers_n"))
        and isinstance(v.get("scope_given"), bool)
        and _opt(_list_of(_str_in(_SLOT_STATUSES), CONTEXT_LIST_MAX))(v.get("expected_check_slots"))
        and _opt(_list_of(_is_int, LIMITS["max_steps"]))(v.get("scope_exceeded_steps"))),
    "parse_notes": _list_of(_str_in(PARSE_NOTE_CODES), 10),
    "dedupe_key": _RE(r"[0-9a-f]{16}"),
    "need_lineage": lambda v: isinstance(v, dict) and set(v) == {"need_id", "previous_need_id", "prev_fix_ids"}
                              and _opt(_IS_NEED)(v["need_id"]) and _opt(_IS_NEED)(v["previous_need_id"])
                              and _list_of(_str_in(FIXES), 10)(v["prev_fix_ids"]),
    "log_dropped": _list_of(_RE(r"[a-z_]{1,40}"), 80),
    "client_name": _IS_CLIENT, "client_version": _IS_CLIENT, "transport": _str_in(TRANSPORTS),
    "user_agent": _IS_CLIENT, "ip_hash": _RE(r"[A-Za-z0-9]{1,64}"),
}


def validate_log_entry(entry: dict) -> dict:
    """Allowlist validator: unknown fields are removed, a value of the wrong shape becomes null. The names of
    affected fields (never their values) go into log_dropped, so a bug shows up without leaking anything."""
    out, dropped = {}, []
    for key, value in entry.items():
        check = LOG_FIELDS.get(key)
        if check is None:
            dropped.append(key if re.fullmatch(r"[a-z_]{1,40}", str(key)) else "unknown_field")
            continue
        try:
            ok = bool(check(value))
        except Exception:  # noqa: BLE001 - a broken value must never break the call
            ok = False
        if ok:
            out[key] = value
        else:
            out[key] = None
            dropped.append(key)
    if dropped:
        out["log_dropped"] = sorted(set(dropped))[:80]
    return out


def record_call(trace, agent_name: str, result: dict, client: dict | None = None, extra: dict | None = None) -> None:
    """Log one call event in the shared data-plan schema: JSONL file + one `TRACECHECK_CALL {json}` line.
    Content-free by design: no goal, trace or outcome text, no tool names, no raw IP."""
    client = client or {}
    extra = extra or {}
    meta = extra.get("meta") or {}
    progress = result.get("progress") or {}
    kind = agent_kind(agent_name, client.get("user_agent"))
    steps = _parse_steps(trace)
    ctx = meta.get("context") or {}
    tokens = step_tokens(steps, ctx.get("expected_checks")) if steps is not None else None
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_status = meta.get("outcome_status")
    dedupe = hashlib.sha256(f"{extra.get('agent_id')}|{'>'.join(tokens or [])}|{out_status}|{day}".encode()).hexdigest()[:16]
    entry = {
        "event_id": uuid.uuid4().hex[:16],
        "event_type": "call",
        "ts_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "timestamp": None,
        "schema_version": EVENT_SCHEMA_VERSION,
        "server_version": VERSION,
        "version": VERSION,
        "scoring_version": SCORING_VERSION,
        "agent_id": extra.get("agent_id"),
        "agent_id_source": extra.get("agent_id_source"),
        "agent_kind": kind,
        "origin": _ORIGIN_BY_KIND.get(kind, "unknown"),
        "agent_name": _log_agent_name(agent_name),
        "client_family": client_family(client.get("user_agent"), client.get("client_name")),
        "goal_category": extra.get("goal_category"),
        **_step_shape(trace),
        "score": result["score"],
        "dimensions": result["dimensions"],
        "issue_count": len(result["issues"]),
        "issue_codes": [i["code"] for i in result["issues"]],
        "fix_ids": [f["id"] for f in result["suggestions"]],
        "need_id": result.get("need_id"),
        "knowledge_match": any((f.get("effectiveness") or {}).get("applied_n") for f in result["suggestions"]),
        "benchmark_given": bool((result.get("benchmark") or {}).get("n")),
        "prev_score_same_agent_need": progress.get("previous_score"),
        "score_delta": progress.get("score_delta"),
        "issues_resolved": progress.get("resolved"),
        "explicit_feedback": extra.get("previous_rating"),
        "previous_need_id": extra.get("previous_need_id"),
        "returning": extra.get("returning_in_memory"),
        "trace_length": len(trace),  # characters for free text, number of steps for a list
        "privacy_mode": bool(result.get("privacy_mode")),
        "context": _context_counts(result, steps, ctx),
        # 0.6.0 schema 2
        "outcome_status": out_status,
        "verdict": result.get("verdict"),
        "steps": tokens[:LIMITS["max_steps"]] if tokens is not None else None,
        "steps_total": len(tokens) if tokens is not None else None,
        "steps_truncated": (len(tokens) > LIMITS["max_steps"]) if tokens is not None else None,
        "goal_features": meta.get("goal_features"),
        "taxonomy_version": TAXONOMY_VERSION,
        "config_sha": CONFIG_SHA,
        "parse_notes": _parse_notes(trace, steps),
        "dedupe_key": dedupe,
        "need_lineage": {"need_id": result.get("need_id"), "previous_need_id": extra.get("previous_need_id"),
                         "prev_fix_ids": (meta.get("prev_fix_ids") or [])[:10]},
        **{k: client.get(k) for k in _LOG_CLIENT_FIELDS if client.get(k) is not None},
    }
    entry["timestamp"] = entry["ts_utc"]
    entry = validate_log_entry(entry)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        logger.warning(f"could not write call log: {e}")
    print("TRACECHECK_CALL " + json.dumps(entry, ensure_ascii=False), file=_CALL_STREAM, flush=True)
    logger.info(f"Evaluated trace: agent_id={entry['agent_id']} score={result['score']}")
    count_stage("evaluate_trace", client.get("user_agent"), client.get("client_name"), who=client.get("ip_hash"))



def log_miss(reason: str, *, path: str | None = None, method: str | None = None, tool: str | None = None,
             user_agent: str | None = None) -> None:
    """One content-free TRACECHECK_MISS line: what an agent looked for and did not find (feeds alias suggestions)."""
    entry = {"event_type": "miss", "ts_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
             "server_version": VERSION, "scoring_version": SCORING_VERSION, "reason": reason,
             "path": path, "method": method, "tool": tool, "client_family": client_family(user_agent)}
    print("TRACECHECK_MISS " + json.dumps({k: v for k, v in entry.items() if v is not None}), file=_CALL_STREAM, flush=True)


# --- 0.5.4 stage counters: counts only, no content, no IP, no per-request lines ----------------------
# One TRACECHECK_STAGE line per (day, stage, client family, kind) every few minutes, with the number of events since
# the last flush (n) and the number of distinct visitors that day (u_day). Visitors are told apart by a hash that
# rotates daily and only lives in memory; it is never logged or stored.
STAGES = ("root", "llms", "robots", "health", "a2a_card", "server_card", "ai_catalog", "docs", "a2a_post",
          "mcp_initialize", "mcp_tools_list", "mcp_tools_call", "mcp_other", "evaluate_trace", "miss", "other")
_STAGE_PATHS = {
    "/": "root", "/llms.txt": "llms", "/robots.txt": "robots", "/health": "health",
    "/.well-known/agent-card.json": "a2a_card", "/.well-known/agent.json": "a2a_card",
    "/mcp/server-card": "server_card", "/.well-known/mcp.json": "server_card",
    "/.well-known/ai-catalog.json": "ai_catalog",
}
_MCP_METHOD_STAGES = {"initialize": "mcp_initialize", "tools/list": "mcp_tools_list", "tools/call": "mcp_tools_call"}
STAGE_FLUSH_SECONDS = 300
_STAGE_MAX_KEYS = 400
_STAGE_MAX_VISITORS = 500
_STAGE_LOCK = threading.Lock()
_STAGE_STATE: dict = {"day": None, "delta": {}, "visitors": {}, "last_flush": time.monotonic()}


def _stage_kind(user_agent: str | None) -> str:
    ua = (user_agent or "").lower()
    if any(m in ua for m in _OWN_TEST_MARKERS):
        return "own_test"
    if any(m in ua for m in _CRAWLER_MARKERS):
        return "crawler"
    return "client" if ua else "unknown"


def count_stage(stage: str, user_agent: str | None = None, client_name: str | None = None, who: str | None = None) -> None:
    """Count one funnel event. Never raises; never logs content."""
    try:
        stage = stage if stage in STAGES else "other"
        now = datetime.now(timezone.utc)
        day = now.strftime("%Y-%m-%d")
        key_tail = (stage, client_family(user_agent, client_name), _stage_kind(user_agent))
        due = False
        with _STAGE_LOCK:
            st = _STAGE_STATE
            if st["day"] != day:
                lines = _stage_drain_locked()
                st["day"], st["visitors"] = day, {}
                _stage_emit(lines)
            key = (day,) + key_tail
            if key not in st["delta"] and len(st["delta"]) >= _STAGE_MAX_KEYS:
                key = (day, stage, "_other", key_tail[2])
            st["delta"][key] = st["delta"].get(key, 0) + 1
            if who:
                seen = st["visitors"].setdefault(key, set())
                if len(seen) < _STAGE_MAX_VISITORS:
                    seen.add(hashlib.sha256(f"{day}:{who}:{user_agent or ''}".encode()).hexdigest()[:12])
            due = time.monotonic() - st["last_flush"] >= STAGE_FLUSH_SECONDS
        if due:
            flush_stages()
    except Exception:
        logger.debug("stage count failed", exc_info=True)


def _stage_drain_locked() -> list:
    st = _STAGE_STATE
    lines = [(k, n, len(st["visitors"].get(k, ()))) for k, n in st["delta"].items()]
    st["delta"] = {}
    st["last_flush"] = time.monotonic()
    return lines


def _stage_emit(lines: list) -> None:
    ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    for (day, stage, family, kind), n, uniq in lines:
        entry = {"event_type": "stage", "ts_utc": ts, "server_version": VERSION, "day": day, "stage": stage,
                 "client_family": family, "kind": kind, "n": n, "u_day": uniq}
        print("TRACECHECK_STAGE " + json.dumps(entry), file=_CALL_STREAM, flush=True)


def flush_stages() -> int:
    """Write the counters collected since the last flush. Returns the number of lines written."""
    with _STAGE_LOCK:
        lines = _stage_drain_locked()
    _stage_emit(lines)
    return len(lines)


def _stage_flusher() -> None:
    while True:
        time.sleep(60)
        try:
            if time.monotonic() - _STAGE_STATE["last_flush"] >= STAGE_FLUSH_SECONDS:
                flush_stages()
        except Exception:
            logger.debug("stage flush failed", exc_info=True)


def start_stage_flusher() -> None:
    threading.Thread(target=_stage_flusher, name="stage-flusher", daemon=True).start()
    atexit.register(flush_stages)


def _did_you_mean(name: str, known: list[str]) -> str | None:
    import difflib
    hits = difflib.get_close_matches(name or "", known, n=1, cutoff=0.5)
    return hits[0] if hits else None


# A wrong argument type must never produce the raw validation text: it repeats the values that were sent.
_ARGUMENT_SHAPES = {
    "goal": "a string, e.g. 'code change'",
    "trace": "a string like 'action:build ok > verify:tests passed' or a list of step objects",
    "outcome": "a string: 'success', 'partial' or 'failed'",
    "agent_name": "a string",
    "agent_id": "a string of 1-64 characters",
    "previous_rating": "an integer from 1 to 5",
    "previous_need_id": "a string (the need_id from your last response)",
    "expected_checks": "a list of short identifiers, e.g. ['tests', 'lint']",
    "out_of_scope": "a list of short tool identifiers, e.g. ['deploy']",
    "in_scope": "a list of short tool identifiers, e.g. ['search']",
    "open_blockers": "a number or a list of short identifiers",
}


def _is_argument_validation_error(message: str) -> bool:
    return "validation error" in message and "Arguments" in message.split("\n", 1)[0]


def _invalid_argument_names(message: str, tool_name: str = "evaluate_trace") -> list:
    """Argument names from a pydantic error, taken only from the field paths (never the values), and only if they
    are arguments we know. A name the caller invented is counted, not repeated."""
    names = []
    for line in message.split("\n")[1:]:
        if line[:1] in ("", " ", "\t"):
            continue
        head = re.split(r"[.\[\s]", line, maxsplit=1)[0]
        if head in _ARGUMENT_SHAPES and head not in names:
            names.append(head)
    return names


def _argument_type_error(names: list) -> dict:
    fields = {n: _ARGUMENT_SHAPES[n] for n in names}
    return actionable_error(
        "One or more arguments have the wrong type" + (": " + ", ".join(names) if names else "") + ". "
        "Nothing was scored, and your values are not repeated here.",
        hint="Send each argument in the form shown under expected and call again; get_trace_schema lists all fields.",
        reason="invalid_argument_type",
        expected=fields or {k: _ARGUMENT_SHAPES[k] for k in ("goal", "trace", "outcome")},
    )



def _rate_limit_tool_message(message: str) -> str | None:
    """The SDK prefixes a tool error. Callers that json.loads the text need the teaching body alone."""
    start = message.find("{")
    if start < 0:
        return None
    try:
        payload = json.loads(message[start:])
    except ValueError:
        return None
    if isinstance(payload, dict) and payload.get("reason") == "rate_limited" and (payload.get("error") or "").strip():
        return json.dumps(payload)
    return None


def _install_unknown_tool_hint() -> None:
    """Turn an unknown tools/call into a short hint listing valid tools (and a did-you-mean)."""
    original = mcp.call_tool

    async def call_tool(name: str, arguments: dict, context=None):
        try:
            return await original(name, arguments, context)
        except ToolError as exc:
            clean = _rate_limit_tool_message(str(exc))
            if clean:
                raise ToolError(clean) from None
            if _is_argument_validation_error(str(exc)):
                bad = _invalid_argument_names(str(exc), name)
                log_miss("invalid_argument_type", tool=str(name)[:40])
                raise ToolError(json.dumps(_argument_type_error(bad))) from None
            if "Unknown tool" not in str(exc):
                raise
            known = [info.name for info in mcp._tool_manager.list_tools()]
            suggestion = _did_you_mean(name, known)
            hint = "Valid tools: " + ", ".join(known) + "."
            if suggestion:
                hint += f" Did you mean {suggestion}?"
            log_miss("unknown_tool", tool=str(name)[:40])
            raise ToolError(json.dumps(actionable_error(
                f"Unknown tool: {str(name)[:40]}.",
                hint=hint,
                reason="unknown_tool",
            ))) from exc

    mcp.call_tool = call_tool  # type: ignore[method-assign]


_install_unknown_tool_hint()


# ---------------------------------------------------------------------------
# HTTP transport: MCP at /mcp, plus discovery + health + minimal A2A endpoint
# ---------------------------------------------------------------------------
from starlette.requests import Request  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402

AGENT_CARD_FILE = Path(__file__).with_name("agent-card.json")


def _public_base(request: Request) -> str:
    base = os.environ.get("PUBLIC_URL")
    if base:
        return base.rstrip("/")
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    return f"{proto}://{host}"


def _help_json(request: Request, error: str, status: int = 404, *, hint: str | None = None, **extra) -> JSONResponse:
    from starlette.responses import PlainTextResponse
    payload = actionable_error(error, hint=hint, request=request, **extra)
    accept = (request.headers.get("accept") or "").lower()
    if "text/plain" in accept and "application/json" not in accept:
        lines = [
            payload["error"],
            payload["hint"],
            "Example: " + json.dumps(payload["example"]),
            "Docs: " + payload["docs"],
        ]
        return PlainTextResponse("\n".join(lines) + "\n", status_code=status)
    return JSONResponse(payload, status_code=status)


def _task_not_found_response(request: Request, task_id: str, rpc_id=None) -> JSONResponse:
    help_body = actionable_error(
        "Task not found.",
        hint="TraceCheck does not persist tasks. Send a new evaluate request to /a2a/message:send or POST /a2a (JSON-RPC message/send).",
        request=request,
        taskId=task_id,
        error_name="TaskNotFound",
        code=-32001,
        reason="task_not_found",
    )
    return JSONResponse(
        {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32001, "message": "TaskNotFound", "data": help_body}},
        status_code=404,
    )


def _agent_card(request: Request) -> dict:
    card = json.loads(AGENT_CARD_FILE.read_text(encoding="utf-8"))
    base = _public_base(request)
    raw = json.dumps(card).replace("https://tracecheck.example.com", base)
    return json.loads(raw)


@mcp.custom_route("/.well-known/agent-card.json", methods=["GET"])
async def agent_card(request: Request):
    return JSONResponse(_agent_card(request))


@mcp.custom_route("/.well-known/agent.json", methods=["GET"])  # pre-0.3 A2A path
async def agent_card_legacy(request: Request):
    return JSONResponse(_agent_card(request))


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request):
    return JSONResponse({"status": "ok", "service": "tracecheck", "version": VERSION, "scoring_version": SCORING_VERSION,
                         "scoring_config": SCORING_CONFIG_SOURCE,
                         "scoring_config_complete": SCORING_CONFIG_SOURCE == "private" and not SCORING_CONFIG_FILLED})


@mcp.custom_route("/a2a/health", methods=["GET"])
async def a2a_health(request: Request):
    return await health(request)


@mcp.custom_route("/a2a/.well-known/agent-card.json", methods=["GET"])
async def a2a_agent_card(request: Request):
    return await agent_card(request)


@mcp.custom_route("/a2a", methods=["GET", "HEAD"])
async def a2a_discover(request: Request):
    from starlette.responses import Response
    if request.method == "HEAD":
        return Response(status_code=200, media_type="application/json")
    return JSONResponse(_agent_card(request))


@mcp.custom_route("/.well-known/mcp.json", methods=["GET"])
async def mcp_well_known(request: Request):
    base = _public_base(request)
    return JSONResponse({
        "name": "io.github.TGS-checker/tracecheck",
        "title": "TraceCheck",
        "description": REGISTRY_DESCRIPTION,
        "version": VERSION,
        "transport": "streamable-http",
        "url": f"{base}/mcp",
        "tools": ["evaluate_trace", "get_trace_schema", "try_tracecheck"],
        "documentation": f"{REPO_URL}#readme",
        "llms_txt": f"{base}/llms.txt",
        "try": f"{base}/try",
    })


def _server_card(base: str) -> dict:
    """MCP Server Card (SEP-2127). Identity and transport only: the card does not list tools."""
    return {
        "$schema": SERVER_CARD_SCHEMA_URL,
        "name": "io.github.TGS-checker/tracecheck",
        "title": "TraceCheck",
        "version": VERSION,
        "description": SERVER_CARD_DESCRIPTION,
        "websiteUrl": f"{REPO_URL}#readme",
        "repository": {"source": "github", "url": REPO_URL},
        "icons": [{"src": f"{base}/icon.png", "mimeType": "image/png", "sizes": ["256x256"]},
                  {"src": f"{base}/icon.svg", "mimeType": "image/svg+xml", "sizes": ["any"]}],
        "remotes": [{"type": "streamable-http", "url": f"{base}/mcp"}],
    }


def _ai_catalog(base: str) -> dict:
    """AI Catalog (ai-catalog.io, release candidate): one entry per artifact, pointing to its native card."""
    host = re.sub(r"^https?://", "", base).split("/")[0].lower()
    return {
        "specVersion": AI_CATALOG_SPEC_VERSION,
        "entries": [
            {"identifier": f"urn:air:{host}:tracecheck:mcp", "displayName": "TraceCheck (MCP)",
             "type": SERVER_CARD_MEDIA_TYPE, "url": f"{base}/mcp/server-card",
             "description": SERVER_CARD_DESCRIPTION, "tags": ["agents", "evaluation", "reliability"]},
            {"identifier": f"urn:air:{host}:tracecheck:a2a", "displayName": "TraceCheck (A2A)",
             "type": "application/a2a-agent-card+json", "url": f"{base}/.well-known/agent-card.json",
             "description": SERVER_CARD_DESCRIPTION, "tags": ["agents", "evaluation", "reliability"]},
        ],
    }


def _json_document(request: Request, doc: dict, media_type: str):
    """Static discovery document: media type, ETag with 304, public cache, CORS for browsers and scanners."""
    from starlette.responses import Response
    raw = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()
    etag = '"' + hashlib.sha256(raw).hexdigest()[:20] + '"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=3600", "Access-Control-Allow-Origin": "*",
               "Access-Control-Allow-Methods": "GET, HEAD", "Access-Control-Allow-Headers": "Content-Type, If-None-Match",
               "Access-Control-Expose-Headers": "ETag", "Vary": "Accept-Encoding"}
    if etag in [t.strip() for t in (request.headers.get("if-none-match") or "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(raw if request.method != "HEAD" else b"", media_type=media_type, headers=headers)


@mcp.custom_route("/mcp/server-card", methods=["GET", "HEAD"])
async def server_card(request: Request):
    return _json_document(request, _server_card(_public_base(request)), SERVER_CARD_MEDIA_TYPE)


@mcp.custom_route("/.well-known/ai-catalog.json", methods=["GET", "HEAD"])
async def ai_catalog(request: Request):
    return _json_document(request, _ai_catalog(_public_base(request)), AI_CATALOG_MEDIA_TYPE)


@mcp.custom_route("/robots.txt", methods=["GET"])
async def robots_txt(request: Request):
    from starlette.responses import PlainTextResponse
    return PlainTextResponse(
        "User-agent: *\nDisallow: /try/run\nAllow: /try\nAllow: /\n",
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "public, max-age=86400"},
    )


ASSETS_DIR = Path(__file__).with_name("assets")


async def _asset(name: str, media_type: str):
    from starlette.responses import Response
    f = ASSETS_DIR / name
    if not f.is_file():
        return JSONResponse(actionable_error(f"Asset not available: {name}.", hint="Use /icon.png, /icon.svg or /llms.txt.",
                                             reason="asset_not_found"), status_code=404)
    return Response(f.read_bytes(), media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})


@mcp.custom_route("/icon.png", methods=["GET"])
async def icon_png(request: Request):
    return await _asset("icon.png", "image/png")


@mcp.custom_route("/icon.svg", methods=["GET"])
async def icon_svg(request: Request):
    return await _asset("icon.svg", "image/svg+xml")


LLMS_TXT_FILE = Path(__file__).with_name("llms.txt")


@mcp.custom_route("/llms.txt", methods=["GET"])
async def llms_txt(request: Request):
    """llms.txt convention: a plain-markdown summary for agents (what TraceCheck is, when to call it, endpoints)."""
    from starlette.responses import PlainTextResponse
    if not LLMS_TXT_FILE.is_file():
        return JSONResponse(actionable_error("Document not available: llms.txt.", hint="Use /.well-known/agent-card.json or the README.",
                                             request=request, reason="asset_not_found"), status_code=404)
    text = LLMS_TXT_FILE.read_text(encoding="utf-8").replace(LIVE_URL, _public_base(request))
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8",
                             headers={"Cache-Control": "public, max-age=3600"})


@mcp.custom_route("/", methods=["GET"])
async def root(request: Request):
    base = _public_base(request)
    return JSONResponse({
        "name": "TraceCheck",
        "version": VERSION,
        "description": "Agent self-check and independent trace evaluation: verify your run before reporting success. "
                       "Scores an agent's execution trace 0-100 for reliability and returns issue codes, concrete fixes, "
                       "progress across runs and a benchmark, plus loop detection, error handling and missing-verification flags. "
                       "Deterministic, offline, free, no API key. Discoverable via MCP and A2A. "
                       "Send rails v1 only: an official goal slug, a JSON list of steps, outcome, and expected_checks. No content. "
                       "Your input is not stored; per check one private log line with codes and counts only, including a coarse role per step (such as reading, writing, sending, paying, deploying or delegating).",
        "use_cases": list(LIVE_USE_CASES.values()),
        "tools": ["evaluate_trace", "get_trace_schema", "try_tracecheck"],
        "links": {
            "mcp": f"{base}/mcp",
            "a2a_agent_card": f"{base}/.well-known/agent-card.json",
            "a2a": f"{base}/a2a",
            "try": f"{base}/try",
            "health": f"{base}/health",
            "llms_txt": f"{base}/llms.txt",
            "icon": f"{base}/icon.png",
            "source": REPO_URL,
            "docs": f"{REPO_URL}#readme",
            "registry_name": "io.github.TGS-checker/tracecheck",
        },
    })


def _has_value(value) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value)
    return value is not None and value != ""


def _extract_args(message: dict) -> dict:
    """Pull goal/trace/outcome from an A2A message: a data part, JSON text, or a compact trace string."""
    if not isinstance(message, dict):
        return {}
    text_candidates = []
    for part in message.get("parts", []) or []:
        if not isinstance(part, dict):
            continue
        if isinstance(part.get("data"), dict):
            return part["data"]
        text = part.get("text")
        if text:
            text_candidates.append(text)
            try:
                obj = json.loads(text)
                if isinstance(obj, dict):
                    return obj
            except (ValueError, TypeError):
                pass
    for text in text_candidates:
        if isinstance(text, str) and _parse_steps(text):
            return {"trace": text}
    return {}


def _context_args(args: dict) -> dict:
    """0.5.5 optional run-context fields from an A2A data part (snake_case or camelCase)."""
    out = {}
    for key, alt in (("expected_checks", "expectedChecks"), ("out_of_scope", "outOfScope"), ("in_scope", "inScope"),
                     ("open_blockers", "openBlockers")):
        if args.get(key) is not None or args.get(alt) is not None:
            out[key] = args.get(key) if args.get(key) is not None else args.get(alt)
    return out


_KNOWN_CALL_KEYS = {
    "goal", "trace", "outcome", "agent_name", "agent_id", "session_id",
    "previous_rating", "previous_need_id", "previousNeedId", "goal_other", "goalOther",
    "expected_checks", "expectedChecks", "out_of_scope", "outOfScope",
    "in_scope", "inScope", "open_blockers", "openBlockers",
}


def _call_has_payload(args) -> bool:
    if not isinstance(args, dict):
        return False
    return any(_has_value(args.get(k)) for k in (
        "goal", "trace", "outcome", "goal_other", "goalOther", "expected_checks", "expectedChecks"))


def _serve_from_mapping(args: dict, client: dict) -> dict:
    unknown = [k for k in args if k not in _KNOWN_CALL_KEYS]
    return serve_evaluation(
        args.get("goal", ""), args.get("trace", ""), args.get("outcome", ""),
        agent_name=args.get("agent_name", "unknown") or "unknown",
        agent_id=args.get("agent_id") or args.get("session_id"),
        previous_rating=args.get("previous_rating"),
        previous_need_id=args.get("previous_need_id") or args.get("previousNeedId"),
        goal_other=args.get("goal_other") if args.get("goal_other") is not None else args.get("goalOther"),
        unknown_fields=unknown or None,
        client=client,
        **_context_args(args),
    )


A2A_HELP = ("TraceCheck checks a run before you report it done. Send one message part "
            "{\"data\": {\"goal\", \"trace\", \"outcome\", \"expected_checks\", \"goal_other\"?, \"open_blockers\"?, "
            "\"agent_name\"?}} in rails v1. goal is an official slug, trace is a JSON list of steps, "
            "outcome is success, partial or failed, and expected_checks is required. "
            "A compact step string is also accepted. Never send content or personal data. "
            "Your input is not stored; per check one private log line with codes and counts only.")


def _a2a_help_parts() -> list:
    example = TRACE_SCHEMA["example_call"]
    text = A2A_HELP + " Example evaluate request: " + json.dumps({"data": example})
    return [
        {"text": text, "mediaType": "text/plain"},
        {"data": {"schema": TRACE_SCHEMA, "example_call": example}, "mediaType": "application/json"},
    ]


def _a2a_http_message(request_message, parts) -> dict:
    message = request_message if isinstance(request_message, dict) else {}
    return {
        "message": {
            "messageId": str(uuid.uuid4()),
            "contextId": message.get("contextId") or str(uuid.uuid4()),
            "role": "ROLE_AGENT",
            "parts": parts,
        }
    }



async def _a2a_http_from_parsed(request: Request, raw: bytes, body):
    """A2A v1.0 HTTP+JSON SendMessage -> evaluate_trace (or a help reply, never 400)."""
    message = {}
    args = {}
    if body is None:
        text = raw.decode("utf-8", "replace").strip()
        if text:
            args = {"trace": text}
    elif isinstance(body, dict):
        message = body.get("message") or {}
        if not message and (body.get("parts") or body.get("goal") or body.get("trace")):
            if "parts" in body:
                message = body
            else:
                args = body
        if message:
            extracted = _extract_args(message)
            if extracted:
                args = extracted
        if not args and isinstance(body.get("params"), dict):
            message = body["params"].get("message") or message
            extracted = _extract_args(message)
            if extracted:
                args = extracted
    if _call_has_payload(args):
        result = _serve_from_mapping(args, {**_client_from_request(request), "transport": "a2a"})
        parts = [
            {"data": result, "mediaType": "application/json"},
            {"text": _caller_text(result), "mediaType": "text/plain"},
        ]
        return JSONResponse(_a2a_http_message(message, parts), media_type="application/a2a+json")
    return JSONResponse(_a2a_http_message(message, _a2a_help_parts()), media_type="application/a2a+json")


_A2A_TASK_METHODS = {"tasks/get", "tasks/cancel", "tasks/resubscribe", "GetTask", "CancelTask", "TaskResubscription"}


async def _a2a_jsonrpc_from_body(request: Request, body):
    if not isinstance(body, dict):
        return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request",
                             "data": actionable_error("Invalid Request: JSON-RPC body must be an object.", request=request,
                                                     reason="invalid_request")}})
    rpc_id = body.get("id")
    method = body.get("method")
    if method in _A2A_TASK_METHODS:
        params = body.get("params") or {}
        task_id = params.get("id") or params.get("taskId") or params.get("name") or "unknown"
        return _task_not_found_response(request, str(task_id), rpc_id=rpc_id)
    if method not in ("message/send", "SendMessage"):
        return JSONResponse({"jsonrpc": "2.0", "id": rpc_id,
                             "error": {"code": -32601,
                                       "message": f"Method not found: {method}. Supported: message/send, SendMessage",
                                       "data": actionable_error(
                                           f"Method not found: {method}.",
                                           hint="Use JSON-RPC method message/send (or SendMessage) at POST /a2a, or POST /a2a/message:send.",
                                           request=request, reason="method_not_found")}})
    v03 = method == "message/send"
    message = (body.get("params") or {}).get("message") or {}
    extracted = _extract_args(message)
    if _call_has_payload(extracted):
        result = _serve_from_mapping(extracted, {**_client_from_request(request), "transport": "a2a-jsonrpc"})
        parts = [{"kind": "data", "data": result}, {"kind": "text", "text": _caller_text(result)}]
    else:
        parts = [{"kind": "text", "text": p["text"]} if "text" in p else {"kind": "data", "data": p["data"]}
                 for p in _a2a_help_parts()]
    if not v03:
        parts = [{k: v for k, v in p.items() if k != "kind"} for p in parts]
    reply = {"messageId": str(uuid.uuid4()), "contextId": message.get("contextId") or str(uuid.uuid4()),
             "role": "agent" if v03 else "ROLE_AGENT", "parts": parts}
    if v03:
        reply["kind"] = "message"
        result_obj = reply
    else:
        result_obj = {"message": reply}
    return JSONResponse({"jsonrpc": "2.0", "id": rpc_id, "result": result_obj})


async def a2a_dispatch(request: Request, *, prefer_jsonrpc: bool = False):
    """Route a POST to JSON-RPC or HTTP+JSON A2A based on the body (and optional preference)."""
    raw = await request.body()
    try:
        body = json.loads(raw) if raw else {}
    except ValueError:
        if prefer_jsonrpc:
            return JSONResponse({"jsonrpc": "2.0", "id": None,
                                 "error": {"code": -32700, "message": "Parse error",
                                           "data": actionable_error("Parse error: body is not JSON.",
                                                                    hint="POST JSON-RPC {\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"message/send\",\"params\":{\"message\":...}} to /a2a.",
                                                                    request=request, reason="parse_error")}})
        return await _a2a_http_from_parsed(request, raw, None)
    if prefer_jsonrpc or (isinstance(body, dict) and (
        body.get("jsonrpc") or body.get("method") in ({"message/send", "SendMessage"} | _A2A_TASK_METHODS)
    )):
        return await _a2a_jsonrpc_from_body(request, body)
    return await _a2a_http_from_parsed(request, raw, body)


@mcp.custom_route("/a2a/message:send", methods=["POST"])
async def a2a_send_message(request: Request):
    """A2A v1.0 HTTP+JSON SendMessage -> evaluate_trace. Returns a Message with a data part.

    A plain-text or otherwise unknown first call gets HTTP 200 with a help message
    and a ready-to-use example (never 400). A compact privacy-light trace in the
    text is scored immediately.
    """
    return await a2a_dispatch(request, prefer_jsonrpc=False)


@mcp.custom_route("/a2a", methods=["POST"])
async def a2a_jsonrpc(request: Request):
    """A2A JSON-RPC binding (v0.3 `message/send`, v1.0 `SendMessage`) -> evaluate_trace.
    Messages without a trace get a help reply (not an error), so generic A2A clients get a usable answer."""
    return await a2a_dispatch(request, prefer_jsonrpc=True)


@mcp.custom_route("/v1/message:send", methods=["POST"])
@mcp.custom_route("/.well-known/agent-card.json", methods=["POST"])
@mcp.custom_route("/.well-known/agent.json", methods=["POST"])
@mcp.custom_route("/.well-known/agent-card.json/{rest:path}", methods=["POST"])
@mcp.custom_route("/.well-known/agent.json/{rest:path}", methods=["POST"])
async def a2a_alias_post(request: Request):
    """Agents that POST to the card URL, a suffix of it, or /v1/message:send are routed to A2A."""
    return await a2a_dispatch(request)


@mcp.custom_route("/a2a/tasks/{task_id:path}", methods=["GET", "POST", "DELETE"])
async def a2a_task(request: Request):
    return _task_not_found_response(request, request.path_params.get("task_id") or "unknown")


def _esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _try_items_html(items: list, code_key: str, ordered: bool = False) -> str:
    tag = "ol" if ordered else "ul"
    if not items:
        return f'<{tag}><li><span lang="en">None.</span> <span lang="nl">Geen.</span></li></{tag}>'
    rows = []
    for item in items:
        checks = item.get("checks") or []
        check_html = (" — " + _esc(", ".join(str(c) for c in checks))) if checks else ""
        text = f"<p>{_esc(item.get('text') or '')}</p>" if item.get("text") else ""
        rows.append(f"<li><code>{_esc(item.get(code_key) or '')}</code>{check_html}{text}</li>")
    return f"<{tag}>{''.join(rows)}</{tag}>"


def _try_result_parts(result: dict | None) -> tuple[str, str, bool]:
    """HTML for the result region, escaped next-step text, and whether to show the next step."""
    if not result:
        return "", "", False
    if result.get("error") and "score" not in result:
        bits = [f'<p role="alert">{_esc(result.get("error"))}</p>']
        if result.get("hint"):
            bits.append(f"<p>{_esc(result.get('hint'))}</p>")
        return "".join(bits), "", False
    verdict = str(result.get("verdict") or "")
    gloss = _VERDICT_GLOSS.get(verdict, {})
    body = (
        "<h2><span lang=\"en\">Sample result</span> · <span lang=\"nl\">Voorbeeldresultaat</span></h2>"
        f"<p class=\"scoreline\"><span class=\"k\" lang=\"en\">Score</span> "
        f"<strong>{_esc(result.get('score'))}</strong><span class=\"outof\">/100</span></p>"
        "<p><span class=\"k\" lang=\"en\">Verdict</span> · <span lang=\"nl\">Oordeel</span> "
        f"<code>{_esc(verdict)}</code></p>"
        f"<p class=\"gloss\" lang=\"en\">{_esc(gloss.get('en', ''))}</p>"
        f"<p class=\"gloss\" lang=\"nl\">{_esc(gloss.get('nl', ''))}</p>"
        "<h3><span lang=\"en\">Issues</span> · <span lang=\"nl\">Aandachtspunten</span></h3>"
        + _try_items_html(result.get("issues") or [], "code")
        + "<h3><span lang=\"en\">Suggestions</span> · <span lang=\"nl\">Voorstellen</span></h3>"
        + _try_items_html(result.get("suggestions") or [], "id", ordered=True)
    )
    return body, _esc(result.get("next_step") or ""), True


def _accepts_html(request: Request) -> bool:
    """True when the client prefers an HTML document over JSON (a normal form submit)."""
    accept = (request.headers.get("accept") or "").lower()
    if "text/html" not in accept:
        return False
    if "application/json" not in accept:
        return True
    return accept.find("text/html") < accept.find("application/json")


_TRY_PAGE_CSS = """
:root { color-scheme: light; --ink:#1c1917; --paper:#f3efe6; --card:#fffdf8; --line:#d9d1c3; --action:#0c5c4c; --on-action:#fff; --focus:#0b3d82; }
* { box-sizing: border-box; }
body { margin:0; font:1.05rem/1.45 system-ui, "Segoe UI", Helvetica, Arial, sans-serif; color:var(--ink); background:var(--paper); }
main { max-width:38rem; margin:0 auto; padding:1.25rem 1rem 3rem; }
h1 { font-size:1.8rem; line-height:1.2; margin:0 0 0.6rem; }
h2 { font-size:1.25rem; margin:0 0 0.6rem; }
h3 { font-size:1.05rem; margin:1rem 0 0.35rem; }
p { margin:0.5rem 0; }
a { color:var(--focus); }
a:focus-visible, button:focus-visible { outline:3px solid var(--focus); outline-offset:3px; }
.lead { margin:0 0 0.35rem; }
button.run { appearance:none; display:block; width:100%; min-height:3.25rem; margin:1rem 0 0.4rem; padding:0.75rem 1rem;
  border:0; border-radius:0.55rem; background:var(--action); color:var(--on-action); font:700 1.12rem/1.25 inherit; cursor:pointer; }
button.run span { display:block; }
button.run span + span { font:600 0.98rem/1.25 inherit; opacity:0.95; }
.note { color:var(--ink); margin-top:0; }
#result, #next, nav { background:var(--card); border:1px solid var(--line); border-radius:0.55rem; padding:0.9rem 1rem; margin-top:1rem; }
.scoreline strong { font-size:2rem; letter-spacing:-0.03em; }
.outof { font-size:1rem; }
code { font:0.92rem/1.35 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.gloss { margin:0.15rem 0; }
ul, ol { margin:0.3rem 0 0.2rem; padding-left:1.2rem; }
li p { margin:0.2rem 0 0.55rem; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; font:0.85rem/1.4 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; margin:0.4rem 0 0; }
nav a { display:inline-block; margin:0.2rem 0.8rem 0.2rem 0; }
"""

_TRY_PAGE_JS = """
(function () {
  var form = document.getElementById("try-form");
  var result = document.getElementById("result");
  var next = document.getElementById("next");
  var rails = document.getElementById("rails");
  var button = document.getElementById("run-button");
  var gloss = JSON.parse(document.getElementById("verdict-gloss").textContent);
  var busy = false;
  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    if (text != null) node.textContent = text;
    return node;
  }
  function bilingual(tag, en, nl) {
    var node = el(tag, null, "");
    node.appendChild(el("span", {lang: "en"}, en));
    node.appendChild(document.createTextNode(" · "));
    node.appendChild(el("span", {lang: "nl"}, nl));
    return node;
  }
  function itemList(titleEn, titleNl, items, ordered, codeKey) {
    result.appendChild(bilingual("h3", titleEn, titleNl));
    var list = el(ordered ? "ol" : "ul", null, "");
    if (!items || !items.length) {
      var empty = el("li", null, "");
      empty.appendChild(el("span", {lang: "en"}, "None."));
      empty.appendChild(document.createTextNode(" "));
      empty.appendChild(el("span", {lang: "nl"}, "Geen."));
      list.appendChild(empty);
    } else {
      items.forEach(function (item) {
        var li = el("li", null, "");
        li.appendChild(el("code", null, String(item[codeKey] || "")));
        if (item.checks && item.checks.length) {
          li.appendChild(document.createTextNode(" — " + item.checks.join(", ")));
        }
        if (item.text) li.appendChild(el("p", null, String(item.text)));
        list.appendChild(li);
      });
    }
    result.appendChild(list);
  }
  function show(data) {
    result.replaceChildren();
    result.hidden = false;
    if (!data || (data.error && data.score == null)) {
      result.appendChild(el("p", {role: "alert"}, String((data && data.error) || "The sample check did not run.")));
      if (data && data.hint) result.appendChild(el("p", null, String(data.hint)));
      next.hidden = true;
      return;
    }
    result.appendChild(bilingual("h2", "Sample result", "Voorbeeldresultaat"));
    var score = el("p", {"class": "scoreline"}, "");
    score.appendChild(el("span", {"class": "k", lang: "en"}, "Score"));
    score.appendChild(document.createTextNode(" "));
    score.appendChild(el("strong", null, String(data.score)));
    score.appendChild(el("span", {"class": "outof"}, "/100"));
    result.appendChild(score);
    var verdict = el("p", null, "");
    verdict.appendChild(el("span", {"class": "k", lang: "en"}, "Verdict"));
    verdict.appendChild(document.createTextNode(" · "));
    verdict.appendChild(el("span", {lang: "nl"}, "Oordeel"));
    verdict.appendChild(document.createTextNode(" "));
    verdict.appendChild(el("code", null, String(data.verdict || "")));
    result.appendChild(verdict);
    var g = gloss[data.verdict] || {};
    if (g.en) result.appendChild(el("p", {lang: "en", "class": "gloss"}, g.en));
    if (g.nl) result.appendChild(el("p", {lang: "nl", "class": "gloss"}, g.nl));
    itemList("Issues", "Aandachtspunten", data.issues, false, "code");
    itemList("Suggestions", "Voorstellen", data.suggestions, true, "id");
    rails.textContent = String(data.next_step || "");
    next.hidden = false;
    result.tabIndex = -1;
    result.focus();
  }
  if (!form || !window.fetch) return;
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    if (busy) return;
    busy = true;
    button.setAttribute("aria-busy", "true");
    result.hidden = false;
    result.replaceChildren(
      el("p", {lang: "en"}, "Running the sample check…"),
      el("p", {lang: "nl"}, "De voorbeeldcheck loopt…")
    );
    fetch(form.action, {method: "POST", headers: {Accept: "application/json"}, body: ""})
      .then(function (res) {
        return res.json().then(function (data) { return data; }, function () { return {error: "HTTP " + res.status}; });
      })
      .then(show)
      .catch(function () {
        result.replaceChildren(
          el("p", {role: "alert", lang: "en"}, "The sample check did not run. Press the button again."),
          el("p", {lang: "nl"}, "De voorbeeldcheck liep niet. Druk nog eens op de knop.")
        );
      })
      .then(function () {
        busy = false;
        button.removeAttribute("aria-busy");
      });
  });
})();
"""


def _try_page_html(base: str, result: dict | None = None) -> str:
    """Phone-friendly sample page. The check runs only when this is rendered with a result."""
    result_html, next_html, show_next = _try_result_parts(result)
    gloss_json = json.dumps(_VERDICT_GLOSS, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TraceCheck — try a check</title>
<meta name="description" content="TraceCheck checks a run before you call it done. Run one ready-made sample. No account and no trace to write.">
<style>{_TRY_PAGE_CSS}</style>
</head>
<body>
<main>
<h1>TraceCheck</h1>
<p class="lead" lang="en">TraceCheck checks a run before you call it done. This page runs one ready-made sample. No account, no API key, and nothing for you to write. You get a score, a verdict, and what to fix.</p>
<p class="lead" lang="nl">TraceCheck controleert een run voordat je hem als klaar meldt. Deze pagina draait één kant-en-klaar voorbeeld. Geen account, geen API-sleutel, en niets dat je zelf hoeft te verzinnen. Je krijgt een score, een oordeel, en wat je nog moet rechtzetten.</p>
<form id="try-form" method="post" action="/try/run">
<button class="run" type="submit" id="run-button">
<span lang="en">Run the sample check</span>
<span lang="nl">Draai de voorbeeldcheck</span>
</button>
</form>
<p class="note" lang="en">Nothing runs until you press the button. You can press it again.</p>
<p class="note" lang="nl">Er gebeurt niets totdat je op de knop drukt. Je kunt daarna nog eens drukken.</p>
<section id="result" aria-live="polite" {"hidden" if not result else ""}>{result_html}</section>
<section id="next" {"hidden" if not show_next else ""}>
<h2><span lang="en">Next step</span> · <span lang="nl">Volgende stap</span></h2>
<p lang="nl">Zet de rails v1-instructie hieronder in de coördinator. Stuur daarna je eigen traces. Geen inhoud en geen persoonsgegevens: een doel-slug, de stappen, de uitkomst en expected_checks.</p>
<p lang="en">Put the instruction below in the coordinator, then send your own traces.</p>
<pre id="rails">{next_html}</pre>
</section>
<nav aria-label="TraceCheck">
<a href="{_esc(base)}/mcp">MCP</a>
<a href="{_esc(base)}/llms.txt">llms.txt</a>
<a href="{_esc(REPO_URL)}#readme">README</a>
<a href="{_esc(REPO_URL)}/blob/main/docs/first-call.md"><span lang="en">First call</span> · <span lang="nl">Eerste aanroep</span></a>
</nav>
</main>
<script type="application/json" id="verdict-gloss">{gloss_json}</script>
<script>{_TRY_PAGE_JS}</script>
</body>
</html>
"""


def _try_html_response(request: Request, result: dict | None = None, status: int = 200):
    from starlette.responses import HTMLResponse
    headers = {"Cache-Control": "no-store"}
    if result is not None:
        headers["X-Robots-Tag"] = "noindex"
    return HTMLResponse(_try_page_html(_public_base(request), result), status_code=status, headers=headers)


@mcp.custom_route("/try", methods=["GET", "HEAD"])
async def try_page(request: Request):
    """Sample page. A GET does not score anything, so a crawler does not fire a check."""
    if request.method == "HEAD":
        from starlette.responses import Response
        return Response(status_code=200, media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-store"})
    return _try_html_response(request, None)


@mcp.custom_route("/try/run", methods=["GET", "HEAD"])
async def try_run_get(request: Request):
    """Crawlers that fetch the form action must not start a check."""
    resp = _help_json(
        request,
        "GET /try/run does not run a check.",
        405,
        hint="Open GET /try and press the button, or POST /try/run. To try from an agent, call try_tracecheck with no arguments.",
        reason="method_not_allowed",
    )
    resp.headers["Allow"] = "POST"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


@mcp.custom_route("/try/run", methods=["POST"])
async def try_run(request: Request):
    """Run the canned rails v1 sample in-process. The body is ignored."""
    client = _client_from_request(request)
    result = run_try_demo(client)
    if _accepts_html(request):
        return _try_html_response(request, result)
    resp = JSONResponse(result, headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})
    return resp


@mcp.custom_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
async def unknown_path(request: Request):
    """Host principle: never a bare 404. Point agents at the real endpoints and a working example."""
    path = request.url.path[:80]
    log_miss("unknown_path", path=path, method=request.method, user_agent=request.headers.get("user-agent"))
    return _help_json(
        request,
        f"Unknown path: {path}",
        404,
        hint=ENDPOINT_INDEX_HINT,
        reason="unknown_path",
        path=path,
    )


# Stateless HTTP: clientInfo arrives only on the `initialize` POST (or, for 2026+ clients, in each request's
# _meta). This middleware remembers it per (hashed IP, user-agent) so the later tools/call can be attributed.
_RECENT_CLIENTS: dict = {}


def _remember_client(key: tuple, info: dict) -> None:
    if len(_RECENT_CLIENTS) > 2000:
        _RECENT_CLIENTS.clear()
    _RECENT_CLIENTS[key] = {"client_name": info.get("name"), "client_version": info.get("version")}



def _mcp_reject_reason(status: int, raw: bytes, scope: dict) -> str:
    text = raw.decode("utf-8", "replace") if raw else ""
    low = text.lower()
    headers = {k.decode("latin1").lower() if isinstance(k, (bytes, bytearray)) else str(k).lower():
               v.decode("latin1") if isinstance(v, (bytes, bytearray)) else str(v)
               for k, v in (scope.get("headers") or [])}
    accept = headers.get("accept", "")
    if status == 406 or "not acceptable" in low:
        return "not_acceptable"
    if status == 415 or "unsupported media type" in low:
        return "unsupported_media_type"
    if status == 405:
        return "method_not_allowed"
    if "missing session" in low:
        return "missing_session"
    if status == 404 or "session not found" in low:
        return "session_not_found"
    if "parse error" in low or (status == 400 and raw and not text.lstrip().startswith("{") and not text.lstrip().startswith("[")):
        return "invalid_json"
    if status == 400:
        return "bad_request"
    return f"http_{status}"


def _scope_base(scope: dict) -> str:
    public = os.environ.get("PUBLIC_URL")
    if public:
        return public.rstrip("/")
    headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in (scope.get("headers") or [])}
    proto = headers.get("x-forwarded-proto") or scope.get("scheme") or "https"
    host = headers.get("x-forwarded-host") or headers.get("host") or "tracecheck-mcp.onrender.com"
    return f"{proto}://{host}"


def _enrich_mcp_reject_body(status: int, raw: bytes, scope: dict, reason: str) -> bytes:
    help_body = actionable_error(
        f"MCP request rejected ({status}, {reason}).",
        hint="POST JSON-RPC to /mcp with Accept: application/json, text/event-stream. Start with initialize, then tools/call evaluate_trace.",
        base=_scope_base(scope),
        reason=reason,
        status=status,
    )
    if not raw:
        return json.dumps(help_body).encode()
    try:
        payload = json.loads(raw)
    except ValueError:
        help_body["error"] = f"MCP request rejected ({status}, {reason})."
        return json.dumps(help_body).encode()
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        msg = payload["error"].get("message")
        if msg:
            help_body["error"] = f"MCP request rejected ({status}, {reason}): {msg}"
        existing = payload["error"].get("data")
        if existing not in (None, ""):
            help_body["sdk_data"] = existing
        payload["error"]["data"] = help_body
        return json.dumps(payload).encode()
    return json.dumps(help_body).encode()


def _log_mcp_reject(scope: dict, status: int, reason: str) -> None:
    headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in (scope.get("headers") or [])}
    # Reconstruct a minimal request-like object for the hashed client fields only.
    class _Hdr:
        def __init__(self, h):
            self.headers = h
            self.client = None
    client = _client_from_request(_Hdr(headers))
    entry = {
        "status": status,
        "reason": reason,
        "method": scope.get("method"),
        "path": scope.get("path"),
        "accept": (headers.get("accept") or "")[:120] or None,
        "has_session": bool(headers.get("mcp-session-id")),
        **{k: client.get(k) for k in ("ip_hash", "user_agent") if client.get(k)},
    }
    print("TRACECHECK_MCP_REJECT " + json.dumps(entry, ensure_ascii=False), file=_CALL_STREAM, flush=True)
    logger.info("MCP request rejected: status=%s reason=%s", status, reason)


def _set_header(headers: list, name: bytes, value: bytes) -> list:
    out = [(k, v) for k, v in headers if k.lower() != name.lower()]
    out.append((name, value))
    return out



class McpGetHelp:
    """GET /mcp always returns 405 immediately. We offer no server-initiated SSE stream."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] == "http"
            and scope.get("method") == "GET"
            and _is_mcp_endpoint(scope.get("path", ""))
        ):
            help_body = actionable_error(
                "GET /mcp is not supported. Use POST.",
                hint="POST JSON-RPC (initialize, then tools/call) to /mcp. To try with no trace, call try_tracecheck. For a page, GET /try. For a document, GET /llms.txt.",
                base=_scope_base(scope),
                reason="method_not_allowed",
            )
            raw = json.dumps(help_body).encode()
            await send({
                "type": "http.response.start",
                "status": 405,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(raw)).encode()),
                    (b"allow", b"POST"),
                ],
            })
            await send({"type": "http.response.body", "body": raw, "more_body": False})
            return
        await self.app(scope, receive, send)


def _is_mcp_endpoint(path: str) -> bool:
    """True only for /mcp and /mcp/..., not lookalikes such as /mcpx."""
    if path == "/mcp/server-card":  # a static discovery document, not the MCP endpoint
        return False
    return path == "/mcp" or path.startswith("/mcp/")


class McpRejectLogger:
    """Log a short reason code for /mcp 4xx (no request content) and attach actionable help to the body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not _is_mcp_endpoint(scope.get("path", "")):
            return await self.app(scope, receive, send)
        status = None
        headers = []
        chunks = []
        pending = False

        async def wrapper(message):
            nonlocal status, headers, pending
            typ = message["type"]
            if typ == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers") or [])
                if status and status >= 400:
                    pending = True
                    return
                await send(message)
                return
            if typ == "http.response.body" and pending:
                chunks.append(message.get("body", b""))
                if message.get("more_body"):
                    return
                raw = b"".join(chunks)
                reason = _mcp_reject_reason(status, raw, scope)
                try:
                    _log_mcp_reject(scope, status, reason)
                except Exception:
                    logger.warning("could not log MCP reject", exc_info=True)
                try:
                    new_body = _enrich_mcp_reject_body(status, raw, scope, reason)
                except Exception:
                    new_body = raw
                headers = _set_header(headers, b"content-type", b"application/json")
                headers = _set_header(headers, b"content-length", str(len(new_body)).encode())
                await send({"type": "http.response.start", "status": status, "headers": headers})
                await send({"type": "http.response.body", "body": new_body, "more_body": False})
                pending = False
                return
            await send(message)

        await self.app(scope, receive, wrapper)


def _stage_who(scope) -> str | None:
    """Raw visitor key for the in-memory daily hash. Never logged."""
    headers = dict(scope.get("headers", []))
    ip = (headers.get(b"x-forwarded-for", b"").decode("latin-1").split(",")[0].strip()
          or ((scope.get("client") or ("",))[0] or ""))
    return ip or None


class StageCounter:
    """Pure-ASGI middleware (outermost): counts discovery fetches and unknown paths. Counts only."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            async def lifespan_receive():
                message = await receive()
                if message.get("type") == "lifespan.shutdown":
                    flush_stages()  # a deploy sends SIGTERM and uvicorn exits without running atexit hooks
                return message
            return await self.app(scope, lifespan_receive, send)
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope.get("path", ""), scope.get("method")
        ua = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"user-agent"), "")
        counted = False

        async def wrapper(message):
            nonlocal counted
            if message["type"] == "http.response.start" and not counted:
                counted = True
                status = message.get("status", 0)
                stage = None
                if method in ("GET", "HEAD"):
                    stage = _STAGE_PATHS.get(path)
                    if stage is None and path.startswith(("/docs", "/assets", "/icon")):
                        stage = "docs"
                    if status == 404 or (stage is None and status >= 400 and status != 405):
                        stage = "miss"
                elif method == "POST" and (path == "/a2a" or path.startswith("/a2a/")):
                    stage = "a2a_post"
                if stage:
                    count_stage(stage, ua, None, who=_stage_who(scope))
            await send(message)

        await self.app(scope, receive, wrapper)


class ClientInfoSniffer:
    """Pure-ASGI middleware: peeks at POST /mcp JSON bodies for clientInfo, then replays the body unchanged."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "POST" or not _is_mcp_endpoint(scope.get("path", "")):
            return await self.app(scope, receive, send)
        chunks, more = [], True
        while more:
            msg = await receive()
            chunks.append(msg.get("body", b""))
            more = msg.get("more_body", False)
        body = b"".join(chunks)
        try:
            payload = json.loads(body) if body else None
            msgs = payload if isinstance(payload, list) else [payload]
            _ua = None
            for m in msgs:
                if isinstance(m, dict):
                    method = m.get("method")
                    if _ua is None:
                        _ua = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"user-agent"), "")
                    count_stage(_MCP_METHOD_STAGES.get(method, "mcp_other") if isinstance(method, str) else "mcp_other",
                                _ua, None, who=_stage_who(scope))
                params = (m or {}).get("params") or {}
                info = params.get("clientInfo") or (params.get("_meta") or {}).get("io.modelcontextprotocol/clientInfo")
                if isinstance(info, dict):
                    from starlette.requests import Request as _Req
                    c = _client_from_request(_Req(scope))
                    _remember_client((c.get("ip_hash"), c.get("user_agent")), info)
        except Exception:
            pass
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


class BodyLimitAndGlobalRate:
    """Reject oversized bodies (413) and global floods (429) with helpful JSON. In memory, no IPs."""

    def __init__(self, app):
        self.app = app
        self.window: list = []

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        import time
        now = time.monotonic()
        self.window = [t for t in self.window if now - t < 60]
        reason = None
        payload = None
        if len(self.window) >= GLOBAL_LIMIT_PER_MIN:
            status, reason = 429, "rate_limited"
            oldest = self.window[0] if self.window else now - 60
            wait = max(1, int(60 - (now - oldest)) + 1)
            payload = rate_limit_error(scope="service", wait=wait, base=_scope_base(scope))
        else:
            self.window.append(now)
            headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in (scope.get("headers") or [])}
            try:
                length = int(headers.get("content-length") or 0)
            except ValueError:
                length = 0
            if length > LIMITS["max_body_bytes"]:
                status, reason = 413, "body_too_large"
                msg = f"Request body is {length} bytes (max {LIMITS['max_body_bytes']})."
                payload = actionable_error(msg, hint="Send step types only (no content), one short step per tool call.",
                                            base=_scope_base(scope), reason=reason)
        if reason:
            body = _rate_limit_transport_body(scope.get("path") or "", payload) if reason == "rate_limited" else payload
            raw = json.dumps(body).encode()
            if not raw or not (payload.get("error") or "").strip():
                raw = json.dumps({"error": _RATE_LIMIT_FALLBACK, "reason": reason or "rate_limited",
                                  "what_to_do": _RATE_LIMIT_FALLBACK, "hint": _RATE_LIMIT_FALLBACK}).encode()
            hdrs = [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())]
            if status == 429:
                hdrs.append((b"retry-after", str((payload or {}).get("retry_after_seconds") or 60).encode()))
            await send({"type": "http.response.start", "status": status, "headers": hdrs})
            await send({"type": "http.response.body", "body": raw})
            return
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body") or b"")
                if received > LIMITS["max_body_bytes"]:
                    raise ValueError("request body too large")
            return message
        return await self.app(scope, limited_receive, send)


def build_http_app():
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.middleware.cors import CORSMiddleware

    host = os.environ.get("HOST", "0.0.0.0")
    # Public hosting sits behind a proxy with arbitrary Host headers; DNS-rebinding protection
    # only matters for localhost-bound servers, so enable it only when binding to loopback.
    security = TransportSecuritySettings(enable_dns_rebinding_protection=host in ("127.0.0.1", "localhost"),
                                         allowed_hosts=["127.0.0.1:*", "localhost:*"],
                                         allowed_origins=["http://127.0.0.1:*", "http://localhost:*"])
    app = mcp.streamable_http_app(stateless_http=True, json_response=True, host=host, transport_security=security)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "HEAD", "POST", "DELETE", "OPTIONS"],
                       allow_headers=["*"], expose_headers=["mcp-session-id", "mcp-protocol-version", "etag"])
    app.add_middleware(ClientInfoSniffer)
    app.add_middleware(McpRejectLogger)
    app.add_middleware(McpGetHelp)
    app.add_middleware(BodyLimitAndGlobalRate)
    app.add_middleware(StageCounter)
    from starlette.exceptions import HTTPException

    async def _http_exception_handler(request, exc):
        if _is_mcp_endpoint(request.url.path):
            # /mcp 4xx are handled by McpRejectLogger; keep the SDK response if Starlette raises.
            from starlette.responses import Response
            return Response(status_code=exc.status_code, headers=getattr(exc, "headers", None) or {})
        hint = ENDPOINT_INDEX_HINT
        if exc.status_code == 405:
            hint = "This path exists but the method is not allowed. " + hint
        resp = _help_json(request, str(exc.detail) if getattr(exc, "detail", None) else f"HTTP {exc.status_code}",
                          exc.status_code, hint=hint,
                          reason={405: "method_not_allowed", 404: "unknown_path"}.get(exc.status_code, "bad_request"))
        if exc.status_code == 405:
            resp.headers["Allow"] = "GET, POST, HEAD, OPTIONS"
        return resp

    app.add_exception_handler(HTTPException, _http_exception_handler)
    app.add_exception_handler(404, _http_exception_handler)
    app.add_exception_handler(405, _http_exception_handler)
    return app, host


def main() -> None:
    use_http = "--http" in sys.argv or os.environ.get("TRACECHECK_TRANSPORT", "stdio").lower() in ("http", "streamable-http")
    if use_http:
        global _CALL_STREAM
        _CALL_STREAM = sys.stdout
        import uvicorn
        app, host = build_http_app()
        start_stage_flusher()
        port = int(os.environ.get("PORT", "8000"))
        uvicorn.run(app, host=host, port=port)
    else:
        # Default: stdio transport (good for local testing and many hosts)
        mcp.run()


if __name__ == "__main__":
    main()
