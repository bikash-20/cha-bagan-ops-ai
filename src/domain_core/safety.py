"""Chain-of-Responsibility Safety Gate (Figure 10, R4, R5, R11)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from domain_core.errors import (
    ControllerContentionError,
    DomainError,
    InvalidInputError,
    MissingApprovalError,
    RecentHumanChangeError,
)
from domain_core.models import (
    AutonomyLevel,
    ChangeEvent,
    IdempotencyClass,
    IncidentStatus,
    LadderLevel,
    SafetyGuardDecision,
)

AUTONOMOUS_L3_ALLOWLIST = {
    LadderLevel.RETRY_WITH_BACKOFF,
    LadderLevel.REFRESH,
    LadderLevel.CIRCUIT_BREAK,
}


@dataclass(frozen=True, slots=True)
class SafetyActionRequest:
    action: str
    ladder_level: LadderLevel
    target: str
    idempotency_key: str
    idempotency_class: IdempotencyClass
    reversible: bool
    blast_radius_services: tuple[str, ...]
    execution_mode: str = "out_of_band"  # out_of_band | git_pr | simulated


@dataclass(frozen=True, slots=True)
class SafetyContext:
    now_utc: datetime
    current_status: IncidentStatus
    autonomy_level: AutonomyLevel
    kill_switch: bool
    human_approved: bool
    target_change: ChangeEvent | None = None
    controllers: tuple[dict[str, Any], ...] = ()
    sync_windows: tuple[dict[str, Any], ...] = ()
    emergency_pattern: str = r"^EMERGENCY-"
    human_hold_minutes: int = 30
    approver_role: str = "SRE_ONCALL or PLATFORM_ENGINEER"


@dataclass(frozen=True, slots=True)
class SafetyEvaluation:
    allowed: bool
    requires_approval: bool
    blocking_guard: str | None
    blocking_reason: str | None
    decisions: tuple[SafetyGuardDecision, ...]
    error: DomainError | None = None


class SafetyGuard:
    """Base Chain-of-Responsibility link; subclasses add checks without modifying siblings."""

    name: str = "base"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:  # pragma: no cover
        return SafetyGuardDecision(self.name, True, "ok")

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        return DomainError("SAFETY_BLOCKED", decision.reason, str(decision.detail), status_hint=409)


def _has_active_deny_window(ctx: SafetyContext, controller_name: str) -> bool:
    for win in ctx.sync_windows:
        if (
            win.get("kind") == "deny"
            and win.get("active_at_end", True)
            and (not win.get("controller") or win.get("controller") == controller_name)
        ):
            return True
    return False


class HumanRecencyGuard(SafetyGuard):
    name = "human_recency"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        if ctx.human_approved or ctx.target_change is None:
            return SafetyGuardDecision(self.name, True, "no recent unapproved human change")
        author = ctx.target_change.author or ""
        is_human = bool(author) and not author.startswith(("ci-bot", "renovate", "cha-bagan-ops-bot", "unknown"))
        age = ctx.now_utc - ctx.target_change.occurred_at
        if is_human and age < timedelta(minutes=ctx.human_hold_minutes):
            mins = max(0, int(age.total_seconds() // 60))
            return SafetyGuardDecision(
                self.name,
                False,
                f"Target changed {mins}m ago by human principal {author}; auto-revert refused",
                {"author": author, "age_minutes": mins, "committed_at": ctx.target_change.occurred_at.isoformat()},
            )
        return SafetyGuardDecision(self.name, True, "human hold window clear")

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        d = decision.detail
        return RecentHumanChangeError(
            author=str(d.get("author", "human")),
            committed_at=str(d.get("committed_at", "")),
            age_minutes=int(d.get("age_minutes", 0)),
            current_status=ctx.current_status.value,
        )


class EmergencyRecordGuard(SafetyGuard):
    name = "emergency_record"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        if ctx.human_approved or ctx.target_change is None:
            return SafetyGuardDecision(self.name, True, "emergency check clear")
        ev = ctx.target_change
        if ev.is_emergency or bool(re.match(ctx.emergency_pattern, ev.message)) or bool(ev.change_record_id):
            return SafetyGuardDecision(
                self.name,
                False,
                f"Target matches emergency pattern/record ({ev.change_record_id or ev.message[:40]}); human approval required",
                {"author": ev.author or "human", "committed_at": ev.occurred_at.isoformat()},
            )
        return SafetyGuardDecision(self.name, True, "not an emergency change")

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        d = decision.detail
        return RecentHumanChangeError(
            author=str(d.get("author", "human")),
            committed_at=str(d.get("committed_at", "")),
            age_minutes=0,
            current_status=ctx.current_status.value,
        )


class SelfHealOwnershipGuard(SafetyGuard):
    name = "self_heal_ownership"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        if action_req.execution_mode == "git_pr":
            return SafetyGuardDecision(self.name, True, "Git PR Saga coordinates with GitOps rather than fighting out-of-band")
        for ctl in ctx.controllers:
            cname = str(ctl.get("name", "argocd"))
            cpath = str(ctl.get("path", "infra/mesh"))
            if ctl.get("self_heal") and not _has_active_deny_window(ctx, cname):
                return SafetyGuardDecision(
                    self.name,
                    False,
                    f"Self-healing controller '{cname}' owns '{cpath}' and will revert out-of-band patches",
                    {"controller": cname, "path": cpath},
                )
        return SafetyGuardDecision(self.name, True, "no active self-heal contention")

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        return ControllerContentionError(
            controller=str(decision.detail.get("controller", "argocd")),
            path=str(decision.detail.get("path", "infra/mesh")),
            current_status=ctx.current_status.value,
        )


class SyncWindowGuard(SafetyGuard):
    name = "sync_window"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        for ctl in ctx.controllers:
            cname = str(ctl.get("name", ""))
            if cname == "flux" and action_req.execution_mode == "out_of_band":
                interval = str(ctl.get("interval", "10m"))
                return SafetyGuardDecision(
                    self.name,
                    False,
                    f"Flux Kustomization reconciles on {interval} interval and will silently revert out-of-band patches",
                    {"controller": "flux", "path": ctl.get("path", "infra/mesh"), "interval": interval},
                )
            if ctl.get("self_heal") and _has_active_deny_window(ctx, cname):
                return SafetyGuardDecision(
                    self.name,
                    True,
                    f"Active deny sync window blocks {cname} self-heal; out-of-band change will not be reverted",
                )
        return SafetyGuardDecision(self.name, True, "sync window check passed")

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        return ControllerContentionError(
            controller=str(decision.detail.get("controller", "flux")),
            path=str(decision.detail.get("path", "infra/mesh")),
            current_status=ctx.current_status.value,
        )


class IdempotencyGuard(SafetyGuard):
    name = "idempotency"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        if not action_req.idempotency_key.strip():
            return SafetyGuardDecision(self.name, False, "Action requires a non-empty idempotency_key")
        if not action_req.reversible:
            return SafetyGuardDecision(self.name, False, "Irreversible action refused without explicit override")
        return SafetyGuardDecision(self.name, True, "idempotency_key & reversibility verified")

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        return InvalidInputError("Invalid remediation safety contract", decision.reason)


class BlastRadiusGuard(SafetyGuard):
    name = "blast_radius"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        if not action_req.blast_radius_services:
            return SafetyGuardDecision(self.name, False, "Action lacks measured blast radius")
        return SafetyGuardDecision(
            self.name,
            True,
            f"blast radius bounded to {len(action_req.blast_radius_services)} service(s)",
        )


class AutonomyLevelGuard(SafetyGuard):
    name = "autonomy_level"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        if ctx.kill_switch or ctx.autonomy_level == AutonomyLevel.L0:
            return SafetyGuardDecision(self.name, False, "Kill switch / L0 Observe active: all execution blocked")
        if ctx.autonomy_level == AutonomyLevel.L3:
            if (
                action_req.idempotency_class == IdempotencyClass.IDEMPOTENT
                and action_req.reversible
                and action_req.ladder_level in AUTONOMOUS_L3_ALLOWLIST
            ):
                return SafetyGuardDecision(self.name, True, "L3 allowlisted idempotent reversible action")
            if not ctx.human_approved:
                return SafetyGuardDecision(self.name, False, f"Action '{action_req.action}' exceeds L3 autonomous allowlist")
        return SafetyGuardDecision(self.name, True, f"autonomy level {ctx.autonomy_level.value} checked")

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        if ctx.kill_switch or ctx.autonomy_level == AutonomyLevel.L0:
            return DomainError(
                "KILL_SWITCH_ACTIVE",
                "Kill Switch active (L0 Observe)",
                "All incidents are pinned to L0 Observe until Kill Switch is deactivated.",
                status_hint=409,
            )
        return MissingApprovalError(ctx.approver_role, ctx.current_status.value)


class ApprovalGuard(SafetyGuard):
    name = "approval"

    def check(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyGuardDecision:
        can_auto = (
            not ctx.kill_switch
            and ctx.autonomy_level == AutonomyLevel.L3
            and action_req.ladder_level in AUTONOMOUS_L3_ALLOWLIST
            and action_req.idempotency_class == IdempotencyClass.IDEMPOTENT
            and action_req.reversible
            and action_req.execution_mode != "git_pr"
        )
        if can_auto or ctx.human_approved:
            return SafetyGuardDecision(self.name, True, "approval satisfied")
        return SafetyGuardDecision(
            self.name,
            False,
            f"Action '{action_req.action}' requires human approval ({ctx.approver_role})",
        )

    def to_error(self, decision: SafetyGuardDecision, action_req: SafetyActionRequest, ctx: SafetyContext) -> DomainError:
        return MissingApprovalError(ctx.approver_role, ctx.current_status.value)


class SafetyChain:
    """Ordered Chain of Responsibility evaluating every guard and recording exact blockers."""

    def __init__(self, guards: tuple[SafetyGuard, ...]) -> None:
        self._guards = guards

    @classmethod
    def default(cls) -> SafetyChain:
        return cls(
            (
                HumanRecencyGuard(),
                EmergencyRecordGuard(),
                SelfHealOwnershipGuard(),
                SyncWindowGuard(),
                IdempotencyGuard(),
                BlastRadiusGuard(),
                AutonomyLevelGuard(),
                ApprovalGuard(),
            )
        )

    def with_guard(self, guard: SafetyGuard) -> SafetyChain:
        """Append a new guard without modifying existing guards."""
        return SafetyChain((*self._guards, guard))

    def evaluate(self, action_req: SafetyActionRequest, ctx: SafetyContext) -> SafetyEvaluation:
        decisions: list[SafetyGuardDecision] = []
        for guard in self._guards:
            dec = guard.check(action_req, ctx)
            decisions.append(dec)
            if not dec.passed:
                err = guard.to_error(dec, action_req, ctx)
                req_appr = isinstance(err, (MissingApprovalError, RecentHumanChangeError))
                return SafetyEvaluation(
                    allowed=False,
                    requires_approval=req_appr,
                    blocking_guard=guard.name,
                    blocking_reason=dec.reason,
                    decisions=tuple(decisions),
                    error=err,
                )
        return SafetyEvaluation(
            allowed=True,
            requires_approval=False,
            blocking_guard=None,
            blocking_reason=None,
            decisions=tuple(decisions),
            error=None,
        )
