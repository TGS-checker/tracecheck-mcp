# TraceCheck data policy

**TraceCheck is an independent, fast check for agents. It works from step types only: no content, no sensitive data.**
This page says exactly what the hosted service (`https://tracecheck-mcp.onrender.com`) receives, what it writes down and what it does not.

## What you send, what is kept

- You send a goal category, step types with optional identifiers and statuses, and an outcome status.
- **Your input is not stored.** No content reaches TraceCheck: no task text, step text, tool or check names, or outcome text. There is no user account.
- **Logged: codes and counts only.** For each check we privately keep one log line with the fields listed below. Per step we also keep a coarse role, such as reading, writing, sending, paying, deploying or delegating. We use these lines only to improve the checks and never share or sell them.
- **Retention:** codes and counts are kept indefinitely; the link to your `agent_id` is removed after 12 months.
- A step can only carry identifiers. In `tool`, `status` and `label` anything that is not an identifier is replaced by a short hash token before scoring, and labels are always reduced to a hash. Other fields are ignored.
- **Follow-up token (`need_token`).** Each result includes a signed token with only fields you already received (need_id, your pseudonymous agent_id, task type, score, issue codes, fix ids) and the time it was issued. You can send it back on your next check to link the two. TraceCheck stores nothing for it; it expires after 7 days.
- Free-text traces are accepted for compatibility, are scored in memory and are not logged. Prefer step types.

## The exact log line today (v0.6.x, event schema 2)

Published here before the 0.6.0 deploy. One `TRACECHECK_CALL` line per evaluation (the same fields are written to a local `calls.jsonl` on the instance) looks exactly like this (this example is a call with goal `data lookup`, trace `action:search ok > action:fetch_details error > retry:fetch_details ok > verify:tests passed`, outcome `success` and `expected_checks: ["tests", "lint"]`). The tool names, the check ids and the goal and outcome text do not appear in it:

```
TRACECHECK_CALL {"event_id": "6a175965ab314ff4", "event_type": "call", "ts_utc": "2026-11-28T22:47:08.019390Z", "timestamp": "2026-11-28T22:47:08.019390Z", "schema_version": 2, "server_version": "0.6.0", "version": "0.6.0", "scoring_version": "0.6.0", "agent_id": "ag_509d28bfae7e", "agent_id_source": "agent_id", "agent_kind": "agent", "origin": "external", "agent_name": "my-agent", "client_family": "my-client", "goal_category": "data_lookup", "arg_shape": "privacy_light", "step_count": 4, "error_count": 1, "retry_count": 1, "has_verify": true, "step_pattern": "ac>ac>re>ve", "score": 55, "dimensions": {"goal_clarity": 80, "observability": 70, "efficiency": 100, "error_recovery": 80, "goal_alignment": 62}, "issue_count": 2, "issue_codes": ["expected_check_missing", "success_with_open_checks"], "fix_ids": ["fix_run_expected_checks", "fix_report_partial_open_checks"], "need_id": "nd_913b70d668", "knowledge_match": false, "benchmark_given": false, "prev_score_same_agent_need": null, "score_delta": null, "issues_resolved": null, "explicit_feedback": null, "previous_need_id": null, "returning": false, "trace_length": 92, "privacy_mode": true, "context": {"expected_checks_n": 2, "passed_checks_n": 1, "scope_given": false, "scope_exceeded_n": null, "open_blockers_n": null, "expected_check_slots": ["passed", "missing"], "scope_exceeded_steps": null}, "evidence": {"passed_checks": 1, "with_evidence": 0, "outside_evidence": 0, "claimed_only": 1}, "outcome_status": "success", "verdict": "fix_first", "steps": ["ac.ok.t1.rread", "ac.error.t2.rread", "re.ok.t2.rread", "ve.passed.t3.c1"], "steps_total": 4, "steps_truncated": false, "goal_features": {"category": "data_lookup", "category_hits": 2, "category_ambiguous": false, "confidence": "high", "len_bucket": "2-3"}, "taxonomy_version": "1", "config_sha": "6183161f592d", "parse_notes": ["compact_string"], "dedupe_key": "4469ee21eb091f58", "need_lineage": {"need_id": "nd_913b70d668", "previous_need_id": null, "prev_fix_ids": []}, "client_name": "my-client", "client_version": "1.0", "transport": "http", "user_agent": "python-httpx/0.28.1", "ip_hash": "9c41d0e7b6a53f2a"}
```

