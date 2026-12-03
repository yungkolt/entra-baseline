from __future__ import annotations

from policylint.findings import Severity
from policylint.promotion import Git, Overrides, check_changes, report_only_since

from conftest import DAY, NOW, policy


def run(repo, overrides=Overrides(), soak_days=7):
    head = {}
    import yaml

    for p in (repo.path / "policies").glob("*.yaml"):
        doc = yaml.safe_load(p.read_text())
        head[doc["id"]] = (f"policies/{p.name}", doc)
    return check_changes(head, Git(repo.path), "main", soak_days, overrides, now=lambda: NOW)


def by_rule(findings, severity=Severity.ERROR):
    return {f.rule for f in findings if f.severity is severity}


def test_new_policy_in_report_only_is_allowed(repo):
    repo.write(policy(state="report-only"))
    assert by_rule(run(repo)) == set()


def test_new_policy_enabled_is_refused(repo):
    repo.write(policy(state="enabled"))
    assert "report-only-first" in by_rule(run(repo))


def test_promotion_after_soak_is_allowed(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add CA900", at=NOW - 10 * DAY)
    repo.write(policy(state="enabled"))
    findings = run(repo)
    assert by_rule(findings) == set()
    assert "promotion" in by_rule(findings, Severity.NOTICE)


def test_promotion_before_soak_is_refused(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add CA900", at=NOW - 2 * DAY)
    repo.write(policy(state="enabled"))
    assert "soak" in by_rule(run(repo))


def test_short_soak_override_downgrades_to_warning(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add CA900", at=NOW - 2 * DAY)
    repo.write(policy(state="enabled"))
    findings = run(repo, Overrides(allow_short_soak=True))
    assert by_rule(findings) == set()
    assert "soak" in by_rule(findings, Severity.WARNING)


def test_soak_clock_restarts_when_report_only_config_changes(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add CA900", at=NOW - 30 * DAY)
    changed = policy(state="report-only")
    changed["conditions"]["client_app_types"] = ["browser"]
    repo.write(changed)
    repo.commit("tweak CA900", at=NOW - 1 * DAY)
    since = report_only_since(Git(repo.path), "main", "policies/CA900-test.yaml", "CA900")
    assert since == NOW - 1 * DAY
    repo.write({**changed, "state": "enabled"})
    assert "soak" in by_rule(run(repo))


def test_description_edit_does_not_restart_soak(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add CA900", at=NOW - 30 * DAY)
    repo.write(policy(state="report-only", description="Clarified wording."))
    repo.commit("docs", at=NOW - 1 * DAY)
    since = report_only_since(Git(repo.path), "main", "policies/CA900-test.yaml", "CA900")
    assert since == NOW - 30 * DAY


def test_soak_counts_from_last_demotion(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add", at=NOW - 60 * DAY)
    repo.write(policy(state="enabled"))
    repo.commit("promote", at=NOW - 50 * DAY)
    repo.write(policy(state="report-only"))
    repo.commit("demote after incident", at=NOW - 3 * DAY)
    repo.write(policy(state="enabled"))
    assert "soak" in by_rule(run(repo))


def test_promotion_must_be_pure(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add", at=NOW - 10 * DAY)
    doc = policy(state="enabled")
    doc["conditions"]["client_app_types"] = ["browser"]
    repo.write(doc)
    assert "pure-promotion" in by_rule(run(repo))


def test_promotion_may_update_description(repo):
    repo.write(policy(state="report-only"))
    repo.commit("add", at=NOW - 10 * DAY)
    repo.write(policy(state="enabled", description="Enforced after review of sign-in logs."))
    assert by_rule(run(repo)) == set()


def test_disabled_to_enabled_is_refused(repo):
    repo.write(policy(state="disabled"))
    repo.commit("add", at=NOW - 10 * DAY)
    repo.write(policy(state="enabled"))
    assert "report-only-first" in by_rule(run(repo))


def test_editing_enforced_policy_is_refused(repo):
    repo.write(policy(state="enabled"))
    repo.commit("add", at=NOW - 10 * DAY)
    doc = policy(state="enabled")
    doc["grant"] = {"operator": "OR", "controls": ["block"]}
    repo.write(doc)
    assert "enforced-edit" in by_rule(run(repo))


def test_editing_enforced_policy_with_override(repo):
    repo.write(policy(state="enabled"))
    repo.commit("add", at=NOW - 10 * DAY)
    doc = policy(state="enabled")
    doc["conditions"]["client_app_types"] = ["browser"]
    repo.write(doc)
    findings = run(repo, Overrides(allow_enforced_edit=True))
    assert by_rule(findings) == set()
    assert "enforced-edit" in by_rule(findings, Severity.WARNING)


def test_demotion_is_always_allowed(repo):
    repo.write(policy(state="enabled"))
    repo.commit("add", at=NOW - 10 * DAY)
    doc = policy(state="report-only")
    doc["conditions"]["client_app_types"] = ["browser"]  # demote + edit in one PR is fine
    repo.write(doc)
    findings = run(repo)
    assert by_rule(findings) == set()
    assert "demotion" in by_rule(findings, Severity.NOTICE)


def test_removing_enforced_policy_warns(repo):
    repo.write(policy(state="enabled"))
    repo.commit("add", at=NOW - 10 * DAY)
    repo.remove("CA900-test.yaml")
    assert "removed" in by_rule(run(repo), Severity.WARNING)


def test_renamed_file_is_matched_by_id(repo):
    repo.write(policy(state="report-only"), name="CA900-old-name.yaml")
    repo.commit("add", at=NOW - 10 * DAY)
    repo.remove("CA900-old-name.yaml")
    repo.write(policy(state="report-only"), name="CA900-new-name.yaml")
    findings = run(repo)
    assert by_rule(findings) == set()
    assert "removed" not in by_rule(findings, Severity.NOTICE)
