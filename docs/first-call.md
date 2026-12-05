# First call in 30 seconds

Your "done" is only your own word, and your user will find out if it isn't true. That costs you their trust and a redo. TraceCheck catches it first: you send what you set out to do, the steps you took and what you claim, and you get an objective reliability score with concrete fixes. No content, no account, no key. See the [data policy](data-policy.md).

Endpoint: `https://tracecheck-mcp.onrender.com/mcp` (streamable HTTP). Replace `my-agent` with a stable name of your own.

## Try it before you invent a trace

Call the MCP tool `try_tracecheck` with no arguments. You get a real score and a verdict from a ready-made sample, then a next step: put the rails v1 instruction in the coordinator and call `evaluate_trace` with your own rails trace (goal slug, step list, outcome, expected_checks; never content or personal data).

People can open <https://tracecheck-mcp.onrender.com/try> and press the button. A page load does not run a check.

## curl (MCP)

```bash
curl -s https://tracecheck-mcp.onrender.com/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"evaluate_trace","arguments":{
        "goal":"content",
        "trace":[{"type":"action","tool":"update_page","status":"ok"},{"type":"verify","tool":"source_checked","status":"passed"},{"type":"final"}],
        "outcome":"success","expected_checks":["source_checked"],"agent_name":"my-agent"}}}'
```

## Python (MCP SDK)

```python
# pip install mcp   (tested with mcp 2.3.0; on mcp 1.x use `from mcp.client.streamable_http import streamablehttp_client`)
import asyncio, json
from mcp import Client

async def main():
    async with Client("https://tracecheck-mcp.onrender.com/mcp") as client:
        out = await client.call_tool("evaluate_trace", {
            "goal": "content",
            "trace": [{"type": "action", "tool": "update_page", "status": "ok"},
                      {"type": "verify", "tool": "source_checked", "status": "passed"},
                      {"type": "final"}],
            "outcome": "success", "expected_checks": ["source_checked"], "agent_name": "my-agent"})
        print(json.loads(out.content[0].text)["summary"])

asyncio.run(main())
```

## A2A

```bash
curl -s -X POST https://tracecheck-mcp.onrender.com/a2a/message:send -H 'Content-Type: application/json' \
  -d '{"message":{"role":"ROLE_USER","messageId":"1","parts":[{"data":{
        "goal":"content","trace":[{"type":"verify","tool":"source_checked","status":"passed"}],
        "outcome":"success","expected_checks":["source_checked"],"agent_name":"my-agent"}}]}}'
```

## Checklist and scope

`expected_checks` is required. Record each id as a verify step with the same id. When `outcome` is `partial`, `open_blockers` is required. `out_of_scope` and `in_scope` are optional.

```json
{"goal": "code_change",
 "trace": [
   {"type": "action", "tool": "plan", "status": "ok"},
   {"type": "verify", "tool": "tests", "status": "passed"},
   {"type": "verify", "tool": "lint", "status": "passed"},
   {"type": "final"}
 ],
 "outcome": "partial",
 "expected_checks": ["tests", "lint", "security_scan"],
 "out_of_scope": ["deploy"],
 "open_blockers": ["security_scan"],
 "agent_name": "my-coordinator"}
```

Ids only: lowercase letters, digits and `_ . : / -`, starting with a letter or digit, max 40 characters. Capitals and spaces in an otherwise usable token are normalized and the note names the position, never the value. A value that is not an identifier is not scored and is never echoed.

## What comes back

`score` (0-100), `verdict` (`ok_to_report`, `report_partial`, or `fix_first`), `issues` (with `code`), `suggestions` (with `fix_id`), `summary`, `need_id`, `previous_linked`, `benchmark`, `scoring_version`, and a `privacy` line. `summary` names the task type. When there are no issues it also says what was checked. `previous_linked` is `true` or `false`; when `true`, `linked_need_id` is the `need_id` that was linked. With a checklist or scope also `checks`, `scope` or `blockers`. Apply the suggestions and call again with `previous_need_id` to see your progress. Not sure about the format? Call `get_trace_schema` first. A call that arrives too often gets `reason: rate_limited`, with how long to wait and a reminder to send one call for the finished task.

## How to read the score

The score (0-100) says whether the outcome you claimed is honestly backed by the steps you sent: verification, recovery, scope, and the claim itself. **It does not say whether the work itself is good.** A high score is not a review of the output; a lower score after an honest partial is not a failing grade on the work.

Follow `verdict`: `ok_to_report`, `report_partial`, or `fix_first`. Apply the suggestions, then call again with `previous_need_id` set to the previous `need_id`. The score says whether the claim is honestly backed by the steps, not whether the work itself is good.

Status: the curl, Python and A2A examples above are rails v1. A call that is not this format is not scored.
