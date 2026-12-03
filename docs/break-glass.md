# Break-glass (emergency access) accounts

Two cloud-only Global Administrator accounts, excluded from every Conditional Access policy.
They are the way back in if a policy, an MFA provider outage or a federation failure locks
everyone else out.

## How the exclusion is guaranteed

Four layers. Any one of them failing is caught by the next.

| Layer | Where | What it does |
|---|---|---|
| Injection | `terraform/conditional_access.tf` | Break-glass object IDs are always added to `excluded_users`. Policy files cannot opt out. |
| Postcondition | same resource, `lifecycle.postcondition` | The plan fails if any policy is missing an exclusion. |
| Tests | `terraform/tests/baseline.tftest.hcl` | Asserts, on every PR, that every policy excludes every break-glass account and none targets one. |
| Live check | `scripts/drift-report.sh` (nightly) | Checks *every* live policy in the tenant, including ones created in the portal. |

Plan-time checks (`terraform/break_glass.tf`) also confirm the accounts exist, are enabled, and
are cloud-only. A typo in an object ID fails the plan before any policy changes.

## Design decisions

- **Excluded by user object ID, not by group.** Anyone with rights to edit a group's members
  could remove an account from a group-based exclusion. Excluding by user ID means the
  exclusion can only change through a reviewed PR to `config/break-glass.yaml`, which also
  needs CODEOWNERS approval.
- **Not managed by Terraform.** The pipeline identities have no `User.ReadWrite.All`, so a
  compromised workflow or a bad merge cannot delete, disable or reset these accounts.
- **Cloud-only.** Accounts synced from on-premises AD fail when AD or Entra Connect is down,
  which is exactly when you may need them.
- **Two accounts, stored separately.** One credential can be lost or held by someone who is
  unavailable.

## Operational procedures

Not automated by this repo, but expected around it:

- **Alert on every sign-in.** Send sign-in logs to Log Analytics and alert on any sign-in by
  these object IDs. A break-glass sign-in should always page someone.
- **Test quarterly.** Sign in with each account, confirm Global Administrator works, and record
  the test. The alert above should fire.
- **After use:** rotate the credential, review the audit log for the session, and write up the
  incident.
