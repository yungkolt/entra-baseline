from __future__ import annotations

from policylint.config import load_repo
from policylint.findings import Severity
from policylint.schema import check_policy, check_repo

from conftest import REPO_ROOT, policy


def errors(doc, path="policies/CA900-test.yaml"):
    cfg = load_repo(REPO_ROOT)
    return [f for f in check_policy(path, doc, cfg) if f.severity is Severity.ERROR]


def rules(doc, **kw):
    return {f.rule for f in errors(doc, **kw)}


def test_repository_policies_are_clean():
    cfg = load_repo(REPO_ROOT)
    found = [f for f in check_repo(cfg) if f.severity is Severity.ERROR]
    assert found == [], "\n".join(f.plain() for f in found)


def test_valid_policy_has_no_errors():
    assert errors(policy()) == []


def test_unknown_key_is_rejected():
    doc = policy()
    doc["conditions"]["users"]["exclude_group"] = ["ca-pilot"]  # typo of exclude_groups
    msgs = [f.message for f in errors(doc)]
    assert any("unknown key 'exclude_group'" in m for m in msgs)


def test_unknown_group_reference():
    doc = policy()
    doc["conditions"]["users"]["include_groups"] = ["no-such-group"]
    assert "reference" in rules(doc)


def test_unknown_role_reference():
    doc = policy()
    doc["conditions"]["users"] = {"include_roles": ["Global Admin"]}
    assert "reference" in rules(doc)


def test_unknown_named_location():
    doc = policy()
    doc["conditions"]["locations"] = {"include": ["All"], "exclude": ["office-wifi"]}
    assert "reference" in rules(doc)


def test_bad_state():
    assert "schema" in rules(policy(state="on"))


def test_file_name_must_match_id():
    assert "naming" in rules(policy(), path="policies/CA123-wrong.yaml")


def test_block_cannot_combine_with_other_controls():
    doc = policy(grant={"controls": ["block", "mfa"]})
    assert "schema" in rules(doc)


def test_mfa_and_authentication_strength_conflict():
    doc = policy(grant={"controls": ["mfa"], "authentication_strength": "mfa"})
    assert "schema" in rules(doc)


def test_apps_and_user_actions_are_mutually_exclusive():
    doc = policy()
    doc["conditions"]["applications"] = {"include": ["All"], "user_actions": ["registerSecurityInformation"]}
    assert "schema" in rules(doc)


def test_tenant_lockout_is_refused():
    doc = policy(grant={"controls": ["block"]})
    doc["conditions"]["users"] = {"include_users": ["All"]}
    assert "blast-radius" in rules(doc)


def test_block_all_is_fine_when_narrowed_by_location():
    doc = policy(grant={"controls": ["block"]})
    doc["conditions"]["users"] = {"include_users": ["All"]}
    doc["conditions"]["locations"] = {"include": ["All"], "exclude": ["allowed-countries"]}
    assert errors(doc) == []


def test_targeting_break_glass_is_refused():
    cfg = load_repo(REPO_ROOT)
    doc = policy()
    doc["conditions"]["users"] = {"include_users": [cfg.break_glass_object_ids[0]]}
    assert "break-glass" in rules(doc)


def test_sign_in_frequency_bounds():
    assert "schema" in rules(policy(session={"sign_in_frequency_hours": 48}))
