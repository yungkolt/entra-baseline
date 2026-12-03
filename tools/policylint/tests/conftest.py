from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
DAY = 86_400
NOW = 1_800_000_000  # fixed "now" so soak maths is deterministic


def policy(pid: str = "CA900", state: str = "report-only", **overrides) -> dict:
    doc = {
        "id": pid,
        "name": "Test policy",
        "state": state,
        "description": "Test.",
        "conditions": {
            "users": {"include_groups": ["all-members"]},
            "applications": {"include": ["All"]},
            "client_app_types": ["all"],
        },
        "grant": {"operator": "OR", "controls": ["mfa"]},
    }
    doc.update(overrides)
    return doc


class TempRepo:
    """A git repo with the real config/ and an empty policies/ directory."""

    def __init__(self, path: Path) -> None:
        self.path = path
        shutil.copytree(REPO_ROOT / "config", path / "config")
        (path / "policies").mkdir()
        (path / "policies" / ".gitkeep").touch()
        self.git("init", "-q", "-b", "main")
        self.commit("initial", at=NOW - 100 * DAY)

    def git(self, *args: str, env: dict | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **(env or {})},
        ).stdout

    def write(self, doc: dict, name: str | None = None) -> str:
        name = name or f"{doc['id']}-test.yaml"
        (self.path / "policies" / name).write_text(yaml.safe_dump(doc, sort_keys=False))
        return f"policies/{name}"

    def remove(self, name: str) -> None:
        (self.path / "policies" / name).unlink()

    def commit(self, msg: str, at: int) -> None:
        stamp = f"@{at} +0000"
        self.git("add", "-A")
        self.git(
            "-c", "user.name=test", "-c", "user.email=test@example.com",
            "commit", "-q", "--allow-empty", "-m", msg,
            env={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
        )


@pytest.fixture
def repo(tmp_path: Path) -> TempRepo:
    return TempRepo(tmp_path)
