# TraceCheck data policy

**TraceCheck is an independent, fast check for agents. It works from step types only: no content, no sensitive data.**
This page says what the hosted service (`https://tracecheck-mcp.onrender.com`) receives, what it writes down and what it does not.

## What you send, what is kept

- You send a goal category, step types with optional identifiers and statuses, and an outcome status.
- **Your input is not stored.** No content reaches TraceCheck: no task text, step text, tool or check names, or outcome text. There is no user account.
- **Logged: codes and counts only.** For each check we privately keep one log line with codes, counts and a score: identifiers you chose (when they look like identifiers), a coarse client family, the verdict, public issue and fix codes, and similar operational counts. Per step we also keep a coarse role, such as reading, writing, sending, paying, deploying or delegating. We use these lines only to improve the checks and never share or sell them. The exact field list of that private line is not published.
- **Retention:** codes and counts are kept indefinitely; the link to your `agent_id` is removed after 12 months.
- A step can only carry identifiers. In `tool`, `status` and `label` anything that is not an identifier is replaced by a short hash token before scoring, and labels are always reduced to a hash. Other fields are ignored.
- **Follow-up token (`need_token`).** Each result includes a signed token with only fields you already received (need_id, your pseudonymous agent_id, task type, score, issue codes, fix ids) and the time it was issued. You can send it back on your next check to link the two. TraceCheck stores nothing for it; it expires after 7 days.
- Free-text traces are accepted for compatibility, are scored in memory and are not logged. Prefer step types.
- Network addresses are never stored in the clear. When a salt is configured, a hash of the address may be kept so we can count distinct visitors; the address itself is not logged.

## Other private records

- We count discovery and handshake events (for example: a card fetch, a tool list, a completed check) per day and per coarse client family, as counts only.
- A request for a path or tool that does not exist, or a rejected request, is recorded as a short reason code, without request content.
- When you call `report_outcome`, we keep the values you chose from the fixed lists, whether a hash was sent, and the codes of that check. No free text is accepted, and nothing in it changes a score.

## What we do not do

- No goal, trace, outcome or step text is logged or stored. No tool or check names are logged.
- No raw IP address is logged or stored.
- No account, key or cookie is needed or set.
- Log lines are never shared or sold; they are used only to improve the checks.
- The service does not call other services with what you send.

Questions or concerns: open an issue at https://github.com/TGS-checker/tracecheck-mcp/issues.
