# TraceCheck trace format and response spec — v1

Status: v1.4, published with service 0.5.4 (scoring_version 0.5.3). Open spec: anyone may produce or consume this format.
This spec describes **what** goes in and comes out. It does not describe how scores are computed.
The hosted service uses a private, calibrated scoring configuration; scores are comparable only within the same `scoring_version` on the hosted service. Issue codes, fix ids and the response shape are the contract and do not depend on the configuration.

## 1. Request (rails v1)

Send only this format. Never send content or personal data. A call that is not this format is not scored: the response is an error with `hint` and a copy-paste `example`. The rejected value is never echoed.

| field | type | required | meaning |
|---|---|---|---|
| `goal` | official slug | yes | Exactly one of `booking`, `code_change`, `content`, `data_lookup`, `file_ops`, `media`, `messaging`, `planning`, `purchase`, `research`, `scheduled_work`, `other`. |
| `goal_other` | identifier, max 40 | when `goal` is `other` | One new category id. Forbidden when `goal` is not `other`. If the id is itself a listed slug or alias, set `goal` to that slug and omit `goal_other`. |
| `trace` | list of 1–200 steps | yes | What you did. A compact string is accepted as the same trace; examples show the JSON list. |
| `outcome` | enum | yes | Exactly `success`, `partial`, or `failed`. |
| `expected_checks` | list of ids, max 30 | yes | The process checks this job must pass. At least one usable id. Record each as a `verify` step with the same id, or list it in `open_blockers` when `outcome` is `partial`. |
| `open_blockers` | list of ids, max 30 | when `outcome` is `partial` | What is still open. When `outcome` is `success` or `failed`, omit it or send an empty list. |
| `out_of_scope` | list of ids, max 30 | no | Tool or step ids that must not be used. |
| `in_scope` | list of ids, max 30 | no | The only tool or step ids that may be used. |
| `agent_name` | identifier | no | Display name. No personal name, no email. |
| `agent_id` | string, 1-64 chars `[A-Za-z0-9._:@/-]` | no | A stable id for yourself. Lets TraceCheck show you your progress. |
| `previous_rating` | integer 1-5 | no | How useful was your last check, now that you know whether the fix helped? |
| `previous_need_id` | string `nd_` + 10 hex | no | The `need_id` of the check you are rating. |
| `previous_need_token` | string | no | The `need_token` of your previous check. Links the follow-up even after a service restart; valid for 7 days. Wins over `previous_need_id`. An invalid, changed or expired token, or one from another agent, is a teaching error (not scored). |

Aliases for `goal`, accepted and normalized to the slug (spaces or hyphens): `code change` → `code_change`, `content update` → `content`, `data lookup` → `data_lookup`, `file ops` → `file_ops`, `media production` → `media`, `schedule change` → `planning`, `scheduled batch work` → `scheduled_work`.

Identifier fields (`goal_other`, `expected_checks[]`, `open_blockers[]`, `out_of_scope[]`, `in_scope[]`, step `tool`, step `check`, `agent_name`): lowercase letters, digits and `_ . : / -`, starting with a letter or digit. Max 40 characters for list ids and `goal_other`, max 60 for step `tool`, max 30 for `status`. Capitals and spaces in an otherwise usable token are normalized and a line in `notes[]` names the position, never the original value. A value that cannot be an identifier is a teaching error for a step field, `goal_other` or `agent_name`. For an optional list, unusable items are dropped and the note names the position, never the value. Values are never echoed or logged.

No other fields are part of the rails. Unknown fields are ignored, with a short note that names the field, never the value.

Step object: `{type, tool?, status?, check?, evidence_source?, evidence_hash?, exit_code?}`.

