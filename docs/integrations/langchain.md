# TraceCheck with LangChain / LangGraph

**New in 0.5.0:** pass a stable `agent_id` so TraceCheck can show your progress; copy-paste code in [integrations/](../../integrations/).

**Why:** your agent gets a 0-100 self-check (loops, unrecovered errors, unverified success) before it tells the user "done". Free, no API key, no content needed.

Endpoint: `https://tracecheck-mcp.onrender.com/mcp` (streamable HTTP, no auth). The host is always on (no cold start).

## Option A: built-in `langchain.mcp` (current, beta, `langchain[mcp]>=1.4.0`)

LangChain now ships MCP support in `langchain.mcp`; `MCPAdapter` replaces `MultiServerMCPClient` and infers the transport from the URL.
Source: [Migrate from langchain-mcp-adapters](https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters) (checked 2026-11-23).

```python
# pip install "langchain[mcp]"
from langchain.mcp import MCPAdapter
from langchain.agents import create_agent

config = {"mcpServers": {"tracecheck": {"url": "https://tracecheck-mcp.onrender.com/mcp"}}}

async with MCPAdapter(config) as adapter:
    tools = await adapter.list_tools()          # evaluate_trace + get_trace_schema (names may get a "tracecheck_" prefix)
    agent = create_agent("openai:gpt-5", tools=tools + my_tools, system_prompt=SYSTEM_PROMPT)
    result = await agent.ainvoke({"messages": [{"role": "user", "content": task}]})
```

## Option B: `langchain-mcp-adapters` (`MultiServerMCPClient`, still common in existing projects)

```python
# pip install langchain-mcp-adapters
from langchain_mcp_adapters.client import MultiServerMCPClient

client = MultiServerMCPClient({
    "tracecheck": {"transport": "streamable_http", "url": "https://tracecheck-mcp.onrender.com/mcp"},
})
tools = await client.get_tools()
```
Source: [langchain-mcp-adapters README](https://github.com/langchain-ai/langchain-mcp-adapters) (newer releases also accept `"transport": "http"`).

## Pattern: call `evaluate_trace` before reporting success

Add this to your system prompt (`SYSTEM_PROMPT` above):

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

Want it deterministic instead of prompt-driven? Call the tool yourself after the run (no LLM involved):

```python
check = next(t for t in tools if t.name.endswith("evaluate_trace"))
report = await check.ainvoke({
    "goal": "data_lookup",
    "trace": [
        {"type": "action", "tool": "search", "status": "ok"},
        {"type": "action", "tool": "fetch", "status": "error"},
        {"type": "retry", "tool": "fetch", "status": "ok"},
        {"type": "verify", "tool": "source_checked", "status": "passed"},
        {"type": "final"},
    ],
    "outcome": "success",
    "expected_checks": ["source_checked"],
    "agent_name": "my-langgraph-agent",
})
```

## LangGraph: a self-check node without an LLM

```python
# pip install langchain-mcp-adapters langgraph
import json
from typing import TypedDict
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.graph import StateGraph, END

class State(TypedDict):
    steps: list     # rails steps, e.g. [{"type": "action", "tool": "search", "status": "ok"}]
    report: dict

client = MultiServerMCPClient({"tracecheck": {"transport": "streamable_http", "url": "https://tracecheck-mcp.onrender.com/mcp"}})
tools = await client.get_tools()
check = next(t for t in tools if t.name.endswith("evaluate_trace"))

async def self_check(state: State):
    raw = await check.ainvoke({"goal": "data_lookup", "trace": state["steps"], "outcome": "success",
                              "expected_checks": ["source_checked"], "agent_name": "my-langgraph-agent"})
    if isinstance(raw, list):
        raw = raw[0]["text"] if isinstance(raw[0], dict) else raw[0]
    return {"report": json.loads(raw)}

g = StateGraph(State)
g.add_node("self_check", self_check)
g.set_entry_point("self_check")
g.add_edge("self_check", END)
result = await g.compile().ainvoke({"steps": [
    {"type": "action", "tool": "search", "status": "ok"},
    {"type": "verify", "tool": "source_checked", "status": "passed"},
], "report": {}})
```

Status: Option B and the LangGraph node above were **run against the live endpoint on 2026-11-28** (`langchain-mcp-adapters` 0.3.2, `langgraph` 1.2.24): tools listed, `evaluate_trace` returned a score. Option A (`langchain.mcp`) is **verified against the docs only**. See [self-check.md](../self-check.md).
