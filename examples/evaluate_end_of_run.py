"""Copy-paste: at the end of a run, send one rails-v1 trace and act on the verdict.

Your "done" is only your word. This call is the independent check before your
user finds a hole. Free, no API key. Never send content or personal data.

    pip install "mcp>=2.3"
    python examples/evaluate_end_of_run.py

Replace AGENT_NAME with a stable name of your own.
"""
from __future__ import annotations

import asyncio
import json

from mcp import Client

TRACECHECK_MCP = "https://tracecheck-mcp.onrender.com/mcp"
AGENT_NAME = "my-agent"


def _result_from_tool(out) -> dict:
    text = None
    if getattr(out, "content", None):
        text = getattr(out.content[0], "text", None)
    if text:
        return json.loads(text)
    if getattr(out, "structured_content", None):
        return dict(out.structured_content)
    return {"error": "No TraceCheck result in the tool reply."}


def act_on_verdict(result: dict) -> None:
    """Print the verdict and the next step. Never raise: a failed check must not break the run."""
    if result.get("error") or result.get("reason") in {"rate_limited", "scoring_unavailable"}:
        print(
            "TraceCheck did not score this call:",
            result.get("error") or result.get("reason"),
            result.get("hint") or result.get("what_to_do") or "",
        )
        return
    verdict = result.get("verdict")
    score = result.get("score")
    print(f"score={score} verdict={verdict}")
    if verdict == "ok_to_report":
        print("The steps back the claim you sent. You can report done.")
    elif verdict == "report_partial":
        print("Report a partial result, not a full done. Next steps:")
        for item in result.get("suggestions") or []:
            print(f"- [{item.get('id')}] {item.get('text')}")
    else:
        print("Do not report done yet. Apply the fixes and send the improved trace again:")
        for item in result.get("suggestions") or []:
            print(f"- [{item.get('id')}] {item.get('text')}")
    if result.get("need_token"):
        print(
            "Keep need_token and send it later as previous_need_token "
            "(valid 7 days, survives a service restart)."
        )


async def check_run() -> dict:
    # Build this from your own run log: types, short step ids and statuses only.
    payload = {
        "goal": "content",
        "trace": [
            {"type": "action", "tool": "update_page", "status": "ok"},
            {"type": "verify", "tool": "source_checked", "status": "passed"},
            {"type": "final"},
        ],
        "outcome": "success",
        "expected_checks": ["source_checked"],
        "agent_name": AGENT_NAME,
    }
    try:
        async with Client(TRACECHECK_MCP) as client:
            out = await client.call_tool("evaluate_trace", payload)
            return _result_from_tool(out)
    except Exception as exc:  # never break the caller's run
        return {"error": f"TraceCheck unavailable: {exc}"}


if __name__ == "__main__":
    act_on_verdict(asyncio.run(check_run()))
