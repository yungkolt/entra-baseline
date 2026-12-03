from __future__ import annotations

import enum
from dataclasses import dataclass


class Severity(enum.Enum):
    ERROR = "error"
    WARNING = "warning"
    NOTICE = "notice"


@dataclass(frozen=True)
class Finding:
    severity: Severity
    file: str
    message: str
    rule: str

    def github_annotation(self) -> str:
        """Format as a GitHub Actions workflow command so it shows on the PR diff."""
        msg = self.message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return f"::{self.severity.value} file={self.file},title=policylint/{self.rule}::{msg}"

    def plain(self) -> str:
        return f"{self.severity.value.upper():8} {self.file}: [{self.rule}] {self.message}"