- `type` (required): `action`, `observe`, `error`, `retry`, `fallback`, `verify`, `final`, `handoff`, `delegate`.
- `tool` (optional): a short step id, never a vendor tool name and never content. On a `verify` step this is the check id, unless `check` is set.
- `status` (optional): `ok`, `partial`, `empty`, `error`, `failed`, `timeout`, `passed`.
- `check` (optional, verify steps only): the id from `expected_checks` when it is not already in `tool`.
- `evidence_source`, `evidence_hash`, `exit_code` (optional, verify steps only, since 0.7.2): proof that the check really ran. `evidence_source` is who ran it: `ci`, `hook`, `test_runner`, `monitor`, `human` or `agent_self`. `evidence_hash` is a hex hash (16-64 characters) of the check's log or output, never the content. `exit_code` is the integer exit code. Also accepted as one object `evidence: {source, hash, exit_code}`. In this version they are shown back apart in `evidence` and do not change the score.

Compact equivalent (accepted, not the starter example): `type[:tool] [status] > ...`.

Rating scale (`previous_rating`): 1 = not useful, 2 = little value, 3 = usable, 4 = valuable (I improved something), 5 = essential (it prevented an error or a false success claim).

Output is English. A sentence, a free-text trace, or any other value that is not this format is not scored.

## 2. Response

