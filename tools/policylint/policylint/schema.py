"""Static checks on a single policy file: shape, allowed values and references.

These run on every pull request and catch mistakes that Terraform would only
find at plan time, or that Graph would accept but that are almost certainly
wrong (an unknown key that is silently ignored, or a block-everyone policy).
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from .config import RepoConfig
from .findings import Finding, Severity

STATES = {"report-only", "enabled", "disabled"}
CLIENT_APP_TYPES = {"all", "browser", "mobileAppsAndDesktopClients", "exchangeActiveSync", "other"}
BUILT_IN_CONTROLS = {
    "block",
    "mfa",
    "compliantDevice",
    "domainJoinedDevice",
    "approvedApplication",
    "compliantApplication",
    "passwordChange",
}
RISK_LEVELS = {"low", "medium", "high", "none"}
PLATFORMS = {"all", "android", "iOS", "windows", "macOS", "linux", "windowsPhone"}
SPECIAL_USERS = {"All", "None", "GuestsOrExternalUsers"}
SPECIAL_APPS = {"All", "None", "Office365", "MicrosoftAdminPortals"}
BUILTIN_LOCATIONS = {"All", "AllTrusted"}

GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")
POLICY_ID = re.compile(r"^CA\d{3}$")

TOP_LEVEL_KEYS = {"id", "name", "state", "description", "conditions", "grant", "session"}
CONDITION_KEYS = {
    "users",
    "applications",
    "client_app_types",
    "locations",
    "platforms",
    "sign_in_risk_levels",
    "user_risk_levels",
}
USER_KEYS = {
    "include_users",
    "include_groups",
    "include_roles",
    "exclude_users",
    "exclude_groups",
    "exclude_roles",
}
APP_KEYS = {"include", "exclude", "user_actions"}
LOCATION_KEYS = {"include", "exclude"}
PLATFORM_KEYS = {"include", "exclude"}
GRANT_KEYS = {"operator", "controls", "authentication_strength"}
SESSION_KEYS = {"sign_in_frequency_hours", "persistent_browser"}


class _Checker:
    def __init__(self, path: str, cfg: RepoConfig) -> None:
        self.path = path
        self.cfg = cfg
        self.findings: list[Finding] = []

    def error(self, rule: str, msg: str) -> None:
        self.findings.append(Finding(Severity.ERROR, self.path, msg, rule))

    def warn(self, rule: str, msg: str) -> None:
        self.findings.append(Finding(Severity.WARNING, self.path, msg, rule))

    def keys(self, obj: Any, allowed: set[str], where: str) -> dict[str, Any]:
        if not isinstance(obj, dict):
            self.error("schema", f"{where} must be a mapping")
            return {}
        for k in sorted(set(obj) - allowed):
            self.error("schema", f"unknown key '{k}' in {where} (allowed: {', '.join(sorted(allowed))})")
        return obj

    def str_list(self, obj: dict[str, Any], key: str, where: str) -> list[str]:
        val = obj.get(key, [])
        if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
            self.error("schema", f"{where}.{key} must be a list of strings")
            return []
        return val

    def subset(self, values: list[str], allowed: set[str], where: str, rule: str = "schema") -> None:
        for v in values:
            if v not in allowed:
                self.error(rule, f"{where}: unknown value '{v}' (allowed: {', '.join(sorted(allowed))})")


def check_policy(path: str, doc: Any, cfg: RepoConfig) -> list[Finding]:
    c = _Checker(path, cfg)
    doc = c.keys(doc, TOP_LEVEL_KEYS, "policy")
    if not doc:
        return c.findings

    for required in ("id", "name", "state", "description", "conditions", "grant"):
        if required not in doc:
            c.error("schema", f"missing required key '{required}'")

    pid = doc.get("id", "")
    if pid and not POLICY_ID.match(str(pid)):
        c.error("naming", f"id '{pid}' must look like CA001")
    if pid and not PurePosixPath(path).name.startswith(f"{pid}-"):
        c.error("naming", f"file name must start with '{pid}-'")

    if "state" in doc and doc["state"] not in STATES:
        c.error("schema", f"state '{doc['state']}' must be one of {', '.join(sorted(STATES))}")

    _check_conditions(c, doc.get("conditions"))
    _check_grant(c, doc.get("grant"))
    if "session" in doc:
        _check_session(c, doc["session"])
    _check_blast_radius(c, doc)
    return c.findings


def _check_conditions(c: _Checker, cond: Any) -> None:
    if cond is None:
        return
    cond = c.keys(cond, CONDITION_KEYS, "conditions")

    # Users
    users = c.keys(cond.get("users", {}), USER_KEYS, "conditions.users")
    if not any(users.get(k) for k in ("include_users", "include_groups", "include_roles")):
        c.error("schema", "conditions.users needs at least one of include_users, include_groups, include_roles")
    for v in c.str_list(users, "include_users", "conditions.users"):
        if v not in SPECIAL_USERS and not GUID.match(v):
            c.error("reference", f"include_users: '{v}' must be All, None, GuestsOrExternalUsers or an object ID")
        if v in c.cfg.break_glass_object_ids:
            c.error("break-glass", f"include_users targets break-glass account {v}")
    for v in c.str_list(users, "exclude_users", "conditions.users"):
        if not GUID.match(v):
            c.error("reference", f"exclude_users: '{v}' must be an object ID")
    for key in ("include_groups", "exclude_groups"):
        c.subset(c.str_list(users, key, "conditions.users"), c.cfg.groups, f"conditions.users.{key}", "reference")
    for key in ("include_roles", "exclude_roles"):
        c.subset(c.str_list(users, key, "conditions.users"), c.cfg.directory_roles, f"conditions.users.{key}", "reference")

    # Applications
    apps = c.keys(cond.get("applications", {}), APP_KEYS, "conditions.applications")
    include = c.str_list(apps, "include", "conditions.applications")
    actions = c.str_list(apps, "user_actions", "conditions.applications")
    if bool(include) == bool(actions):
        c.error("schema", "conditions.applications needs exactly one of 'include' or 'user_actions'")
    for key in ("include", "exclude"):
        for v in c.str_list(apps, key, "conditions.applications"):
            if v not in SPECIAL_APPS and v not in c.cfg.applications and not GUID.match(v):
                c.error("reference", f"conditions.applications.{key}: unknown app '{v}' (add it to config/catalog.yaml)")
    c.subset(actions, c.cfg.user_actions, "conditions.applications.user_actions", "reference")

    # Client apps
    if "client_app_types" not in cond:
        c.error("schema", "conditions.client_app_types is required")
    cat = c.str_list(cond, "client_app_types", "conditions")
    c.subset(cat, CLIENT_APP_TYPES, "conditions.client_app_types")
    if "all" in cat and len(cat) > 1:
        c.error("schema", "client_app_types 'all' cannot be combined with other values")

    # Locations
    if "locations" in cond:
        loc = c.keys(cond["locations"], LOCATION_KEYS, "conditions.locations")
        if not loc.get("include"):
            c.error("schema", "conditions.locations.include is required when locations is set")
        for key in ("include", "exclude"):
            c.subset(
                c.str_list(loc, key, "conditions.locations"),
                c.cfg.named_locations | BUILTIN_LOCATIONS,
                f"conditions.locations.{key}",
                "reference",
            )

    # Platforms
    if "platforms" in cond:
        plat = c.keys(cond["platforms"], PLATFORM_KEYS, "conditions.platforms")
        if not plat.get("include"):
            c.error("schema", "conditions.platforms.include is required when platforms is set")
        for key in ("include", "exclude"):
            c.subset(c.str_list(plat, key, "conditions.platforms"), PLATFORMS, f"conditions.platforms.{key}")

    for key in ("sign_in_risk_levels", "user_risk_levels"):
        c.subset(c.str_list(cond, key, "conditions"), RISK_LEVELS, f"conditions.{key}")


def _check_grant(c: _Checker, grant: Any) -> None:
    if grant is None:
        return
    grant = c.keys(grant, GRANT_KEYS, "grant")
    if grant.get("operator", "OR") not in ("OR", "AND"):
        c.error("schema", "grant.operator must be OR or AND")
    controls = c.str_list(grant, "controls", "grant")
    c.subset(controls, BUILT_IN_CONTROLS, "grant.controls")
    strength = grant.get("authentication_strength")
    if strength is not None and strength not in c.cfg.authentication_strengths:
        c.error("reference", f"grant.authentication_strength: unknown strength '{strength}'")
    if not controls and strength is None:
        c.error("schema", "grant needs 'controls' or 'authentication_strength'")
    if "block" in controls and (len(controls) > 1 or strength is not None):
        c.error("schema", "'block' cannot be combined with other grant controls")
    if "mfa" in controls and strength is not None:
        c.error("schema", "'mfa' and 'authentication_strength' cannot both be set; Graph rejects this")


def _check_session(c: _Checker, session: Any) -> None:
    session = c.keys(session, SESSION_KEYS, "session")
    hours = session.get("sign_in_frequency_hours")
    if hours is not None and (not isinstance(hours, int) or not 1 <= hours <= 23):
        c.error("schema", "session.sign_in_frequency_hours must be an integer from 1 to 23")
    pb = session.get("persistent_browser")
    if pb is not None and pb not in ("always", "never"):
        c.error("schema", "session.persistent_browser must be 'always' or 'never'")


def _check_blast_radius(c: _Checker, doc: dict[str, Any]) -> None:
    """Refuse the classic tenant lockout: block all users on all apps with nothing narrowing it."""
    cond = doc.get("conditions") or {}
    if not isinstance(cond, dict):
        return
    users = cond.get("users") or {}
    apps = cond.get("applications") or {}
    grant = doc.get("grant") or {}
    if not all(isinstance(x, dict) for x in (users, apps, grant)):
        return
    narrowing = any(
        cond.get(k) for k in ("locations", "platforms", "sign_in_risk_levels", "user_risk_levels")
    ) or set(cond.get("client_app_types") or []) - {"all"}
    if (
        "All" in (users.get("include_users") or [])
        and "All" in (apps.get("include") or [])
        and "block" in (grant.get("controls") or [])
        and not narrowing
    ):
        c.error(
            "blast-radius",
            "blocks all users from all apps with no location, platform, risk or client-app "
            "condition. This locks out the whole tenant except break-glass.",
        )


def check_repo(cfg: RepoConfig) -> list[Finding]:
    findings: list[Finding] = []
    seen: dict[str, str] = {}
    for path, doc in cfg.policies.items():
        findings.extend(check_policy(path, doc, cfg))
        pid = doc.get("id") if isinstance(doc, dict) else None
        if pid in seen:
            findings.append(Finding(Severity.ERROR, path, f"duplicate id {pid} (also in {seen[pid]})", "naming"))
        elif pid:
            seen[pid] = path
    if len(cfg.break_glass_object_ids) < 2:
        findings.append(
            Finding(Severity.WARNING, "config/break-glass.yaml", "configure at least two break-glass accounts", "break-glass")
        )
    for oid in cfg.break_glass_object_ids:
        if not GUID.match(str(oid)):
            findings.append(Finding(Severity.ERROR, "config/break-glass.yaml", f"'{oid}' is not an object ID", "break-glass"))
    return findings
