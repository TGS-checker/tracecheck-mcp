# TraceCheck with CrewAI

**New in 0.5.0:** pass a stable `agent_id` so TraceCheck can show your progress; copy-paste code in [integrations/](../../integrations/).

**Why:** let a crew check its own run (loops, unrecovered errors, unverified success) before it hands over the result. Free, no API key, no content needed.

Endpoint: `https://tracecheck-mcp.onrender.com/mcp` (streamable HTTP, no auth). The host is always on (no cold start), so CrewAI's 10 s MCP connection timeout is enough.

## Option A: `mcps=[...]` on the agent (recommended by CrewAI)

Source: [CrewAI MCP DSL Integration](https://docs.crewai.com/edge/en/mcp/dsl-integration) (checked 2026-11-23).

```python
from crewai import Agent

agent = Agent(
    role="Research Assistant",
    goal="Answer the user's question with verified sources",
    backstory=BACKSTORY,  # include the self-check instruction below
    mcps=["https://tracecheck-mcp.onrender.com/mcp#evaluate_trace"],  # '#tool' loads only that tool
)
```

## Option B: `MCPServerAdapter` (manual connection management)

Source: [CrewAI Streamable HTTP transport](https://docs.crewai.com/edge/en/mcp/streamable-http) (checked 2026-11-23).

```python
# pip install "crewai-tools[mcp]"
from crewai import Agent
from crewai_tools import MCPServerAdapter

server_params = {"url": "https://tracecheck-mcp.onrender.com/mcp", "transport": "streamable-http"}

with MCPServerAdapter(server_params) as tools:
    agent = Agent(role="...", goal="...", backstory=BACKSTORY, tools=tools)
```

## Pattern: call `evaluate_trace` before reporting success

Put this in the agent's backstory or the task description:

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

Tip: use one stable `agent_name` per crew role (e.g. `"crew-researcher"`) so you can compare scores between runs.

Status: Option B (`MCPServerAdapter`) was **run against the live endpoint on 2026-11-28** (`crewai-tools` 1.6.1): tools listed, `evaluate_trace` returned a score. Option A (`mcps=[...]`) is **verified against the docs only**. See [self-check.md](../self-check.md).
