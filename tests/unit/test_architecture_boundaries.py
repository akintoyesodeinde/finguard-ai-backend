"""Verify Clean Architecture dependency inversion boundaries (domain layer stays framework-free)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

FORBIDDEN_DOMAIN_IMPORTS = {"fastapi", "sqlalchemy", "boto3", "redis", "celery", "httpx", "starlette"}


@pytest.mark.unit
def test_domain_layers_have_zero_framework_imports() -> None:
    """Backend domain modules must never import FastAPI, SQLAlchemy, AWS SDK, or infrastructure."""
    modules_dir = Path("app/modules")
    domain_files = list(modules_dir.glob("*/domain/*.py"))
    assert domain_files, "Expected domain layer files in app/modules/*/domain/"

    violations: list[str] = []
    for py_file in domain_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in FORBIDDEN_DOMAIN_IMPORTS:
                        violations.append(f"{py_file}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_DOMAIN_IMPORTS:
                    violations.append(f"{py_file}: from {node.module} import ...")

    assert not violations, f"Clean Architecture domain boundary violations: {violations}"
