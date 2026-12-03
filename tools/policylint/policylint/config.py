"""Loads the repository's YAML config: policies, groups, locations, catalog."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class RepoConfig:
    groups: set[str]
    named_locations: set[str]
    directory_roles: set[str]
    applications: set[str]
    user_actions: set[str]
    authentication_strengths: set[str]
    break_glass_object_ids: list[str]
    # Policy file path (relative to repo root) -> parsed document
    policies: dict[str, dict[str, Any]] = field(default_factory=dict)


def load_yaml(text: str) -> Any:
    return yaml.safe_load(text)


def load_repo(root: Path) -> RepoConfig:
    cfg = root / "config"
    catalog = load_yaml((cfg / "catalog.yaml").read_text())
    groups = load_yaml((cfg / "groups.yaml").read_text())["groups"]
    locations = load_yaml((cfg / "named-locations.yaml").read_text())["named_locations"]
    break_glass = load_yaml((cfg / "break-glass.yaml").read_text())["break_glass_object_ids"]

    policies: dict[str, dict[str, Any]] = {}
    for path in sorted((root / "policies").glob("*.yaml")):
        policies[path.relative_to(root).as_posix()] = load_yaml(path.read_text())

    return RepoConfig(
        groups=set(groups),
        named_locations=set(locations),
        directory_roles=set(catalog["directory_roles"]),
        applications=set(catalog["applications"]),
        user_actions=set(catalog["user_actions"]),
        authentication_strengths=set(catalog["authentication_strengths"]),
        break_glass_object_ids=list(break_glass),
        policies=policies,
    )