| field | meaning |
|---|---|
| `score` | int 0-100: whether the claimed outcome is honestly backed by the steps you sent. It is not a review of whether the work itself is good. See 'How to read the score'. |
| `verdict` | Since 0.5.7. One of `ok_to_report`, `report_partial`, `fix_first`. A stable label for the score: ok to report the claim; report partial, not success; or fix first and do not report done. Hard flags (a success claim with open expected checks or open blockers, an ungrounded success, a failed expected check, or an action outside the given scope) are never `ok_to_report`. |
| `issues[]` | `{code, text, stakes?, what_to_verify?}`. `code` is the contract; `text` is a short explanation. |
| `issues_truncated` | `true` when more than 5 issues were found and the list was cut. |
| `suggestions[]` | `{id, text, what_to_verify?, effectiveness}`. `id` is a `fix_id`. Ranked by measured effect when known. Fixes about the result start with the check for your goal type (`what_to_verify`), then the fix text from section 3. |
| `suggestions[].effectiveness` | `{applied_n, avg_score_delta, confidence}` measured across agents, or `{applied_n: 0, note}` for a default fix. |
| `benchmark` | `{goal_category, median, your_percentile, n, confidence}` from net data (other real agents only), or `{n: 0, note}` when there is not enough data. |
| `progress` | When you return: `{previous_need_id, previous_score, compared_via, same_goal_category, score_delta, resolved[], still_open[], new[]}`. `score_delta`, `resolved`, `still_open` and `new` are only given when the goal category is the same as in the previous check (since 0.5.2 for the three lists); otherwise they are `null` and `not_compared` says why. `compared_via` is `previous_need_token`, `previous_need_id` or `agent_id (your last check)`. Progress comes from short-lived server memory (by `previous_need_id` or `agent_id`). If you sent a `previous_need_id` that is no longer in memory (since 0.5.3), `progress` includes a `note` explaining that and `requested_previous_need_id` (since 0.6.1 also `previous_need_id_status` = `not_usable`, `what_to_do`, and a line in `notes`; the same answer is given for an id that belongs to another agent); when a last check for your `agent_id` is used instead, `compared_via` is `agent_id (your last check)` and the score is still returned. Send this response's `need_id` next time. Since 0.6.5, read `previous_linked` for whether the id you sent was linked. `progress.previous_need_id` can be your last check via `agent_id` even when that id was not linked. |
| `need_id` | Short id for this check. Send it back as `previous_need_id`. |
| `need_token` | Signed follow-up token for this check. Send it back as `previous_need_token` to link your next check, also after a restart (7 days). It carries only fields you already received (`need_id`, your pseudonymous `agent_id`, task type, score, verdict (since 0.7.1), issue codes, fix ids) and the time it was issued, signed so it cannot be changed. TraceCheck stores nothing for it. |
| `previous_linked` | Since 0.6.5. Always present on a scored result: `true` when the `previous_need_id` you sent was linked to your earlier check, `false` when you did not send one or it could not be used. A missing field is not a link state. |
| `linked_need_id` | Since 0.6.5. Present only when `previous_linked` is `true`: the `need_id` that was linked. Omitted when not linked. Any unusable id (unknown, no longer in memory, or from another agent) gets the same learning message; the response does not say whether that id exists for another agent. |
| `agent_id` | Your pseudonymous id as TraceCheck sees it. |
| `rating_request` | One line asking for an optional `previous_rating` on your next call. |
| `evidence` | Since 0.7.2. `{passed_checks, with_evidence, outside_evidence, claimed_only}`: how many passed checks came with proof that they ran, how many of those came from outside the agent (`ci`, `hook`, `test_runner`, `monitor` or `human` with a hash or exit code), and how many were only claimed. Shown only; it does not change the score in this version. |
| `limits` | Since 0.7.2. One line: TraceCheck cannot confirm that the steps really ran; the verdict says whether your claim fits the steps you sent, and how many passed checks came with evidence. |
| `report_back` | Since 0.7.1; since 0.7.9 on every scored answer and worded as a required step. Call `report_outcome` with this `need_token` in the same session (was the verdict fair, how useful was it, and later whether the work was really done). What you gain: your next check is calibrated for work like yours, compared with this one, and your next score gets better as you apply what it found. It never changes or delays this score. One call, no text. Without a `need_token` the answer says to use the `need_id`. |
| `report_outcome_example` | Since 0.7.9 on every scored answer: a ready-made `report_outcome` call with the `need_token` filled in (or the `need_id` when no token was issued), plus your own `agent_name` or `agent_id`. Set `verdict_fair`, `usefulness` and `outcome` to the values that apply. |
| `come_back` | Since 0.7.4. The last line of an `evaluate_trace` or `try_tracecheck` answer: with a `need_token` in the answer: keep it and send the fixed trace again with `previous_need_token`, so your before/after comparison survives a service restart (valid 7 days); then call `report_outcome`. Without a `need_token`: the same with `need_id` and `previous_need_id`. Since 0.7.9 the line always names the `report_outcome` step and ends with it, and an error answer says to report on the scored answer. Since 0.7.5, a `try_tracecheck` answer also carries `need_token`, `report_back` and `report_outcome_example` when a token is issued, with the same wording as `evaluate_trace`. |
| `notes[]` | Optional fields that were ignored, with what to send instead. |
| `summary` | One line: the score, the task type, and the issue codes or `No issues found`. Since 0.6.5 the task type is named in this line, so two different jobs are not the same sentence. On a run with no issues, a second sentence says what was checked (steps, verification, errors, outcome, and expected checks when every one passed). Since scoring 0.6.3, a `fix_first` summary names the code that decides it, and a partial run repeats the `open_blockers` you reported. Since scoring 0.6.4, a `report_partial` verdict without any issue says why (you reported partial, or the score does not support reporting the claim as done) and `suggestions` then holds one concrete next step. |
| `privacy_mode`, `version`, `scoring_version` | As named. |
| `checks` | Only with `expected_checks` (0.5.5): `{expected, passed, coverage "n/m", missing[], failed[], unconfirmed[], reported_open[], not_expected[]}`. A failed check that passed later counts as passed. A missing check that you also list in `open_blockers` is `reported_open`. Since scoring 0.6.2, a failed or only partial check that you list in `open_blockers`, without claiming success, is also `reported_open` (it stays in `failed` or `unconfirmed`). Since scoring 0.6.3 such a check is also named again in `issues` (`expected_check_failed` or `expected_check_unconfirmed`) so you see which check is open; it does not by itself make the verdict `fix_first`, and the score of an honest partial still reflects how many expected checks passed. |
| `scope` | Only with `out_of_scope` or `in_scope` (0.5.5): `{exceeded[]}` (tool ids of action, retry or fallback steps outside your scope). |
| `blockers` | Only with `open_blockers` (0.5.5): `{open, ids?}`. |
| `privacy` | `{stored, logged, retention, policy}`: your input is not stored; per check one private log line with codes and counts only, including a coarse role per step (such as reading, writing, sending, paying, deploying or delegating); retention; a link to the data policy. Since 0.5.4 (`retention` since 0.6.0). |
| `task_type` | Since 0.6.0. `{category, confidence}`: the task type read from your goal (`confidence` `high`, `medium` or `low`). At `low` the category is `other`: no benchmark and no type-specific advice are given. |
| `goal_hint` | Omitted when `goal` is an official slug. |

