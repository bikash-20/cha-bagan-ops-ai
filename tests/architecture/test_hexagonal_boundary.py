"""Architecture boundary enforcement test (Section 19).

Fails the build if any module in `domain_core` or `ports` imports an adapter,
web framework, database driver, HTTP client, LLM SDK, Git, Kubernetes, or
telemetry client library.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CORE_PACKAGES = (ROOT / "src" / "domain_core", ROOT / "src" / "ports")

ALLOWED_INTERNAL_ROOTS = {"domain_core", "ports"}
FORBIDDEN_IMPORTS = {
    "fastapi",
    "starlette",
    "pydantic",
    "uvicorn",
    "sqlalchemy",
    "psycopg",
    "psycopg2",
    "sqlite3",
    "alembic",
    "httpx",
    "requests",
    "urllib",
    "aiohttp",
    "openai",
    "anthropic",
    "ollama",
    "litellm",
    "langchain",
    "prometheus_client",
    "opentelemetry",
    "git",
    "kubernetes",
    "yaml",
    "jwt",
    "adapters",
    "api",
    "worker",
}


def find_violations_in_source(source: str, filename: str = "<memory>") -> list[str]:
    """Return human-readable import violations for one Python source string."""
    tree = ast.parse(source, filename=filename)
    violations: list[str] = []
    stdlib = set(sys.stdlib_module_names)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                if top in FORBIDDEN_IMPORTS or (top not in stdlib and top not in ALLOWED_INTERNAL_ROOTS):
                    violations.append(f"{filename}:{node.lineno}: forbidden import '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                continue
            if node.module:
                top = node.module.split(".", 1)[0]
                if top in FORBIDDEN_IMPORTS or (top not in stdlib and top not in ALLOWED_INTERNAL_ROOTS):
                    violations.append(f"{filename}:{node.lineno}: forbidden from-import '{node.module}'")
    return violations


def test_domain_core_and_ports_have_zero_infra_imports() -> None:
    violations: list[str] = []
    py_files = [p for pkg in CORE_PACKAGES for p in sorted(pkg.rglob("*.py"))]
    assert py_files, "Expected Python modules under src/domain_core and src/ports"

    for path in py_files:
        rel = path.relative_to(ROOT)
        violations.extend(find_violations_in_source(path.read_text(encoding="utf-8"), str(rel)))

    assert not violations, "Hexagonal boundary violation(s) detected:\n" + "\n".join(violations)


def test_boundary_detector_catches_forbidden_imports() -> None:
    sample = "import fastapi\nfrom adapters.persistence import PostgresAuditStore\n"
    found = find_violations_in_source(sample, "synthetic_violation.py")
    assert len(found) == 2
