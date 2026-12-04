"""Git Pull-Request Remediation Adapter operating on a local Git repository (R11, Section 19)."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Any

import yaml


class GitPullRequestAdapter:
    """Executes field-level YAML patch commits on a PR branch in a local Git repository."""

    def __init__(self, repo_dir: Path) -> None:
        self._repo = repo_dir
        self._lock = threading.Lock()

    def _git(self, *args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=self._repo,
            check=True,
            capture_output=True,
            text=True,
        )
        return res.stdout.strip()

    def _ensure_repo(self) -> None:
        self._repo.mkdir(parents=True, exist_ok=True)
        if not (self._repo / ".git").exists():
            self._git("init", "-b", "main")
            self._git("config", "user.name", "cha-bagan-ops-bot")
            self._git("config", "user.email", "cha-bagan-ops-bot@kolapata.example")
            manifest = self._repo / "destinationrules" / "ledger-service.yaml"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(
                yaml.safe_dump(
                    {
                        "apiVersion": "networking.istio.io/v1beta1",
                        "kind": "DestinationRule",
                        "metadata": {"name": "ledger-service"},
                        "spec": {
                            "host": "ledger-service",
                            "trafficPolicy": {
                                "connectionPool": {
                                    "tcp": {"maxConnections": 20},
                                    "http": {"http1MaxPendingRequests": 10},
                                }
                            },
                        },
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            self._git("add", ".")
            self._git("commit", "-m", "init: seed ledger-service DestinationRule")

    def dry_run(self, action: str, target: str, params: dict[str, Any]) -> dict[str, Any]:
        if not target or "*" in target:
            return {"ok": False, "reason": f"Invalid target '{target}'"}
        return {"ok": True, "mode": "git_pr", "action": action, "target": target, "params": params}

    def execute(self, action: str, target: str, params: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        if str(params.get("to_value", "")) == "0" or str(params.get("applied_value", "")) == "0":
            raise RuntimeError("Git PR CI check failed: maxConnections=0 violates schema policy")

        with self._lock:
            self._ensure_repo()

            safe_key = "".join(c if c.isalnum() or c in "-_" else "-" for c in idempotency_key)[:32]
            branch = f"ops-remediation/{safe_key}"
            self._git("checkout", "-B", branch, "main")

            rel_path = str(params.get("path") or "destinationrules/ledger-service.yaml")
            file_path = self._repo / rel_path
            file_path.parent.mkdir(parents=True, exist_ok=True)
            doc = yaml.safe_load(file_path.read_text(encoding="utf-8")) if file_path.exists() else {"spec": {"trafficPolicy": {"connectionPool": {"tcp": {}, "http": {}}}}}

            field = str(params.get("field") or "trafficPolicy.connectionPool.tcp.maxConnections")
            to_val = params.get("to_value", "200")
            try:
                typed_val: Any = int(str(to_val))
            except ValueError:
                typed_val = str(to_val)

            # Field-level update preserves sibling emergency settings (gitops-revert-conflict)
            parts = field.split(".")
            cursor = doc.setdefault("spec", {})
            for part in parts[:-1]:
                cursor = cursor.setdefault(part, {})
            cursor[parts[-1]] = typed_val

            file_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
            self._git("add", rel_path)
            if self._git("status", "--porcelain"):
                self._git("commit", "-m", f"ops: {action} {target} {field} -> {typed_val} [{idempotency_key}]")
            sha = self._git("rev-parse", "--short", "HEAD")
            self._git("checkout", "main")
            return {
                "adapter": "git_pr",
                "pr_branch": branch,
                "commit_sha": sha,
                "path": rel_path,
                "field": field,
                "to_value": typed_val,
                "preserved_emergency_records": params.get("preserved_emergency_records", []),
                "status": "pr_opened_and_ci_ready",
            }

    def compensate(self, step_record: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._ensure_repo()
            branch = step_record.get("result", {}).get("pr_branch")
            self._git("checkout", "main")
            if branch:
                subprocess.run(["git", "branch", "-D", branch], cwd=self._repo, check=False, capture_output=True)
            return {"adapter": "git_pr", "closed_branch": branch, "status": "pr_closed_compensated"}
