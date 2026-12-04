"""Local HS256 JWT authentication and 6 seeded personas with 2-role quick toggle (Section 2, Section 12)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from domain_core.errors import DomainError, ForbiddenRoleError

JWT_SECRET = os.getenv("JWT_SECRET", "cha-bagan-ops-local-dev-secret-key-min-32b")
JWT_ALG = "HS256"


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: str
    email: str
    display_name: str
    role: str
    team: str
    allowed_services: tuple[str, ...]
    quick_toggle: bool = False


SEEDED_PERSONAS: dict[str, Principal] = {
    "sre-oncall": Principal(
        user_id="usr-sre-01",
        email="nadia.islam@kolapata.example",
        display_name="Nadia Islam (On-Call SRE)",
        role="SRE_ONCALL",
        team="TEAM-PLATFORM",
        allowed_services=("payments-api", "ledger-service", "kyc-service", "fx-rates-service", "gateway-edge"),
        quick_toggle=True,
    ),
    "ledger-owner": Principal(
        user_id="usr-own-01",
        email="farhana.akter@kolapata.example",
        display_name="Farhana Akter (Ledger Service Owner)",
        role="SERVICE_OWNER",
        team="TEAM-LEDGER",
        allowed_services=("ledger-service",),
        quick_toggle=True,
    ),
    "platform-mesh": Principal(
        user_id="usr-plt-01",
        email="rakib.hasan@kolapata.example",
        display_name="Rakib Hasan (Platform & GitOps Engineer)",
        role="PLATFORM_ENGINEER",
        team="TEAM-PLATFORM",
        allowed_services=("payments-api", "ledger-service", "kyc-service", "fx-rates-service", "gateway-edge"),
    ),
    "payments-owner": Principal(
        user_id="usr-own-02",
        email="tanvir.ahmed@kolapata.example",
        display_name="Tanvir Ahmed (Payments Service Owner)",
        role="SERVICE_OWNER",
        team="TEAM-PAYMENTS",
        allowed_services=("payments-api",),
    ),
    "eng-manager": Principal(
        user_id="usr-mgr-01",
        email="sabbir.r@kolapata.example",
        display_name="Sabbir Rahman (Engineering Manager)",
        role="ENGINEERING_MANAGER",
        team="TEAM-LEADERSHIP",
        allowed_services=(),
    ),
    "admin-ops": Principal(
        user_id="usr-adm-01",
        email="ops-admin@kolapata.example",
        display_name="Platform Admin",
        role="PLATFORM_ADMIN",
        team="TEAM-PLATFORM",
        allowed_services=("payments-api", "ledger-service", "kyc-service", "fx-rates-service", "gateway-edge"),
    ),
}


def issue_jwt(principal: Principal, expire_minutes: int = 120) -> tuple[str, str]:
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=expire_minutes)
    payload = {
        "sub": principal.user_id,
        "email": principal.email,
        "display_name": principal.display_name,
        "role": principal.role,
        "team": principal.team,
        "allowed_services": list(principal.allowed_services),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)
    return token, exp.isoformat()


def decode_jwt(authorization: str | None) -> Principal:
    if not authorization or not authorization.startswith("Bearer "):
        raise DomainError(
            "SESSION_EXPIRED",
            "Authentication required",
            "Provide a valid Bearer JWT via /api/v1/auth/demo-switch or /api/v1/auth/login.",
            status_hint=401,
        )
    token = authorization.split(" ", 1)[1].strip()
    try:
        claims: dict[str, Any] = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.PyJWTError as exc:
        raise DomainError(
            "SESSION_EXPIRED",
            "Session token invalid or expired",
            f"Re-authenticate to continue ({exc}).",
            status_hint=401,
        ) from exc

    return Principal(
        user_id=str(claims["sub"]),
        email=str(claims["email"]),
        display_name=str(claims["display_name"]),
        role=str(claims["role"]),
        team=str(claims["team"]),
        allowed_services=tuple(claims.get("allowed_services", [])),
    )


def require_roles(principal: Principal, allowed_roles: tuple[str, ...], permission: str) -> None:
    if principal.role not in allowed_roles:
        raise ForbiddenRoleError(permission=permission, required_roles=", ".join(allowed_roles))