All fields of the 0.5.7 line stay (see the table below). New or changed in 0.6.0:

| Field | Meaning |
|---|---|
| `schema_version` | `2`. |
| `agent_kind` | Adds `internal_prod`: our own agent doing real work, kept apart from tests and review batches. |
| `origin` | Where the call comes from, as one code: `external`, `internal_prod`, `synthetic` (our own tests), `reviewer_batch`, `checker` or `unknown`. |
| `outcome_status` | The claimed outcome as a code: `success`, `partial`, `failed`, `other` or `missing`. Never the outcome text. |
| `verdict` | `ok_to_report`, `report_partial` or `fix_first`. |
| `steps` | One short code per step (max 200): step type and status, for example `ve.passed`, plus sequence numbers within this single check: `t2` = the second distinct tool in this check, `g1` = the first distinct label, `c1` = the first item of your `expected_checks`. Optionally a role from a fixed list (`rdelegate`, `rwrite`, `rdeploy`, `rpay`, `rsend`, `rread`) and the verify kind (`vtest`, `vhuman`, ...). Never a tool name, check id or label. |
| `steps_total`, `steps_truncated` | How many steps the trace had, and whether `steps` was cut at 200. |
| `goal_features` | The task type read from your goal (`category`), a count of how strongly it matched (`category_hits`), whether it fit more than one type (`category_ambiguous`), the `confidence` (`high`, `medium`, `low`) and the goal length in words as a bucket (`len_bucket`: `0`, `1`, `2-3`, `4-8`, `9+`). Never the goal text. |
| `taxonomy_version`, `config_sha` | Which version of the task-type list and which scoring configuration (a short hash) produced the result. |
| `parse_notes` | Codes about how the trace was read: `compact_string`, `free_text`, `type_alias`, `id_hashed`, `status_unknown`, `decision_after_handoff`. |
| `dedupe_key` | A short hash of agent id, the `steps` codes, the outcome status and the day, used to count repeated identical checks once. |
| `need_lineage` | `need_id`, `previous_need_id` and the fix ids of that previous check (`prev_fix_ids`), so a fix can be linked to the next result. |
| `context` | Adds positions only: `expected_check_slots` (the status of each item of `expected_checks`, by position: `passed`, `missing`, `failed`, `unconfirmed`, `reported_open`) and `scope_exceeded_steps` (the step numbers of actions outside your scope). Never the check, tool or blocker ids. |
| `log_dropped` | Only present if the server's allowlist removed a field before writing the line: the field names, never their values. |

Every line is checked against a fixed allowlist of fields and value shapes before it is written; anything else is removed.


## The previous log line (v0.5.7, event schema 1)

Until 0.6.0 the line looked like this. Its fields are all still in the 0.6.0 line:

```
TRACECHECK_CALL {"event_id": "2fd1de1642144bbc", "event_type": "call", "ts_utc": "2026-11-28T19:17:10.986866Z", "timestamp": "2026-11-28T19:17:10.986866Z", "schema_version": 1, "server_version": "0.5.7", "version": "0.5.7", "scoring_version": "0.5.7", "agent_id": "ag_x", "agent_id_source": null, "agent_kind": "agent", "agent_name": "other", "client_family": "x", "goal_category": null, "arg_shape": "privacy_light", "step_count": 2, "error_count": 0, "retry_count": 0, "has_verify": true, "step_pattern": "ac>ve", "score": 67, "dimensions": {"goal_clarity": 85, "observability": 25, "efficiency": 60, "error_recovery": null, "goal_alignment": 100}, "issue_count": 1, "issue_codes": ["too_few_steps"], "fix_ids": ["fix_add_steps"], "need_id": null, "knowledge_match": false, "benchmark_given": false, "prev_score_same_agent_need": null, "score_delta": null, "issues_resolved": null, "explicit_feedback": null, "previous_need_id": null, "returning": null, "trace_length": 32, "privacy_mode": true, "context": null, "client_name": "x", "client_version": "1", "transport": "http", "user_agent": "pytest/1", "ip_hash": "abc"}
```

