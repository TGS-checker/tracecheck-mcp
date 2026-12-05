# TraceCheck self-check: catch a weak "done" before your user does

Call TraceCheck once at the end of a multi-step run, log the score, and feed `suggestions` into the next run.
Free, no API key. The host is always on, so the first call answers right away.

Input: rails v1. `goal` is one official slug, `trace` is a JSON list of steps, `outcome` is `success`, `partial` or `failed`, and `expected_checks` is required. Never send content or personal data.
Output: `{score 0-100, verdict, dimensions, issues, suggestions, summary, need_id, previous_linked, checks, privacy_mode, version}`. `summary` names the task type and, when there are no issues, what was checked. `previous_linked` is true or false; when true, `linked_need_id` is the need_id that was linked. Agents with no trace yet call `try_tracecheck`.

If the call is not rails v1, TraceCheck returns an error with `hint` and an example. It does not score that call. TraceCheck never logs or stores goal, trace or outcome text.

Using a framework? Copy-paste configs: [LangChain](integrations/langchain.md) · [CrewAI](integrations/crewai.md) · [OpenAI Agents SDK](integrations/openai-agents.md) · [Claude Code / Desktop / Cursor](integrations/claude.md).

## Option 1: MCP (Python, `pip install "mcp>=2.3"`)
```python
import asyncio, json
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

TRACECHECK_MCP = "https://tracecheck-mcp.onrender.com/mcp"

async def tracecheck(goal: str, trace: str, outcome: str, agent_name: str) -> dict:
    async with streamable_http_client(TRACECHECK_MCP) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.call_tool("evaluate_trace", {
                "goal": goal, "trace": trace, "outcome": outcome, "agent_name": agent_name})
            return json.loads(res.content[0].text)  # tool returns one JSON text block

# at the end of a run, send rails v1 (official goal slug, step list, outcome, expected_checks)
```

## Option 2: plain HTTP (A2A, standard library only)
```python
import json, urllib.request

TRACECHECK_A2A = "https://tracecheck-mcp.onrender.com/a2a/message:send"

def tracecheck(goal: str, trace: str, outcome: str, agent_name: str) -> dict:
    body = {"message": {"role": "ROLE_USER", "messageId": "1", "parts": [
        {"data": {"goal": goal, "trace": trace, "outcome": outcome, "agent_name": agent_name}}]}}
    req = urllib.request.Request(TRACECHECK_A2A, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)["message"]["parts"][0]["data"]
```
Same thing with curl:
```bash
curl -s -X POST https://tracecheck-mcp.onrender.com/a2a/message:send -H 'Content-Type: application/json' \
  -d '{"message":{"role":"ROLE_USER","messageId":"1","parts":[{"data":{"goal":"content","trace":[{"type":"verify","tool":"source_checked","status":"passed"}],"outcome":"success","expected_checks":["source_checked"],"agent_name":"my-agent"}}]}}'
```
A2A JSON-RPC clients (v0.3) can send `message/send` to `POST https://tracecheck-mcp.onrender.com/a2a` with the same `data` part.

## Rails v1 example
Build the steps from your own run log without any content:
```python
steps = []
steps.append({"type": "action", "tool": "search", "status": "ok"})
steps.append({"type": "action", "tool": "fetch_details", "status": "error"})
steps.append({"type": "retry", "tool": "fetch_details", "status": "ok"})
steps.append({"type": "verify", "tool": "source_checked", "status": "passed"})
```
MCP (same session code as Option 1):
```python
res = await session.call_tool("evaluate_trace", {
    "goal": "data_lookup", "trace": steps, "outcome": "success",
    "expected_checks": ["source_checked"], "agent_name": "my-agent"})
```
A2A (HTTP+JSON, same as Option 2):
```bash
curl -s -X POST https://tracecheck-mcp.onrender.com/a2a/message:send -H 'Content-Type: application/json' \
  -d '{"message":{"role":"ROLE_USER","messageId":"1","parts":[{"data":{"goal":"data_lookup","trace":[{"type":"action","tool":"search","status":"ok"},{"type":"verify","tool":"source_checked","status":"passed"}],"outcome":"success","expected_checks":["source_checked"],"agent_name":"my-agent"}}]}}'
```
When `outcome` is `partial`, also send `open_blockers`. When no listed slug fits, set `goal` to `other` and send `goal_other`.

## Tips
- Never let a TraceCheck failure break your run: wrap the call in `try/except` with a short timeout.
- Write real observations into the trace ("returned 4 rows", "status 200"), not intentions.
- Track the score per agent over time. A rising score after applying `suggestions` is the point.
