import pytest
from src.audit_workflow.lifecycle import (
    FindingStatus, WorkflowActor, validate_checker_decision, validate_maker_response,
)

def test_branch_maker_can_respond_to_open_finding():
    actor = WorkflowActor("maker-1", "BRANCH_MAKER")
    assert validate_maker_response("OPEN", actor, "Documents attached") == "RESPONDED"

def test_branch_maker_can_respond_to_returned_finding():
    actor = WorkflowActor("maker-1", "BRANCH_MAKER")
    assert validate_maker_response("RETURNED", actor, "Clarification supplied") == "RESPONDED"

def test_non_maker_cannot_submit_maker_response():
    with pytest.raises(PermissionError):
        validate_maker_response("OPEN", WorkflowActor("checker-1", "AUDIT_CHECKER"), "Reply")

def test_empty_maker_response_rejected():
    with pytest.raises(ValueError):
        validate_maker_response("OPEN", WorkflowActor("maker-1", "BRANCH_MAKER"), " ")

def test_maker_cannot_review_own_response():
    with pytest.raises(PermissionError):
        validate_checker_decision(
            "RESPONDED", WorkflowActor("maker-1", "AUDIT_CHECKER"), "CLOSE",
            last_maker_id="maker-1",
        )

def test_checker_can_return_response_for_clarification():
    result = validate_checker_decision(
        "RESPONDED", WorkflowActor("checker-1", "AUDIT_CHECKER"), "RETURN",
        last_maker_id="maker-1",
    )
    assert result == FindingStatus.RETURNED.value

def test_checker_can_close_only_after_response():
    result = validate_checker_decision(
        "RESPONDED", WorkflowActor("checker-1", "AUDIT_CHECKER"), "CLOSE",
        last_maker_id="maker-1",
    )
    assert result == FindingStatus.CLOSED.value

def test_checker_cannot_close_open_finding():
    with pytest.raises(ValueError):
        validate_checker_decision(
            "OPEN", WorkflowActor("checker-1", "AUDIT_CHECKER"), "CLOSE",
            last_maker_id="maker-1",
        )

def test_checker_can_reopen_closed_finding():
    result = validate_checker_decision(
        "CLOSED", WorkflowActor("checker-1", "AUDIT_CHECKER"), "REOPEN",
        last_maker_id="maker-1",
    )
    assert result == FindingStatus.OPEN.value

def test_reopen_requires_closed_status():
    with pytest.raises(ValueError):
        validate_checker_decision(
            "RESPONDED", WorkflowActor("checker-1", "AUDIT_CHECKER"), "REOPEN",
            last_maker_id="maker-1",
        )

def test_review_requires_a_recorded_maker_response():
    with pytest.raises(ValueError):
        validate_checker_decision(
            "OPEN", WorkflowActor("checker-1", "AUDIT_CHECKER"), "RETURN",
            last_maker_id=None,
        )

def test_developer_can_submit_response():
    actor = WorkflowActor("developer-1", "HERON_DEVELOPER")
    assert validate_maker_response("OPEN", actor, "Developer response") == "RESPONDED"

def test_developer_can_review_another_users_response():
    actor = WorkflowActor("developer-2", "HERON_DEVELOPER")
    assert validate_checker_decision(
        "RESPONDED", actor, "CLOSE", last_maker_id="maker-1"
    ) == "CLOSED"

def test_developer_cannot_review_own_response():
    actor = WorkflowActor("developer-1", "HERON_DEVELOPER")
    with pytest.raises(PermissionError, match="Maker-checker"):
        validate_checker_decision(
            "RESPONDED", actor, "CLOSE", last_maker_id="developer-1"
        )