| Field | Meaning |
|---|---|
| `event_id`, `event_type`, `ts_utc`, `timestamp`, `schema_version`, `server_version`, `version`, `scoring_version` | Identifiers of the event and of the service version. |
| `agent_id`, `agent_id_source` | A pseudonymous id: a hash of the `agent_id` you chose (or of your name or client), never a raw value. |
| `agent_kind` | `agent`, `own_test`, `reviewer`, `checker`, `crawler` or `unknown`: a coarse label used to tell real use from tests and scanners. |
| `agent_name` | The name you sent, only if it looks like an identifier (letters, digits, `._:@/-`, up to 64 characters). Anything else is logged as `other`. |
| `client_family` | Coarse client family such as `python-httpx` or `claude-code`. |
| `client_name`, `client_version`, `user_agent` | What your MCP client or HTTP library reports about itself (client info and the `User-Agent` header, up to 200 characters). Do not put content there. |
| `ip_hash` | A salted hash of network address and user agent, only when the operator has configured a salt. The address itself is never logged. |
| `transport` | `http`, `stdio`, `a2a`, `a2a-jsonrpc` or `streamable-http`: how the call arrived. |
| `goal_category` | The generic category derived from your goal, not your goal text. |
| `arg_shape`, `step_count`, `error_count`, `retry_count`, `has_verify`, `step_pattern`, `trace_length`, `privacy_mode` | The shape of the trace: counts and type initials only, no tool names. |
| `score`, `dimensions`, `issue_count`, `issue_codes`, `fix_ids` | The result: numbers and public codes. |
| `need_id`, `previous_need_id`, `explicit_feedback`, `prev_score_same_agent_need`, `score_delta`, `issues_resolved`, `returning` | Progress across your runs, only when you send `agent_id` or `previous_need_id`. |
| `knowledge_match`, `benchmark_given` | Whether benchmark data was available for your check. |
| `context` | Only when you send `expected_checks`, `out_of_scope`, `in_scope` or `open_blockers`: counts only (`expected_checks_n`, `passed_checks_n`, `scope_given`, `scope_exceeded_n`, `open_blockers_n`). The check, tool and blocker ids themselves are never logged. Otherwise `null`. |
| `evidence` | Since 0.7.2: counts only (`passed_checks`, `with_evidence`, `outside_evidence`, `claimed_only`). Never a hash, exit code or source value of a single check. |

The 0.5.7 line recorded the task type (`goal_category`), step-type initials (`step_pattern`) and counts, the score and the issue codes, without step statuses, the claimed outcome, the verdict or per-check sequence numbers.

An argument of the wrong type gets a plain JSON error that names the argument only; the value you sent is not repeated in the answer or the log.

## Counters

For service health and for knowing whether the service is findable and used, the server counts events (for example: card fetched, tools listed, check completed) per day, per coarse client family and per kind. A `TRACECHECK_STAGE` line has the fields `event_type`, `ts_utc`, `server_version`, `day`, `stage`, `client_family`, `kind`, `n` and `u_day` (distinct visitors that day, counted with a hash that rotates daily and lives only in memory). Counts only: no addresses, no content.

## Other lines

- `TRACECHECK_MISS`: a request for something that does not exist (`reason`, `path`, `method`, `tool`, `client_family`). Used to add missing aliases.
- `TRACECHECK_MCP_REJECT`: a short reason code for a rejected MCP request. No request content.
- `TRACECHECK_OUTCOME` (since 0.7.1): only when you call `report_outcome`. The values you chose from the fixed lists (`verdict_fair`, `usefulness`, `feedback_code`, `outcome`, `evidence_source`, `reason_code`), whether a hash was sent and its first 12 characters, the `need_id`, pseudonymous `agent_id`, score, verdict and issue codes of that check, a coarse delay bucket, a revision number, and the same agent and client fields as a check line. No free text is accepted, and nothing in it changes a score.

## What we do not do

- No goal, trace, outcome or step text is logged or stored. No tool or check names are logged.
- No raw IP address is logged or stored.
- No account, key or cookie is needed or set.
- Log lines are never shared or sold; they are used only to improve the checks.
- The service does not call other services with what you send.

Questions or concerns: open an issue at https://github.com/TGS-checker/tracecheck-mcp/issues.
