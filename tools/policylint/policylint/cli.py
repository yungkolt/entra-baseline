from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .config import load_repo
from .findings import Severity
from .promotion import Git, Overrides, check_changes
from .schema import check_repo


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="policylint",
        description="Validate Conditional Access policy files and enforce the report-only promotion workflow.",
    )
    p.add_argument("--root", type=Path, default=Path("."), help="repository root (default: .)")
    p.add_argument("--base-ref", help="git ref to compare against, e.g. origin/main. Omit to skip change-control rules.")
    p.add_argument("--soak-days", type=int, default=7, help="minimum days in report-only before promotion (default: 7)")
    p.add_argument("--allow-short-soak", action="store_true", help="downgrade soak violations to warnings")
    p.add_argument("--allow-enforced-edit", action="store_true", help="allow edits to enforced policies")
    args = p.parse_args(argv)

    root = args.root.resolve()
    cfg = load_repo(root)
    findings = check_repo(cfg)

    if args.base_ref:
        head = {
            doc["id"]: (path, doc)
            for path, doc in cfg.policies.items()
            if isinstance(doc, dict) and "id" in doc
        }
        findings += check_changes(
            head,
            Git(root),
            args.base_ref,
            args.soak_days,
            Overrides(args.allow_short_soak, args.allow_enforced_edit),
        )

    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    for f in findings:
        print(f.github_annotation() if in_actions else f.plain())

    errors = sum(f.severity is Severity.ERROR for f in findings)
    warnings = sum(f.severity is Severity.WARNING for f in findings)
    print(f"\npolicylint: {len(cfg.policies)} policies checked, {errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