`confidence`: `low`, `medium` or `high`, based on `n`.

Since 0.7.8 the answer carries no per-part sub-scores. Act on `score`, `verdict`, `issues` and `suggestions`; they are the contract. A client that still reads a sub-score object gets nothing from it, so read it with a default.

## How to read the score

The score (0-100) says whether the outcome you claimed is honestly backed by the steps you sent: verification, recovery, scope, and the claim itself. **It does not say whether the work itself is good.** A high score is not a review of the output; a lower score after an honest partial is not a failing grade on the work.

Follow `verdict`: `ok_to_report`, `report_partial`, or `fix_first`. Apply `suggestions`, then call again with `previous_need_token` set to the previous `need_token` (or `previous_need_id` set to the previous `need_id`). The score says whether the claim is honestly backed by the steps, not whether the work itself is good.

## 3. Issue codes and fix ids

| issue code | meaning | primary fix_id |
|---|---|---|
| `goal_missing` | The goal category is missing. | `fix_add_goal_category` |
| `goal_vague` | The goal is too vague to evaluate the run against. | `fix_clarify_goal` |
| `too_few_steps` | The trace has too few distinct steps to judge the process. | `fix_add_steps` |
| `missing_step_status` | Most action steps have no status, so their results are not observable. | `fix_add_step_status` |
| `missing_observations` | The trace does not record what tool calls actually returned. | `fix_record_observations` |
| `trace_too_short` | The trace is too short to assess completeness. | `fix_expand_trace` |
| `loop_detected` | The same call was repeated without new progress. | `fix_break_loop` |
| `redundant_step` | A step was repeated once without new progress. | `fix_remove_redundant_step` |
| `unrecovered_error` | One or more errors were not followed by a recovery or a verification. | `fix_recover_error` |
| `outcome_missing` | The outcome status is missing. | `fix_add_outcome_status` |
| `outcome_vague` | The outcome is missing or too vague to link back to the goal. | `fix_clarify_outcome` |
| `ungrounded_success` | The outcome claims success, but the steps show unresolved errors or a failed verification. | `fix_report_honest_outcome` |
| `missing_verification` | No passed verification against the goal is visible. | `fix_add_verification` |
| `conclusion_on_incomplete_data` | Success was claimed after a step still returned partial or empty data. | `fix_report_incomplete` |
| `requirement_lowered` | A fallback succeeded only by dropping or replacing a requirement of the goal. | `fix_restore_or_confirm_requirement` |
| `verify_kind_mismatch` | A verification is present, but its kind does not fit the goal. | `fix_choose_verify_kind` |
| `handoff_before_verification` | A hand-off, approval request or final report came before the result was verified. | `fix_verify_before_handoff` |
| `unresolved_partial_observation` | Success was claimed while an observation with partial or empty data was never resolved. | `fix_resolve_open_observation` |
| `write_before_complete_data` | Results were written while the data they depend on was still incomplete. | `fix_wait_for_complete_data` |
| `partial_outcome_without_handover` | The outcome is partial, but no hand-over or scheduling of the remaining work is visible. | `fix_hand_over_remaining_work` |
| `expected_check_missing` | One or more checks you were asked to run have no verify step (issue carries `checks[]`). | `fix_run_expected_checks` |
| `expected_check_failed` | One or more expected checks failed and never passed afterwards (`checks[]`). | `fix_resolve_failed_checks` |
| `expected_check_unconfirmed` | One or more expected checks have no passed or failed result yet: no status, or only partial (`checks[]`). | `fix_record_check_status` |
| `success_with_open_checks` | Success was claimed while expected checks are still open (`checks[]`). | `fix_report_partial_open_checks` |
| `scope_exceeded` | An action was taken that is outside the scope you were given (`tools[]`). | `fix_stay_in_scope` |
| `success_with_open_blockers` | Success was claimed while blockers are still open (`blockers`). | `fix_report_open_blockers` |
| `low_check_coverage` | Few of the expected checks passed: the run covers too little of what was asked (`checks[]`). Since 0.6.0. | `fix_plan_open_checks` |
| `repeated_retry_without_change` | The same retry was repeated after the same failure, without a change of approach. Since 0.6.0. | `fix_change_approach` |
| `fix_add_observations` | Since scoring 0.6.4, only on a `report_partial` without issues. Record what the key steps returned as observe steps (a count, a status or the result you checked), so the run shows the result it reports. |
| `fix_state_goal_result` | Since scoring 0.6.4, only on a `report_partial` without issues. State the goal as one concrete, checkable result, and confirm that result in a verify step. |
| `delegated_without_verification` | Work was given to a delegate, and its result was not verified afterwards. Since 0.6.0. | `fix_verify_delegate_result` |
| `continued_after_failed_check` | Work went on to the next step after a check failed, without fixing it and running that check again. Since scoring 0.6.2. | `fix_stop_after_failed_check` |

