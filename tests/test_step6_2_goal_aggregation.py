"""Step 6.2 regression tests for honest goal completion & subtask aggregation."""

from __future__ import annotations

from task_orchestrator import (
    GoalOutcome,
    aggregate_goal_outcome,
    is_presentation_only_step,
)


def test_all_required_steps_succeed_and_verified():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": True, "verified": True},
            {"step_id": 1, "optional": False, "success": True, "verified": True},
        ]
    )
    assert res["goal_status"] == GoalOutcome.GOAL_COMPLETED.value
    assert res["action_success"] is True
    assert res["final_verification"] is True
    assert res["required_verified"] == 2


def test_required_step_failure_is_goal_failed():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": False, "verified": False},
        ]
    )
    assert res["goal_status"] == GoalOutcome.GOAL_FAILED.value
    assert res["action_success"] is False
    assert res["final_verification"] is False


def test_optional_step_failure_preserves_verified_core_goal():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": True, "verified": True},
            {"step_id": 1, "optional": True, "success": False, "verified": False},
        ]
    )
    assert res["goal_status"] == GoalOutcome.OPTIONAL_STEP_FAILED.value
    assert res["action_success"] is True
    assert res["final_verification"] is True
    assert res["optional_failed"] == 1


def test_required_success_without_verification_is_partial():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": True, "verified": False},
        ]
    )
    assert res["goal_status"] == GoalOutcome.PARTIALLY_COMPLETED.value
    assert res["action_success"] is False
    assert res["final_verification"] is False
    assert res["unverified_required"] == 1


def test_parallel_steps_out_of_order_aggregate_identically():
    a = aggregate_goal_outcome(
        [
            {"step_id": 1, "optional": True, "success": False, "verified": False},
            {"step_id": 0, "optional": False, "success": True, "verified": True},
        ]
    )
    b = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": True, "verified": True},
            {"step_id": 1, "optional": True, "success": False, "verified": False},
        ]
    )
    assert a == b


def test_dependency_failure_is_goal_failed():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": False, "verified": False},
            {"step_id": 1, "optional": False, "success": False, "verified": False},
        ]
    )
    assert res["goal_status"] == GoalOutcome.GOAL_FAILED.value
    assert res["action_success"] is False


def test_task_cancellation_overrides_partial_success():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": True, "verified": True},
            {"step_id": 1, "optional": False, "success": False, "verified": False, "cancelled": True},
        ]
    )
    assert res["goal_status"] == GoalOutcome.GOAL_CANCELLED.value
    assert res["action_success"] is False
    assert res["final_verification"] is False


def test_partial_completion_when_one_required_fails():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": True, "verified": True},
            {"step_id": 1, "optional": False, "success": False, "verified": False},
        ]
    )
    assert res["goal_status"] == GoalOutcome.PARTIALLY_COMPLETED.value
    assert res["action_success"] is False
    assert res["final_verification"] is False
    assert res["required_succeeded"] == 1
    assert res["required_failed"] == 1


def test_duplicate_completion_events_deduplicated_by_step_id():
    res = aggregate_goal_outcome(
        [
            {"step_id": 0, "optional": False, "success": True, "verified": True},
            {"step_id": 0, "optional": False, "success": True, "verified": True},
        ]
    )
    assert res["required_total"] == 1
    assert res["required_succeeded"] == 1
    assert res["goal_status"] == GoalOutcome.GOAL_COMPLETED.value


def test_presentation_only_step_detection_is_strict():
    assert is_presentation_only_step("show me the result") is True
    assert is_presentation_only_step("and tell me the output.") is True
    assert is_presentation_only_step("display the results") is True
    assert is_presentation_only_step("open Chrome and show me the weather") is False
    assert is_presentation_only_step("create a file and run it") is False
    assert is_presentation_only_step("") is False
