"""Change-control rules, comparing the pull request against its base branch.

The lifecycle of a Conditional Access policy:

    (new) --> report-only --> enabled
                  ^              |
                  +--------------+   demotion is always allowed (it's the rollback)

Rules:
  * A new policy must start in report-only (or disabled).
  * report-only -> enabled must be a *pure* promotion: the PR may only change
    `state` (and `description`). The config being enforced is then exactly
    the config that was watched in report-only.
  * The policy must have been report-only on the base branch, unchanged, for
    at least `soak_days` before it can be promoted. Editing it while in
    report-only restarts the clock.
  * disabled -> enabled is refused. It must go through report-only first.
  * Editing the conditions or grant of an already-enforced policy is refused,
    unless the same PR demotes it to report-only or the change has an explicit
    override (the `enforced-edit` PR label).

Overrides are deliberate, visible PR labels, so they show up in review and in
the audit trail.
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .config import load_yaml
from .findings import Finding, Severity

# Keys whose change does not alter what a policy enforces.
COSMETIC_KEYS = {"state", "description"}

SECONDS_PER_DAY = 86_400


@dataclass
class Overrides:
    allow_short_soak: bool = False
    allow_enforced_edit: bool = False


class Git:
    """Thin wrapper so tests can run against a throwaway repository."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _run(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout

    def policies_at(self, ref: str) -> dict[str, dict[str, Any]]:
        """Policy ID -> document, as of `ref`."""
        out: dict[str, dict[str, Any]] = {}
        try:
            self._run("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        except subprocess.CalledProcessError:
            raise SystemExit(f"policylint: base ref '{ref}' not found (is the checkout shallow? use fetch-depth: 0)")
        try:
            names = self._run("ls-tree", "--name-only", f"{ref}:policies").split()
        except subprocess.CalledProcessError:
            return out  # base has no policies/ yet, so every policy is new
        for name in names:
            if name.endswith(".yaml"):
                doc = load_yaml(self._run("show", f"{ref}:policies/{name}"))
                if isinstance(doc, dict) and "id" in doc:
                    doc["__path__"] = f"policies/{name}"
                    out[doc["id"]] = doc
        return out

    def history(self, ref: str, path: str) -> list[tuple[str, int]]:
        """(commit, unix time) for commits on `ref` touching `path`, newest first."""
        out = self._run("log", "--format=%H %ct", ref, "--", path)
        return [(h, int(t)) for h, t in (line.split() for line in out.splitlines() if line)]

    def show(self, ref: str, path: str) -> str | None:
        try:
            return self._run("show", f"{ref}:{path}")
        except subprocess.CalledProcessError:
            return None


def report_only_since(git: Git, ref: str, path: str, policy_id: str) -> int | None:
    """Unix time since which the policy has been report-only *with its current config* on `ref`.

    Any change to conditions or grant while in report-only restarts the clock,
    so the config being enforced is the config that was actually observed.
    """
    current_text = git.show(ref, path)
    current = load_yaml(current_text) if current_text else None
    if not isinstance(current, dict):
        return None

    since: int | None = None
    for commit, ts in git.history(ref, path):
        text = git.show(commit, path)
        doc = load_yaml(text) if text else None
        if (
            not isinstance(doc, dict)
            or doc.get("id") != policy_id
            or doc.get("state") != "report-only"
            or _strip(doc) != _strip(current)
        ):
            break
        since = ts
    return since


def _strip(doc: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if k not in COSMETIC_KEYS and not k.startswith("__")}


def check_changes(
    head: dict[str, tuple[str, dict[str, Any]]],
    git: Git,
    base_ref: str,
    soak_days: int,
    overrides: Overrides,
    now: Callable[[], float] = time.time,
) -> list[Finding]:
    """`head` maps policy ID -> (path, document) for the working tree."""
    findings: list[Finding] = []
    base = git.policies_at(base_ref)

    def add(sev: Severity, path: str, rule: str, msg: str) -> None:
        findings.append(Finding(sev, path, msg, rule))

    for pid, (path, new) in sorted(head.items()):
        new_state = new.get("state")
        old = base.get(pid)

        if old is None:
            if new_state == "enabled":
                add(Severity.ERROR, path, "report-only-first",
                    f"{pid} is new and must ship as 'report-only' first. Promote it in a later PR.")
            continue

        old_state = old.get("state")
        changed = _strip(old) != _strip(new)

        if old_state == new_state == "enabled" and changed:
            if overrides.allow_enforced_edit:
                add(Severity.WARNING, path, "enforced-edit",
                    f"{pid} is enforced and its conditions/grant changed (allowed by 'enforced-edit' label).")
            else:
                add(Severity.ERROR, path, "enforced-edit",
                    f"{pid} is enforced. Demote it to 'report-only' in this PR to change its "
                    "conditions or grant, or add the 'enforced-edit' label if it must change live.")

        elif old_state == "disabled" and new_state == "enabled":
            add(Severity.ERROR, path, "report-only-first",
                f"{pid} cannot go from disabled to enabled. Move it to 'report-only' first.")

        elif old_state == "report-only" and new_state == "enabled":
            if changed:
                add(Severity.ERROR, path, "pure-promotion",
                    f"{pid}: a promotion PR may only change 'state'. Ship the other changes in "
                    "report-only first, let them soak, then promote.")
            since = report_only_since(git, base_ref, old["__path__"], pid)
            age_days = (now() - since) / SECONDS_PER_DAY if since else 0.0
            if age_days < soak_days:
                msg = (f"{pid} has been report-only on {base_ref} for {age_days:.1f} days; "
                       f"the minimum soak is {soak_days}. Check its report-only results in the "
                       "sign-in logs before enforcing.")
                if overrides.allow_short_soak:
                    add(Severity.WARNING, path, "soak", msg + " (allowed by 'soak-override' label)")
                else:
                    add(Severity.ERROR, path, "soak", msg)
            else:
                add(Severity.NOTICE, path, "promotion",
                    f"{pid} promoted to enforce after {age_days:.0f} days in report-only.")

        elif old_state == "enabled" and new_state in ("report-only", "disabled"):
            add(Severity.NOTICE, path, "demotion", f"{pid} demoted from enabled to {new_state}.")

    for pid, old in sorted(base.items()):
        if pid not in head:
            sev = Severity.WARNING if old.get("state") == "enabled" else Severity.NOTICE
            add(sev, old["__path__"], "removed",
                f"{pid} ({old.get('state')}) is removed and will be deleted from the tenant.")

    return findings