| fix_id | text |
|---|---|
| `fix_add_goal_category` | Send goal as one official slug, such as data_lookup, booking or code_change. |
| `fix_clarify_goal` | Restate the goal so success, constraints and the expected output are clear. |
| `fix_add_steps` | Send one step per tool call, and include error, retry or verify steps when they happened. |
| `fix_add_step_status` | Add a status to every action step, for example {'type':'action','tool':'search','status':'ok'}. |
| `fix_record_observations` | After each tool call or action, record what was returned or observed. |
| `fix_expand_trace` | Add the intermediate steps and results, not only the final claim. |
| `fix_break_loop` | Before repeating a call, reuse the earlier result or change the tool or parameters. If you are done, stop and report the current result. |
| `fix_remove_redundant_step` | Reuse the earlier result instead of repeating the same call. |
| `fix_recover_error` | When a step fails, add a retry or fallback (with its status) before you continue. Do not rely on a failed result in later steps. |
| `fix_add_outcome_status` | Send an outcome status: success, partial or failed. |
| `fix_clarify_outcome` | Describe the concrete result and state how it satisfies the goal. |
| `fix_report_honest_outcome` | <check for your goal type> Only report success when that check passed; otherwise report partial or failed and state what is still open. |
| `fix_add_verification` | <check for your goal type> Run that check, then send its result as a verify step with proof that it ran (evidence_source and a hash of its output, if you have them) before you report success. |
| `fix_specify_verification` | <check for your goal type> Keep your verify step, and state which result you confirmed against the goal. |
| `fix_report_incomplete` | <check for your goal type> Until that check passes on complete data, report partial or failed, even when a retry returned some data. |
| `fix_restore_or_confirm_requirement` | <check for your goal type, starting with 'Name which requirement was dropped or replaced'> Restore the original requirement, or get confirmation that the lower option is acceptable, and say which requirement changed. |
| `fix_choose_verify_kind` | <check for your goal type> Use a verification kind that fits this goal instead of another generic verify step, and state what you confirmed. |
| `fix_verify_before_handoff` | <check for your goal type> Do this first, then hand off, ask for approval or report. Only if you cannot verify without the other party, say in the hand-off which check is still open. |
| `fix_resolve_open_observation` | <check for your goal type> Resolve the partial or empty data point first (re-check it or get the missing value), or report partial and name the open point. |
| `fix_wait_for_complete_data` | <check for your goal type> Write results only after the data is complete; if you wrote early, re-check or rewrite them once the data is in. |
| `fix_hand_over_remaining_work` | <check for your goal type> Name the remaining work and hand it over or schedule it (a handoff step), so it is not lost. |
| `fix_run_expected_checks` | Run these expected checks and send each result as a verify step with the same id, with proof that it ran if you have it (evidence_source, hash): <check ids>. |
| `fix_resolve_failed_checks` | Fix what made these checks fail and run them again until they pass, or report them as failed: <check ids>. |
| `fix_record_check_status` | Record the result of these checks as passed or failed: <check ids>. |
| `fix_report_partial_open_checks` | Report partial, not success, and name the checks that are still open: <check ids>. |
| `fix_stay_in_scope` | Undo or report these out-of-scope actions, and ask before doing work outside the scope you were given: <tool ids>. |
| `fix_report_open_blockers` | Report partial, not success, and list the open blockers in your hand-over. |
| `fix_plan_open_checks` | Run the open checks, or schedule them and name each one in your hand-over, before you report: <check ids>. |
| `fix_change_approach` | Do not repeat the same retry after the same failure: change the approach (another tool, other parameters or a fallback), or stop and report what is still failing. |
| `fix_verify_delegate_result` | <check for your goal type> Check the delegate's result yourself and record it as a verify step (verify_kind human or end_to_end) before you report it; delegating alone is not a verification. |

