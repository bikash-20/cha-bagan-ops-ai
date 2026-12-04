"""Domain errors and Section 12 distinguishable HTTP/409 taxonomy."""

from __future__ import annotations


class DomainError(Exception):
    """Base error raised by domain_core and mapped at the driving adapter."""

    def __init__(self, code: str, message: str, detail: str, status_hint: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        self.status_hint = status_hint


class InvalidInputError(DomainError):
    def __init__(self, message: str, detail: str) -> None:
        super().__init__("INVALID_INPUT", message, detail, status_hint=422)


class RecordNotFoundError(DomainError):
    def __init__(self, record_type: str, record_id: str) -> None:
        super().__init__(
            "RECORD_NOT_FOUND",
            f"{record_type} '{record_id}' was not found",
            f"Verify {record_type} identifier '{record_id}'; unknown identifiers are never coerced.",
            status_hint=404,
        )


class ForbiddenRoleError(DomainError):
    def __init__(self, permission: str, required_roles: str) -> None:
        super().__init__(
            "FORBIDDEN_ROLE",
            f"Caller lacks permission: {permission}",
            f"Permission '{permission}' is held by role(s): {required_roles}.",
            status_hint=403,
        )


class MissingApprovalError(DomainError):
    def __init__(self, approver_role: str, current_status: str) -> None:
        super().__init__(
            "MISSING_APPROVAL",
            "Action requires human approval before execution",
            f"Approval missing; requires {approver_role}. Prior state '{current_status}' retained.",
            status_hint=409,
        )


class InvalidStateTransitionError(DomainError):
    def __init__(self, current_status: str, target_status: str) -> None:
        super().__init__(
            "INVALID_STATE_TRANSITION",
            f"Cannot transition from '{current_status}' to '{target_status}'",
            f"Current status is '{current_status}'; prior state retained.",
            status_hint=409,
        )


class RecentHumanChangeError(DomainError):
    def __init__(self, author: str, committed_at: str, age_minutes: int, current_status: str) -> None:
        super().__init__(
            "RECENT_HUMAN_CHANGE",
            "Target was changed by an identified human principal within 30 minutes",
            (
                f"Changed by {author} at {committed_at} ({age_minutes}m ago). "
                f"Incident remains in '{current_status}'; submit human approval or review."
            ),
            status_hint=409,
        )


class ControllerContentionError(DomainError):
    def __init__(self, controller: str, path: str, current_status: str) -> None:
        super().__init__(
            "CONTROLLER_CONTENTION",
            f"Self-healing controller '{controller}' owns '{path}'",
            (
                f"Out-of-band change will be reverted by {controller} on {path}. "
                f"Incident remains in '{current_status}'; route via GitOps PR Saga or hold."
            ),
            status_hint=409,
        )


class VerificationRequiredError(DomainError):
    def __init__(self, incident_id: str, current_status: str) -> None:
        super().__init__(
            "VERIFICATION_REQUIRED",
            f"Cannot close incident '{incident_id}' without verified recovery",
            (
                f"Incident is in '{current_status}'. Record verified SLI recovery in "
                "VERIFYING before closing."
            ),
            status_hint=409,
        )
