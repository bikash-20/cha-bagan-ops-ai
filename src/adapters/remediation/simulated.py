"""Simulated cluster remediation adapter implementing ports.driven.RemediationPort."""

from __future__ import annotations

from typing import Any


class SimulatedClusterAdapter:
    """Applies and compensates simulated mesh/cluster actions without touching a live k8s cluster."""

    def __init__(self) -> None:
        self.applied_log: list[dict[str, Any]] = []

    def dry_run(self, action: str, target: str, params: dict[str, Any]) -> dict[str, Any]:
        if not target or "*" in target:
            return {"ok": False, "reason": f"Invalid target '{target}'"}
        return {"ok": True, "mode": "simulated", "action": action, "target": target, "params": params}

    def execute(self, action: str, target: str, params: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        # Simulate broken prior revision (Scenario H: maxConnections=0 causes fatal panic)
        if str(params.get("to_value", "")) == "0" or str(params.get("applied_value", "")) == "0":
            raise RuntimeError(f"Simulated execution failed: target {target} panicked with maxConnections=0")

        rec = {
            "adapter": "simulated",
            "action": action,
            "target": target,
            "params": params,
            "idempotency_key": idempotency_key,
            "status": "applied",
        }
        self.applied_log.append(rec)
        return rec

    def compensate(self, step_record: dict[str, Any]) -> dict[str, Any]:
        comp = {
            "adapter": "simulated",
            "compensated_step": step_record.get("step"),
            "target": step_record.get("target"),
            "status": "reverted_in_simulation",
        }
        self.applied_log.append(comp)
        return comp