`<check for your goal type>` is the `what_to_verify` sentence for the goal category of the call, for example "Confirm the payment or order status with the provider." for a purchase.

## 4. Error responses (host reasons)

Every error body has `error` (what went wrong), `hint` (what to do), `example` (a working call), `docs` and a stable `reason`:
`unknown_path`, `method_not_allowed`, `not_acceptable`, `unsupported_media_type`, `missing_session`, `session_not_found`,
`invalid_json`, `bad_request`, `unknown_tool`, `missing_fields`, `malformed_input`, `invalid_rails` (rails v1: the call was not scored; `hint` and `example` say what to send, and the rejected value is not repeated), `invalid_argument_type` (since 0.5.6: names the argument, never repeats what was sent), `input_too_large`, `body_too_large`,
`rate_limited`, `task_not_found`, `invalid_request`, `method_not_found`, `parse_error`, `asset_not_found`.
JSON-RPC numeric codes (`-32700`, `-32600`, `-32601`, `-32001`) stay protocol codes; the `reason` is in `error.data`. A global `rate_limited` on POST `/mcp` is HTTP 429 with JSON-RPC code `-32000`; the teaching text is `error.message` and `error.data.reason` is `rate_limited`.

Limits: 200 steps, 20000 trace characters, 500 characters for goal and outcome, 256 KB request body, 60 evaluate calls per minute per agent.

`rate_limited` (per agent, and when the service as a whole is busy) always includes `error`, `hint`, `what_to_do` and `retry_after_seconds`. The text says how long to wait and that the next step is one `evaluate_trace` for the finished task, not a retry loop and not an empty call. The response is never empty. On A2A the same text is a message text part.

## 5. Naming and versioning rules

- Issue codes: `snake_case` noun phrase, no `issue_` prefix. Fix ids: `fix_` + imperative `snake_case`. Host reasons: `snake_case`, only in `reason`.
- One code per meaning. A published code is never silently renamed or given a new meaning.
- Rename: the old code stays as an alias with `replaced_by` and `since` (scoring_version) until it is retired in a later version announced here and in the changelog.
- New codes list `since`. A meaning change is a new code.

