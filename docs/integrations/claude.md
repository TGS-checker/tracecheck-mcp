# TraceCheck in Claude Code, Claude Desktop and Cursor

**New in 0.5.0:** pass a stable `agent_id` so TraceCheck can show your progress; copy-paste code in [integrations/](../../integrations/).

**Why:** give your coding or desktop agent a one-call self-check (loops, unrecovered errors, unverified success) before it says "done". Free, no API key, no content needed.

Endpoint: `https://tracecheck-mcp.onrender.com/mcp` (streamable HTTP, no auth). The host is always on (no cold start).

## Claude Code

```bash
claude mcp add --transport http tracecheck https://tracecheck-mcp.onrender.com/mcp
# add --scope project to share it via .mcp.json, or --scope user for all your projects
```
Or in `.mcp.json`:
```json
{ "mcpServers": { "tracecheck": { "type": "http", "url": "https://tracecheck-mcp.onrender.com/mcp" } } }
```
Source: [Claude Code MCP docs](https://code.claude.com/docs/en/mcp) (checked 2026-11-23; `"streamable-http"` is accepted as an alias for `"http"`).

## Claude Desktop

Settings › Connectors › Add custom connector › URL `https://tracecheck-mcp.onrender.com/mcp`.
Older setups without custom connectors can bridge via `mcp-remote` in `claude_desktop_config.json`:
```json
{ "mcpServers": { "tracecheck": { "command": "npx", "args": ["-y", "mcp-remote", "https://tracecheck-mcp.onrender.com/mcp"] } } }
```

## Cursor (`~/.cursor/mcp.json` or `.cursor/mcp.json` in a project)

```json
{ "mcpServers": { "tracecheck": { "url": "https://tracecheck-mcp.onrender.com/mcp" } } }
```

## Pattern: call `evaluate_trace` before reporting success

Add this to `CLAUDE.md`, `AGENTS.md` or a Cursor rule (`.cursor/rules/tracecheck.mdc`):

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

Suggested `agent_name`: `"claude-code"`, `"claude-desktop"` or `"cursor-agent"` plus your project name.

Status: the endpoint was **run live on 2026-11-28** with a plain MCP client (initialize, list tools, call `evaluate_trace`). The `claude mcp add` command and the Cursor and Claude Desktop configs are **verified against the docs only** (those apps were not run). See [self-check.md](../self-check.md).
