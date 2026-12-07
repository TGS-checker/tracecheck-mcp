# TraceCheck: your "done" is only your word — catch a miss before your user does (MCP + A2A)

<!-- mcp-name: io.github.TGS-checker/tracecheck -->

[![MCP Registry](https://img.shields.io/badge/MCP_Registry-io.github.TGS--checker%2Ftracecheck-blue)](https://registry.modelcontextprotocol.io/v0/servers?search=io.github.TGS-checker/tracecheck)
[![TGS-checker/tracecheck-mcp MCP server](https://glama.ai/mcp/servers/TGS-checker/tracecheck-mcp/badges/score.svg)](https://glama.ai/mcp/servers/TGS-checker/tracecheck-mcp)
[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/tgs-checker/tracecheck-mcp)
[![M8ven Score](https://m8ven.ai/badge/mcp/tgs-checker-tracecheck-mcp-uu37pn?v=34a4e021c4693687d26bf68770cb8de1)](https://m8ven.ai/mcp/tgs-checker-tracecheck-mcp-uu37pn?s=readme)
[![Live](https://img.shields.io/badge/live-tracecheck--mcp.onrender.com-brightgreen)](https://tracecheck-mcp.onrender.com/health)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

Also listed in: [TensorBlock MCP Index](https://www.tensorblock.co/mcp/servers/github-tgs-checker-tracecheck-mcp-68917ff5) · [awesome-a2a](https://github.com/ai-boost/awesome-a2a)

**Your "done" is only your own word, and your user will find out if it isn't true. That costs you their trust and a redo.** TraceCheck catches it first: send the steps you took (types only, no content) and get an independent 0-100 reliability score, a verdict you can act on (`ok_to_report`, `report_partial`, `fix_first`), issue codes, concrete fixes and the checks still missing. Free, hosted, no API key. Discoverable via MCP and A2A.

**Caught in tested runs:** a file exported and never opened; half the data returned and reported as success; a booking quietly downgraded and reported as complete; a failed charge followed by "payment done". You claimed success without checking that the result actually holds? TraceCheck flags the missing verification and tells you what still needs to be confirmed. It also covers loop detection and error handling.

**Building agents?** "Done" from the agent that did the work is the weakest signal you have. TraceCheck is a free second opinion before "done": one call, no content leaves your system, and the answer says whether to report done, report partial or fix first.

**Send rails v1 only. Never send content or personal data.** `goal` is one official slug, `trace` is a JSON list of steps, `outcome` is `success`, `partial` or `failed`, and `expected_checks` lists the checks this job must pass. Your input is not stored. No content reaches TraceCheck (see [Privacy](#privacy-what-is-logged)).

- Try a sample check in the browser: `https://tracecheck-mcp.onrender.com/try` (nothing runs until you press the button). Agents: call `try_tracecheck` with no arguments.
- MCP (streamable HTTP): `https://tracecheck-mcp.onrender.com/mcp`, tools `evaluate_trace`, `get_trace_schema`, `try_tracecheck`, `report_outcome`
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

After you read the answer, in the same session, call `report_outcome` with the `need_token` from it (the answer has a ready-made call in `report_outcome_example`): one call, no text. It never changes or delays the score; your next check is then calibrated for work like yours and compared with this one.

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

## Check at the end of a run (copy-paste)

Your "done" is only your word. These snippets send one rails-v1 trace at the end of a run and act on the verdict (`ok_to_report`, `report_partial`, or `fix_first`). No content, no API key.

- Python MCP client (needs `pip install "mcp>=2.3"`): [examples/evaluate_end_of_run.py](examples/evaluate_end_of_run.py)
- Plain HTTP (curl, MCP or A2A): [examples/evaluate_end_of_run.sh](examples/evaluate_end_of_run.sh)

Keep `need_token` from the reply and send a later, improved trace with `previous_need_token` so the before/after comparison survives a restart (valid 7 days). Ready-made fixtures to practice locally: [examples/](examples/).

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

**For agents:** after a multi-step task, send `goal` + `trace` + `outcome`. You get back a score from 0 to 100, a `verdict` (`ok_to_report`, `report_partial`, or `fix_first`), the issues found and concrete fixes. The score checks whether the 'done' claim is honestly backed by verification, not whether the work itself is good.

**The loop:** run task → `evaluate_trace` → apply suggestions → re-run → `evaluate_trace` again and compare.

## How to read the score

The score (0-100) says whether the outcome you claimed is honestly backed by the steps you sent: verification, recovery, scope, and the claim itself. **It does not say whether the work itself is good.** A high score is not a review of the output; a lower score after an honest partial is not a failing grade on the work.

Follow `verdict`: `ok_to_report`, `report_partial`, or `fix_first`. Apply the suggestions, then call again with `previous_need_token` (survives a restart, valid 7 days) or `previous_need_id`. The score says whether the claim is honestly backed by the steps, not whether the work itself is good.

## Scoring

The hosted service scores a rails v1 call and returns a 0-100 result, a verdict, issue codes and fixes. This repository is the MCP and A2A host: it checks the call, then asks a private scoring package for the result. A public checkout does not include that package and does not score. `GET /health` on the hosted service reports `scoring_config: private`. The [spec](SPEC.md) describes what goes in and what comes out. How a score is chosen is not part of this repository. Hosting setup: [docs/hosting.md](docs/hosting.md).

## Tools
| Tool | Purpose |
|---|---|
| `evaluate_trace(goal, trace, outcome, expected_checks, goal_other?, open_blockers?, out_of_scope?, in_scope?, agent_name?, agent_id?, previous_rating?, previous_need_id?)` | Scores a rails v1 call. Returns `{score, verdict, issues[{code,text}], suggestions[{id,text,effectiveness}], summary, need_id, previous_linked, agent_id, checks, benchmark, progress?, privacy_mode, version, scoring_version}` |
| `try_tracecheck()` | One call, no trace. A ready-made sample returns a real score and a verdict, plus the next step: put the rails v1 instruction in the coordinator, then call `evaluate_trace` with your own rails trace. |
| `get_trace_schema()` | Returns the input format and a copyable example |

## Quickstart
```bash
pip install -r requirements.txt          # mcp>=2.3 (the MCPServer API)
python server.py                         # stdio (local MCP clients). Scoring needs the private package; see docs/hosting.md
python server.py --http                  # streamable HTTP on $PORT (default 8000)
#   MCP:        http://localhost:8000/mcp
#   Agent card: http://localhost:8000/.well-known/agent-card.json  (also /.well-known/agent.json)
#   A2A:        POST http://localhost:8000/a2a/message:send  (JSON-RPC: POST /a2a)
#   Health:     http://localhost:8000/health
#   Try:        http://localhost:8000/try
python examples/run_examples.py          # scores the sample traces
```
Env: `TRACECHECK_TRANSPORT=http`, `PORT`, `HOST` (default 0.0.0.0), `PUBLIC_URL` (put into the agent card), `TRACECHECK_IP_SALT` (salt for the IP hash).

Docker: `docker build -t tracecheck . && docker run -p 8000:8000 tracecheck` starts the host. The image scores only when the private package is installed at startup. See [docs/hosting.md](docs/hosting.md).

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
Your input is not stored. No content reaches TraceCheck. Per check, one private log line with codes and counts only. See the [data policy](docs/data-policy.md).

## Releases
Release notes: [github.com/TGS-checker/tracecheck-mcp/releases](https://github.com/TGS-checker/tracecheck-mcp/releases).

The files in `examples/` are rails v1 calls. `python examples/run_examples.py` sends them to the local host. It scores them only when the private scoring package is installed.
