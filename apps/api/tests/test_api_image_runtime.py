"""Production API image runtime contract (offline: the Dockerfile is parsed)."""

from __future__ import annotations

from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[3] / "infra" / "docker" / "api" / "Dockerfile"


def _production_cmd() -> str:
    """The runtime stage's CMD (the first CMD; the dev stage comes later)."""
    commands = [
        line
        for line in DOCKERFILE.read_text(encoding="utf-8").splitlines()
        if line.startswith("CMD ")
    ]
    assert commands, "the production image must define a CMD"
    return commands[0]


def test_the_production_api_runs_one_worker_until_redis_is_configured() -> None:
    """The login limiter is in-process unless REDIS_URL is set.

    A second worker would double the documented 10/min budget, and the optional
    redis dependency is not installed in this image (ADR 008).
    """
    cmd = _production_cmd()

    assert '"--workers", "1"' in cmd
    assert "REDIS_URL" not in cmd
