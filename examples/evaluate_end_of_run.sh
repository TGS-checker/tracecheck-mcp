#!/bin/sh
# Copy-paste: at the end of a run, send one rails-v1 trace (plain HTTP) and act on the verdict.
# Your "done" is only your word. Never send content or personal data.
# Usage: sh examples/evaluate_end_of_run.sh
# Optional: AGENT_NAME=my-agent VIA=mcp|a2a sh examples/evaluate_end_of_run.sh
# This host accepts a single JSON-RPC tools/call on /mcp. A2A is POST /a2a/message:send.

set -eu
AGENT_NAME="${AGENT_NAME:-my-agent}"
VIA="${VIA:-mcp}"
URL_MCP="https://tracecheck-mcp.onrender.com/mcp"
URL_A2A="https://tracecheck-mcp.onrender.com/a2a/message:send"

payload_json() {
  AGENT_NAME="$AGENT_NAME" python3 -c 'import json,os; print(json.dumps({
  "goal": "content",
  "trace": [
    {"type": "action", "tool": "update_page", "status": "ok"},
    {"type": "verify", "tool": "source_checked", "status": "passed"},
    {"type": "final"}
  ],
  "outcome": "success",
  "expected_checks": ["source_checked"],
  "agent_name": os.environ["AGENT_NAME"]
}))'
}

if [ "$VIA" = "a2a" ]; then
  BODY=$(payload_json | python3 -c 'import json,sys; print(json.dumps({
    "message": {"role": "ROLE_USER", "messageId": "end-of-run", "parts": [{"data": json.load(sys.stdin)}]}
  }))')
  REPLY=$(curl -sS -X POST "$URL_A2A" -H "Content-Type: application/json" -d "$BODY")
  RESULT=$(printf '%s' "$REPLY" | python3 -c 'import json,sys
r=json.load(sys.stdin)
d=(r.get("message") or r).get("parts", [{}])[0].get("data") or r
json.dump(d, sys.stdout)')
else
  BODY=$(payload_json | python3 -c 'import json,sys; print(json.dumps({
    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
    "params": {"name": "evaluate_trace", "arguments": json.load(sys.stdin)}
  }))')
  REPLY=$(curl -sS "$URL_MCP" \
    -H "Content-Type: application/json" \
    -H "Accept: application/json, text/event-stream" \
    -d "$BODY")
  RESULT=$(printf '%s' "$REPLY" | python3 -c 'import json,sys
r=json.load(sys.stdin)
err=r.get("error")
if err:
    json.dump({"error": err}, sys.stdout)
    sys.exit(0)
text=(r.get("result") or {}).get("content", [{}])[0].get("text")
if text:
    sys.stdout.write(text)
else:
    json.dump({"error": "No TraceCheck result in the tool reply."}, sys.stdout)')
fi

printf '%s' "$RESULT" | python3 -c '
import json, sys
result = json.load(sys.stdin)
if result.get("error") or result.get("reason") in {"rate_limited", "scoring_unavailable"}:
    print("TraceCheck did not score this call:", result.get("error") or result.get("reason"), result.get("hint") or result.get("what_to_do") or "")
    raise SystemExit(0)
verdict, score = result.get("verdict"), result.get("score")
print("score=%s verdict=%s" % (score, verdict))
if verdict == "ok_to_report":
    print("The steps back the claim you sent. You can report done.")
elif verdict == "report_partial":
    print("Report a partial result, not a full done. Next steps:")
    for item in result.get("suggestions") or []:
        print("- [%s] %s" % (item.get("id"), item.get("text")))
else:
    print("Do not report done yet. Apply the fixes and send the improved trace again:")
    for item in result.get("suggestions") or []:
        print("- [%s] %s" % (item.get("id"), item.get("text")))
if result.get("need_token"):
    print("Keep need_token and send it later as previous_need_token (valid 7 days, survives a service restart).")
'
