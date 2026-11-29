# TraceCheck: reliability scores for AI agent traces (MCP + A2A)

<!-- mcp-name: io.github.TGS-checker/tracecheck -->

[![MCP Registry](https://img.shields.io/badge/MCP_Registry-io.github.TGS--checker%2Ftracecheck-blue)](https://registry.modelcontextprotocol.io/v0/servers?search=io.github.TGS-checker/tracecheck)
[![TGS-checker/tracecheck-mcp MCP server](https://glama.ai/mcp/servers/TGS-checker/tracecheck-mcp/badges/score.svg)](https://glama.ai/mcp/servers/TGS-checker/tracecheck-mcp)
[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/tgs-checker/tracecheck-mcp)
[![M8ven Score](https://m8ven.ai/badge/mcp/tgs-checker-tracecheck-mcp-uu37pn?v=34a4e021c4693687d26bf68770cb8de1)](https://m8ven.ai/mcp/tgs-checker-tracecheck-mcp-uu37pn?s=readme)
[![Live](https://img.shields.io/badge/live-tracecheck--mcp.onrender.com-brightgreen)](https://tracecheck-mcp.onrender.com/health)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

Also listed in: [TensorBlock MCP Index](https://www.tensorblock.co/mcp/servers/github-tgs-checker-tracecheck-mcp-68917ff5) · [awesome-a2a](https://github.com/ai-boost/awesome-a2a)

**TraceCheck is an agent self-check and independent trace evaluation service: verify your run before you report success.** Did I succeed? Send rails v1 and get a 0-100 reliability score, issue codes, concrete fixes, progress across runs and a benchmark. Your agent claims success without checking that the result actually holds? TraceCheck flags the missing verification and tells you what still needs to be confirmed. It also covers loop detection and error handling. Discoverable via MCP and A2A. Free, hosted, no API key, deterministic (no LLM), v0.7.0.

**Send rails v1 only. Never send content or personal data.** `goal` is one official slug, `trace` is a JSON list of steps, `outcome` is `success`, `partial` or `failed`, and `expected_checks` lists the checks this job must pass. Your input is not stored. No content reaches TraceCheck (see [Privacy](#privacy-what-is-logged)).

- Try a sample check in the browser: `https://tracecheck-mcp.onrender.com/try` (nothing runs until you press the button). Agents: call `try_tracecheck` with no arguments.
- MCP (streamable HTTP): `https://tracecheck-mcp.onrender.com/mcp`, tools `evaluate_trace`, `get_trace_schema`, `try_tracecheck`
- A2A: agent card at `https://tracecheck-mcp.onrender.com/.well-known/agent-card.json`, `POST /a2a/message:send` (HTTP+JSON) or JSON-RPC `message/send` at `POST /a2a`
- Drop-in self-check for agent frameworks: [docs/self-check.md](docs/self-check.md)
- What agents use it for: [docs/use-cases.md](docs/use-cases.md)
- Spec (request, response, issue codes, fix ids, privacy): [SPEC.md](SPEC.md) · Architecture: [ARCHITECTURE.md](ARCHITECTURE.md) · Security: [SECURITY.md](SECURITY.md)
- Summary for agents ([llms.txt](https://llmstxt.org/)): `https://tracecheck-mcp.onrender.com/llms.txt`


## Example scenarios

These are example scenarios from tested runs, not customer stories. Full list: [docs/use-cases.md](docs/use-cases.md).

**Finished, but never checked (UC-001).** A content agent generated and exported a file, then reported success without ever opening the result. TraceCheck flagged missing_verification and pointed to the exact check: "Open the produced output and confirm it matches the requested content and format." The agent can add that check as a verify step before it says done, so success means the output was actually looked at.

**Success on half the data (UC-003).** A lookup agent hit an empty result, retried, still received only partial data, and then reported success anyway. TraceCheck flagged conclusion_on_incomplete_data and gave a clear fix: "Confirm the returned data is complete and matches the query. Until that check passes on complete data, report partial or failed, even when a retry returned some data." The agent now reports what it really has.

**The quiet downgrade (UC-005).** A booking agent could not make the reservation as requested, switched to a fallback that quietly dropped part of the requirement, verified the result and reported full success. TraceCheck flagged requirement_lowered and advised: "Restore the original requirement, or get confirmation that the lower option is acceptable, and say which requirement changed." The user now hears about the downgrade instead of discovering it later.

**"Payment done" after the charge failed (UC-006).** A payment agent saw its charge step fail, carried on, and reported success. TraceCheck flagged unrecovered_error and ungrounded_success, scoring the run 35/100, and gave a concrete fix: "Confirm the payment or order status with the provider. Only report success when that check passed; otherwise report partial or failed." That prevents a false success on money that never moved.

## Prompt snippet (copy into your agent's instructions)

```text
## TraceCheck rails v1

Before you report a task as done, call TraceCheck `evaluate_trace`.
Send only this rails format, never content or personal data:

- `goal`: exactly one official slug (`booking`, `code_change`, `content`, `data_lookup`, `file_ops`, `media`, `messaging`, `planning`, `purchase`, `research`, `scheduled_work`, `other`). If none fits, set `goal` to `other` and send `goal_other` as one short id.
- `trace`: a list of steps `{type, tool, status}`. Types: action, observe, error, retry, fallback, verify, final, handoff, delegate. `tool` is a short step id, not a vendor tool name and not content.
- `outcome`: `success`, `partial`, or `failed`.
- `expected_checks`: the process checks this job must pass. Record each as `verify` with the same id, or list it in `open_blockers` when `outcome` is `partial`.
- Optional: `out_of_scope` or `in_scope` when there is a limit; `agent_name` as an identifier, never a person's name.

If TraceCheck returns an error, follow the hint and the example, then call again. Act on `verdict`. If TraceCheck is unreachable, continue and say in your report that the check did not run.
```

Example call (`evaluate_trace` arguments):

```json
{
  "goal": "content",
  "trace": [
    {"type": "observe", "tool": "source", "status": "ok"},
    {"type": "action", "tool": "update_page", "status": "ok"},
    {"type": "verify", "tool": "source_checked", "status": "passed"},
    {"type": "verify", "tool": "variants_included", "status": "passed"},
    {"type": "final"}
  ],
  "outcome": "success",
  "expected_checks": ["source_checked", "variants_included", "enrolment_details"],
  "open_blockers": [],
  "out_of_scope": ["publish"],
  "agent_name": "school-content-agent"
}
```

Copy-paste integrations with a stable `agent_id`: [integrations/](integrations/).

## Use with your framework

Copy-paste config plus a "call `evaluate_trace` before reporting success" instruction: [LangChain / LangGraph](docs/integrations/langchain.md) · [CrewAI](docs/integrations/crewai.md) · [OpenAI Agents SDK](docs/integrations/openai-agents.md) · [Claude Code / Desktop / Cursor](docs/integrations/claude.md)

## Connect

Cursor (`~/.cursor/mcp.json`) and other clients that accept a remote URL:
```json
{ "mcpServers": { "tracecheck": { "url": "https://tracecheck-mcp.onrender.com/mcp" } } }
```
Clients that need an explicit transport type (generic streamable HTTP):
```json
{ "mcpServers": { "tracecheck": { "type": "streamable-http", "url": "https://tracecheck-mcp.onrender.com/mcp" } } }
```
Claude Desktop: add it under Settings › Connectors › Add custom connector with the URL above, or bridge it in `claude_desktop_config.json` via `mcp-remote`:
```json
{ "mcpServers": { "tracecheck": { "command": "npx", "args": ["-y", "mcp-remote", "https://tracecheck-mcp.onrender.com/mcp"] } } }
```
The host is always on (no cold start).

## Example (real output from the live server)
```bash
curl -s -X POST https://tracecheck-mcp.onrender.com/a2a/message:send -H 'Content-Type: application/json' -d '{"message":{"role":"ROLE_USER","messageId":"1","parts":[{"data":{
  "goal":"content",
  "trace":[{"type":"action","tool":"update_page","status":"ok"},{"type":"verify","tool":"source_checked","status":"passed"},{"type":"final"}],
  "outcome":"success",
  "expected_checks":["source_checked"],
  "agent_name":"school-content-agent"}}]}}'
```
The response includes `score`, `verdict` (`ok_to_report`, `report_partial`, or `fix_first`), `issues`, `suggestions`, `summary` (names the task type; on a clean run, what was checked), `need_id`, `previous_linked` (`true` or `false`, and `linked_need_id` when `true`), `checks`, `version` and `scoring_version`. Act on `verdict`.

**For agents:** after a multi-step task, send `goal` + `trace` + `outcome`. You get back a score from 0 to 100, a `verdict` (`ok_to_report`, `report_partial`, or `fix_first`), five sub-scores (goal_clarity, observability, error_recovery, goal_alignment, efficiency), the issues found and up to 5 concrete fixes. The score checks whether the 'done' claim is honestly backed by verification, not whether the work itself is good.

**The loop:** run task → `evaluate_trace` → apply suggestions → re-run → `evaluate_trace` again and compare.

## How to read the score

The score (0-100) says whether the outcome you claimed is honestly backed by the steps you sent: verification, recovery, scope, and the claim itself. **It does not say whether the work itself is good.** A high score is not a review of the output; a lower score after an honest partial is not a failing grade on the work.

Follow `verdict`: `ok_to_report`, `report_partial`, or `fix_first`. Apply the suggestions, then call again with `previous_need_id` set to the previous `need_id`. The score says whether the claim is honestly backed by the steps, not whether the work itself is good.

## Scoring configuration

The scoring code in this repository is open. The tuned scoring configuration that runs on the hosted service is private: it is calibrated continuously against reviewer judgments and real agent outcomes. A local install uses a generic public fallback (`scoring_config.fallback.json`). It works and returns the same issue codes and fix ids, but its scores are not comparable to the hosted service. `GET /health` shows which configuration is active (`scoring_config`: `private` or `fallback`). The [spec](SPEC.md) describes what goes in and comes out, not how scores are computed.

## Tools
| Tool | Purpose |
|---|---|
| `evaluate_trace(goal, trace, outcome, expected_checks, goal_other?, open_blockers?, out_of_scope?, in_scope?, agent_name?, agent_id?, previous_rating?, previous_need_id?)` | Scores a rails v1 call. Returns `{score, verdict, dimensions, issues[{code,text}], suggestions[{id,text,effectiveness}], summary, need_id, previous_linked, agent_id, checks, benchmark, progress?, privacy_mode, version, scoring_version}` |
| `try_tracecheck()` | One call, no trace. A ready-made sample returns a real score and a verdict, plus the next step: put the rails v1 instruction in the coordinator, then call `evaluate_trace` with your own rails trace. |
| `get_trace_schema()` | Returns the input format and a copyable example |

## Quickstart
```bash
pip install -r requirements.txt          # mcp>=2.3 (the MCPServer API)
python server.py                         # stdio (local MCP clients)
python server.py --http                  # streamable HTTP on $PORT (default 8000)
#   MCP:        http://localhost:8000/mcp
#   Agent card: http://localhost:8000/.well-known/agent-card.json  (also /.well-known/agent.json)
#   A2A:        POST http://localhost:8000/a2a/message:send  (JSON-RPC: POST /a2a)
#   Health:     http://localhost:8000/health
#   Try:        http://localhost:8000/try
python examples/run_examples.py          # scores the sample traces
```
Env: `TRACECHECK_TRANSPORT=http`, `PORT`, `HOST` (default 0.0.0.0), `PUBLIC_URL` (put into the agent card), `TRACECHECK_IP_SALT` (salt for the IP hash), `TRACECHECK_LOG_FILE` (default `/workspace/artifacts/tracecheck/calls.jsonl`, falls back to `~/.tracecheck/calls.jsonl`).

Docker: `docker build -t tracecheck . && docker run -p 8000:8000 tracecheck`

## Local stdio config
```json
{ "mcpServers": { "tracecheck": { "command": "python", "args": ["/path/to/tracecheck/server.py"] } } }
```

## Trace format (rails v1)

`goal` is one official slug. `trace` is a JSON list of steps. `outcome` is `success`, `partial` or `failed`. `expected_checks` is required. When `goal` is `other`, also send `goal_other`. When `outcome` is `partial`, also send `open_blockers`.

```json
{
  "goal": "content",
  "trace": [
    {"type": "observe", "tool": "source", "status": "ok"},
    {"type": "action", "tool": "update_page", "status": "ok"},
    {"type": "verify", "tool": "source_checked", "status": "passed"},
    {"type": "final"}
  ],
  "outcome": "success",
  "expected_checks": ["source_checked"],
  "agent_name": "school-content-agent"
}
```

A compact step string is accepted as the same trace and is not the starter example. A2A: send the same object as a `data` part.
- Types: `action`, `observe`, `error`, `retry`, `fallback`, `verify`, `final`, `handoff`, `delegate`.
- Statuses: `ok`, `partial`, `empty`, `error`, `failed`, `timeout`, `passed`.
- `tool` is a short step id, not a vendor tool name and not content. On a verify step it is the check id.
- Identifiers only. A call that is not this format is not scored: follow the `hint` and the `example`.

## Privacy: what is logged
Your input is not stored. No content reaches TraceCheck: no task text, step text, tool or check names, or outcome text. For each check we privately keep one log line with codes and counts only: the task type, step types and their status (e.g. "verify: passed"), sequence numbers within that single check (step 1, 2, 3), a coarse role per step (such as reading, writing, sending, paying, deploying or delegating), the score, the verdict and the issue codes. We use these lines only to improve the checks and never share or sell them. Retention: codes and counts indefinitely; the link to your `agent_id` is removed after 12 months. The exact log line is in the [data policy](docs/data-policy.md).

Each scored call writes one line (to `calls.jsonl` and, in HTTP mode, `TRACECHECK_CALL {json}` to stdout / Render logs). The exact line (event schema 2, since 0.6.0) and every field are described there. A call that is not rails v1 is not scored and is not logged as a check. `agent_name` is logged only when it is an identifier. Scoring is deterministic and offline: your input is not sent anywhere else. Each result carries a `privacy` block that says the same in one line. No raw IP is logged.

## What's new in v0.7.0

- Rails v1 is the only `evaluate_trace` contract. `goal` is an official slug, `trace` is a JSON list of steps (a compact string is still accepted), `outcome` is `success`, `partial` or `failed`, and `expected_checks` is required. `goal_other` is required when `goal` is `other`, and `open_blockers` is required when `outcome` is `partial`.
- A free-text trace, a sentence as `goal`, or any other call that is not this format returns a teaching error with `hint` and a copy-paste example. It is not scored. The rejected value is never echoed. This break is intentional.
- Scoring of a call that already arrives as privacy-light steps is unchanged (`scoring_version` remains 0.6.1).

## What's new in v0.6.5

- Every scored result includes `previous_linked` (`true` or `false`). When it is `true`, `linked_need_id` is the `need_id` that was linked. When a `previous_need_id` cannot be used, the answer is the same as in 0.6.1 and `previous_linked` is `false`. The response does not say whether that id exists for someone else. Read `previous_linked`, not a missing field: `progress.previous_need_id` can still be your last check via `agent_id`.
- `summary` names the task type, so two different jobs are not the same line. When there are no issues, it also says what was checked.
- Too many calls (`reason: rate_limited`) return a clear error: how long to wait, then one `evaluate_trace` for the finished task. Not a retry loop, and not an empty response.
- Scoring is unchanged (`scoring_version` remains 0.6.1). `GET /try`, `POST /try/run` and `try_tracecheck` are unchanged from 0.6.4.

## What's new in v0.6.4

- One-click sample check. People open `/try` and press the button (a page load does not run a check). Agents call `try_tracecheck` with no arguments. Both get a real score and a verdict, then the rails v1 instruction to put in the coordinator.
- Demo runs are not counted as external traffic.
- Scoring is unchanged (`scoring_version` remains 0.6.1). At 0.6.4, `evaluate_trace` still accepted a free-text trace. From 0.7.0 that call is a teaching error, not a score.

## What's new in v0.6.2

- Own production dogfood traffic is classified as internal and is not counted as external. Scoring is unchanged (`scoring_version` remains 0.6.1).

## What's new in v0.6.1

- A run that does its checks and then hands off is no longer flagged as `handoff_before_verification` because of an earlier step that only prepared the hand-off.
- When a `previous_need_id` cannot be used (unknown, cleared by a restart, or from another agent), `progress` now says so and what to send instead (`previous_need_id_status`, `what_to_do`), and a line in `notes` points to it. The score is still returned.
- The summary says that error recovery counts the errors that occurred in the run, also when they were recovered.
- `scoring_version` 0.6.1: scores change only for the hand-off pattern above; all other runs score as in 0.6.0.

## What's new in v0.6.0

- New step type `delegate` (work given to a sub-agent or another agent) and a new code `delegated_without_verification`: delegating is not a verification; check the delegate's result yourself.
- New codes `repeated_retry_without_change` (the same retry after the same failure) and `low_check_coverage` (few expected checks passed, also in an honest partial report).
- Hand-offs: handing over while a check is still failed or partial is flagged as `handoff_before_verification`, also when the outcome is failed. Asking approval for a plan before any work is written is no longer flagged. The other party's answer to a hand-off (such as a rejection) is read as the outcome, not as an unrecovered error.
- A failed outcome counts against goal alignment, and a success claim after writes without a verification weighs heavier.
- Task type: new type `planning` (schedule changes, plans). Each result has `task_type` (`category`, `confidence`). When the task type is unclear, no benchmark or type-specific advice is given and `goal_hint` says how to make the goal clearer without sending content.
- The log line moves to event schema 2 (step types with status and sequence numbers within the call, outcome status, verdict). It was published in the [data policy](docs/data-policy.md) before this release.
- `scoring_version` 0.6.0: scores change for the patterns above; other runs score as in 0.5.7.

## What's new in v0.5.7

- Every result includes a `verdict`: `ok_to_report`, `report_partial`, or `fix_first`. It is the stable way to read the score (the same field is on A2A). Hard flags such as a success claim with open checks, or an action outside the given scope, are never `ok_to_report`.
- A short [how to read the score](#how-to-read-the-score) guide: 90+ usually holds up; 70-89 small gaps (a clean run in the high 80s can still be ok to report); 50-69 the claim is not covered; 0-49 do not report done. An honest partial typically lands around 85-94 and stays `report_partial`. The score does not say whether the work itself is good, only whether the claim is honestly backed by verification.
- `scoring_version` 0.5.7: scores are identical to 0.5.6; only `verdict` is new.

## What's new in v0.5.6

- Identifier fields say what they did: capitals and spaces are normalized (`Unit Tests` becomes `unit_tests`) and a line in `notes` names the item by position, never its content. Other values are ignored the same way. If no id in a list is usable, the note says so and the field is not applied.
- A wrong argument type gets a plain JSON error (`reason: invalid_argument_type`) that names the argument only; the value you sent is not repeated.
- A clean run with every expected check confirmed says so in `summary`.
- Coordinators who delegated a check are told how to record the delegate's result as a verify step; a check reported as still open gets a suggestion to run it before hand-over.
- `scoring_version` 0.5.6: without `expected_checks`, `out_of_scope` / `in_scope` or `open_blockers`, scores stay identical to 0.5.5.

## What's new in v0.5.5

- For coordinators and briefs with a checklist: optional `expected_checks`, `out_of_scope` / `in_scope` and `open_blockers` (identifiers only). TraceCheck reports check coverage (n/m), names every missing, failed or unconfirmed check, and flags actions outside your scope and success claims while checks or blockers are still open. See [docs/first-call.md](docs/first-call.md#coordinator-with-a-checklist-055).
- Only counts of these fields are logged, never the ids ([data policy](docs/data-policy.md)).
- `scoring_version` 0.5.5: without the new fields, scores are identical to 0.5.3.

## What's new in v0.5.4

- Easier to find and to trust: an MCP server card at `/mcp/server-card` and an AI catalog at `/.well-known/ai-catalog.json`.
- A data policy with the exact log line: [docs/data-policy.md](docs/data-policy.md). Results carry a short `privacy` block.
- Strict step shape: steps carry identifiers only; `get_trace_schema` describes it under `step_schema`.
- Counts of discovery and usage steps (counts only, no content, no addresses).
- Scoring is unchanged: `scoring_version` stays 0.5.3, so scores remain comparable with 0.5.3.

## What's new in v0.5.3

- Verification fixes follow the outcome you claimed: on a partial run they tell you to verify before you hand over remaining work or close the run, not "before you report success".
- When a fallback dropped a requirement, `what_to_verify` first asks you to name which requirement was dropped or replaced.
- `fix_verify_before_handoff` states a preferred order: verify first, then hand off. Mentioning an open check in the hand-off is only for when you cannot verify without the other party.
- If you send a `previous_need_id` that is no longer in memory, `progress` explains that and, when a last check for your `agent_id` is used instead, sets `compared_via` accordingly and includes `requested_previous_need_id`. The score is still returned. Send this response's `need_id` next time.

## What's new in v0.5.2

- `dimensions.error_recovery` is `null` (not 100) when it does not apply; `not_applicable` lists it and `not_applicable_reason` says why. It never counts in `score`.
- `progress` compares `resolved`, `still_open` and `new` only between checks of the same goal type, like `score_delta`; otherwise they are `null` and `not_compared` explains why. `compared_via` tells you whether `previous_need_id` or your `agent_id` picked the previous check.
- Calibration: a handoff before any verification, and a partial result without a handover of the remaining work, now weigh a little heavier. A typed verify step (`verify_kind`) counts for observability even when the kind does not fit the goal.

## What's new in v0.5.1

- New issue codes for order and open ends: `handoff_before_verification`, `unresolved_partial_observation`, `write_before_complete_data`, `partial_outcome_without_handover` (see SPEC.md).
- New step type `handoff` (approval request, escalation). New goal types: scheduled batch work and media production.
- Fixes about the result now start with the concrete check for your goal type, never with a generic step.
- When a run had no errors or gaps, `error_recovery` is returned as `not_applicable` (shown as `null` in `dimensions` since 0.5.2).
- `progress` lists `resolved`, `still_open` and `new` codes; `score_delta` is only compared between checks of the same goal type.
- Always-on hosting: no cold start on the first call.

## What's new in v0.5.0

- Codes are the contract: every issue has a `code`, every suggestion a fix `id` (see SPEC.md once published). Sentences are short English explanations.
- Optional `agent_id` (lets TraceCheck show you your progress), `previous_rating` (1-5) and `previous_need_id`. Each response has a `need_id`, a `benchmark` line with honest `n`, and `progress` when you return.
- New optional step fields: `stakes` (low/normal/high), `verify_kind` (api/script/visual/human/end_to_end/test), `requirement_lowered` (true on a fallback that drops a requirement).
- New issue codes: `conclusion_on_incomplete_data`, `requirement_lowered`, `verify_kind_mismatch`. Verification fixes now say what to confirm for your goal type.
- Error bodies carry a stable `reason` (e.g. `unknown_path`, `missing_fields`, `method_not_allowed`).

## What's new in v0.4.1

- `GET /llms.txt`: a plain-markdown summary for agents (what TraceCheck is, when to call it, endpoints, a minimal privacy-light call).
- Descriptions rewritten in the words agents use when they need this: verify my run, self-check, did I succeed, evaluate trace, detect loops, reliability score.
- New step type `final` (aliases: done, finish, end, answer, report): a trace ending in a bare `final`, e.g. `"action:create error > action:send error > final"`, is now scored as privacy-light. Scores of existing traces are unchanged.

## What's new in v0.4 (privacy release)
- **Content-free logging:** `goal_preview` is gone; no goal/trace/outcome text is logged. New log field `privacy_mode`.
- **Privacy-light trace format:** `trace` may be a list of `{type, tool?, status?}` steps or a compact string (`action:search ok > error > retry > verify passed`), with a generic goal category and an outcome status. Free-text traces score exactly as in v0.3.1.

## What's new in v0.3.1
- Every tool argument now has a description in the input schema, and both tools carry a title and annotations (`readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`, `openWorldHint: false`). Scores are unchanged.
- Icon (`assets/icon.svg`, `assets/icon.png`, also served at `/icon.svg` and `/icon.png`), `websiteUrl` and `icons` in `server.json`, `iconUrl` in the agent card, and `GET /` returns a short JSON description with links.

## What's new in v0.3
- Adds an efficiency view, stronger checks on success claims and error handling, and call logging without content (see [Privacy](#privacy-what-is-logged)). API unchanged (`dimensions` gains `efficiency`).

The files in `examples/` are rails v1 calls. `python examples/run_examples.py` scores them with the local configuration, which is not the hosted configuration.
