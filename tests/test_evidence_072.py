"""0.7.2: evidence fields on verify steps are documented, and the call log keeps only their counts."""
import server


def test_schema_documents_evidence_fields():
    sch = server.get_trace_schema()
    for f in ("evidence_source", "evidence_hash", "exit_code"):
        assert f in sch["step_schema"]
    for f in ("evidence", "limits"):
        assert f in sch["returned_fields"]


def test_log_validator_keeps_evidence_counts_only():
    ok = server.validate_log_entry({"evidence": {"passed_checks": 2, "with_evidence": 1, "outside_evidence": 1, "claimed_only": 1}})
    assert ok["evidence"]["with_evidence"] == 1 and "log_dropped" not in ok
    bad = server.validate_log_entry({"evidence": {"passed_checks": 1, "hash": "ab" * 20}})
    assert bad["evidence"] is None and "evidence" in bad["log_dropped"]


def test_a10_fix_ids_are_public():
    for f in ("fix_add_observations", "fix_state_goal_result", "fix_add_outside_evidence"):
        assert f in server._PUBLIC_FIX_IDS


def test_version():
    assert server.VERSION == "0.7.9"