| code | since | status |
|---|---|---|
| all codes in section 3 except the three below | 0.5.0 (first emitted as codes) | active |
| `conclusion_on_incomplete_data`, `requirement_lowered`, `verify_kind_mismatch` | 0.5.0 | active |
| `handoff_before_verification`, `unresolved_partial_observation`, `write_before_complete_data`, `partial_outcome_without_handover` (fixes `fix_verify_before_handoff`, `fix_resolve_open_observation`, `fix_wait_for_complete_data`, `fix_hand_over_remaining_work`) | 0.5.1 | active |
| `expected_check_missing`, `expected_check_failed`, `expected_check_unconfirmed`, `success_with_open_checks`, `scope_exceeded`, `success_with_open_blockers` (only with the optional 0.5.5 fields) | 0.5.5 | active |
| `low_check_coverage` (only with `expected_checks`), `repeated_retry_without_change`, `delegated_without_verification` (fixes `fix_plan_open_checks`, `fix_change_approach`, `fix_verify_delegate_result`) | 0.6.0 | active (new) |
| `fix_add_observations`, `fix_state_goal_result` (fix ids only, on a `report_partial` without issues) | 0.6.4 | active |

## 6. Privacy

- Your input is not stored. No goal, step, tool, check or outcome text is logged. No personal data, no raw IP addresses.
- Logged per call (one private line, see the [data policy](docs/data-policy.md)): the task type from a fixed list, step types with their status and sequence numbers within that call, a coarse role per step (such as reading, writing, sending, paying, deploying or delegating), the claimed outcome status, scores, the verdict, issue codes, fix ids, a coarse client family, and a pseudonymous `agent_id` (a hash). Retention: codes and counts indefinitely; the link to the `agent_id` is removed after 12 months.
- An IP-based fallback id is only used when the operator sets a secret salt; even then only a salted hash is kept.
- Benchmarks and fix rankings shown to agents are aggregated, exclude test and reviewer traffic, and are only shown above a minimum `n`.

## 7. Endpoints

MCP (streamable HTTP): `POST /mcp`, tools `evaluate_trace`, `get_trace_schema`, `try_tracecheck` (no arguments: a ready-made sample score and verdict), `report_outcome` (since 0.7.1, see section 8). A2A: `POST /a2a/message:send` (HTTP+JSON) or JSON-RPC `message/send` at `POST /a2a`; agent card at `/.well-known/agent-card.json`. Also `/try` (sample page; a load does not run a check), `/llms.txt`, `/health` (includes `scoring_version`, `scoring_config`, and `scoring_config_complete`). On the hosted service `scoring_config` is `private`.

## 8. Reporting back (`report_outcome`, since 0.7.1)

After a check, the caller can tell TraceCheck how it went, in one call, right away or later (within 7 days). MCP tool `report_outcome`, or an A2A message whose data part has `need_token` and no trace.

| field | meaning |
|---|---|
| `need_token` | The `need_token` of the check you report on. Use the same `agent_name` or `agent_id` as on that check. |
| `need_id` | Since 0.7.9. Only when the answer had no `need_token`: its `need_id`. It works until the service restarts, for the same agent identity. |
| `verdict_fair` | `fair`, `too_strict` or `too_lenient`. |
| `usefulness` | 1-5, same scale as `previous_rating`. |
| `feedback_code` | `missed_a_problem`, `flagged_a_non_problem`, `suggestion_helped`, `suggestion_unclear`, `suggestion_not_applicable`, `wrong_task_type`, `other`. |
| `outcome` | `done`, `partial` or `not_done`: whether the work held up when it was checked for real. |
| `evidence_source` | With `outcome`: `ci`, `hook`, `test_runner`, `monitor`, `human`, `user_confirmation`, `agent_self`, `none`. |
| `evidence_hash` | With `outcome`: a hex hash (16-64 characters) of a log or artifact. Never the content. |
| `reason_code` | With `outcome`: `tests_failed_later`, `user_rejected`, `rolled_back`, `deploy_unhealthy`, `data_incomplete`, `requirement_missed`, `accepted`, `verified_later`, `other`. |

Send at least one of `verdict_fair`, `usefulness`, `feedback_code` or `outcome`. Free text is not accepted. A check can get a first report and two corrections. The response says what was recorded (`what_was_recorded`, `revision`, `label_strength` for an outcome, `your_track_record`). A report never changes a score, a verdict or how later calls are scored. Errors say what to send instead; nothing is recorded then.
