# TraceCheck with the OpenAI Agents SDK

**New in 0.5.0:** pass a stable `agent_id` so TraceCheck can show your progress; copy-paste code in [integrations/](../../integrations/).

**Why:** your agent self-checks its run (loops, unrecovered errors, unverified success) before its final answer. Free, no API key, no content needed.

Endpoint: `https://tracecheck-mcp.onrender.com/mcp` (streamable HTTP, no auth). The host is always on (no cold start).

Source for both options: [OpenAI Agents SDK, MCP](https://openai.github.io/openai-agents-python/mcp/) (checked 2026-11-23).

## Option A: `HostedMCPTool` (OpenAI's Responses API calls TraceCheck for you)

```python
# pip install openai-agents
from agents import Agent, HostedMCPTool, Runner

agent = Agent(
    name="Assistant",
    instructions=INSTRUCTIONS,  # include the self-check instruction below
    tools=[HostedMCPTool(tool_config={
        "type": "mcp",
        "server_label": "tracecheck",
        "server_url": "https://tracecheck-mcp.onrender.com/mcp",
        "require_approval": "never",          # read-only tool: safe without approval
        "allowed_tools": ["evaluate_trace"],
    })],
)
result = await Runner.run(agent, task)
```

## Option B: `MCPServerStreamableHttp` (your process calls TraceCheck)

```python
from agents import Agent, Runner
from agents.mcp import MCPServerStreamableHttp

async with MCPServerStreamableHttp(
    name="tracecheck",
    params={"url": "https://tracecheck-mcp.onrender.com/mcp", "timeout": 30},
    cache_tools_list=True,
    max_retry_attempts=2,
) as tracecheck:
    agent = Agent(name="Assistant", instructions=INSTRUCTIONS, mcp_servers=[tracecheck])
    result = await Runner.run(agent, task)
```

## Pattern: call `evaluate_trace` before reporting success

Add this to `INSTRUCTIONS`:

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

Tip: set one stable `agent_name` per agent (e.g. `"support-agent"`) so you can compare scores between runs.

Status: Option B (`MCPServerStreamableHttp`) was **run against the live endpoint on 2026-11-28** (`openai-agents` 0.26.0): tools listed, `evaluate_trace` returned a score (called directly, without an LLM). Option A (`HostedMCPTool`) is **verified against the docs only**. See [self-check.md](../self-check.md).
