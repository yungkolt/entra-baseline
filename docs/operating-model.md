# Operating model

How a change goes from idea to enforced policy, how to undo it, and what happens when someone
changes the tenant in the portal.

## Policy lifecycle

```mermaid
stateDiagram-v2
    direction LR
    [*] --> report_only: PR adds policy
    report_only --> report_only: PR edits config (soak restarts)
    report_only --> enabled: promotion PR (state only, after 7-day soak)
    enabled --> report_only: demotion / revert (always allowed)
    report_only --> [*]: PR removes file
    report_only: report-only
```

`tools/policylint` enforces these rules on every PR. It compares the PR with the base branch and
its git history:

| Rule | What it stops | Override label |
|---|---|---|
| **report-only-first** | A new policy shipping as `enabled`, or `disabled → enabled` skipping report-only | none |
| **pure-promotion** | A promotion PR that also changes conditions or grants. What gets enforced must be exactly what was observed. | none |
| **soak** | Promoting a policy that has been report-only with its current config for less than 7 days | `soak-override` |
| **enforced-edit** | Changing the conditions or grant of a live, enforced policy | `enforced-edit` |
| **blast-radius** | "Block all users from all apps" with no condition narrowing it | none |
| **schema / reference** | Unknown keys (typos Graph would silently ignore), unknown groups, roles, locations or apps | none |

The `plan` job adds two more checks:

- The PR comment highlights every Conditional Access **state change**, and marks those that
  start enforcing.
- Any delete or replace fails the build unless the PR has the `allow-destroy` label.

### Adding a policy

1. Copy an existing file in `policies/`, give it the next ID, and set `state: report-only`.
2. Open a PR and read the plan comment.
3. Merge. The policy is now live in report-only.

### Promoting a policy to enforce

1. Wait at least 7 days. Then go to **Entra ID > Sign-in logs**, filter **Conditional Access >
   Report-only**, and check the *Report-only: Failure* and *Report-only: User action required*
   results for this policy. The Conditional Access *Insights and reporting* workbook shows the
   same data in aggregate.
2. Open a PR that changes **only** `state: report-only` to `state: enabled`. Updating the
   `description` is allowed.
3. The PR template checklist records what was reviewed. Merge, and it is enforced within minutes.

### Changing an enforced policy

Demote it to `report-only` in the same PR as the change, let it soak, then promote it again.
For an urgent fix that must stay enforced (for example, excluding a service account that is
being blocked), use the `enforced-edit` label and explain why in the PR.

## Rollback

**Rolling back is reverting the PR.** Click *Revert* on the merged PR, merge the revert PR, and
`apply.yml` puts the tenant back the way it was.

| Reverting… | Result | Notes |
|---|---|---|
| A promotion | Policy goes back to report-only | Always allowed. This is the fastest way out of an enforcement incident. |
| A new policy | Policy is deleted | Allowed. |
| A report-only config change | Previous config restored | Allowed. |
| An `enforced-edit` change | Previous enforced config restored | Needs the `enforced-edit` label again. |
| A group or named location deletion | Recreated with a **new object ID** | Assigned group members are **not** restored. This is why deletes need `allow-destroy`. |

If GitHub or the pipeline is down and a policy is actively causing an outage, sign in with a
normal admin account (or a break-glass account if needed) and set the policy to report-only in the portal.
The next drift run flags the change. Then demote the policy in a PR, so code matches the
tenant again.

## Drift

`drift.yml` runs every night with the **read-only** identity and checks three things:

1. **Changed outside Terraform.** Managed objects edited in the portal, from Terraform's
   refresh (`resource_drift` in the plan JSON).
2. **Not managed by Terraform.** Policies and named locations that exist in Graph but not in
   state. A Terraform plan cannot see these, so the workflow lists them from Graph and compares
   object IDs.
3. **Break-glass gaps.** Every live, non-disabled policy, managed or not, is checked for the
   break-glass exclusions. This catches a policy someone created by hand that would lock out
   the emergency accounts.

If anything is found, the job fails and opens (or updates) a single GitHub issue labelled
`drift`. When a later run is clean, it comments on the issue and closes it.

**Responding to drift:**

- *The portal change was wrong:* re-run `apply.yml` (workflow dispatch). Code wins.
- *The portal change was right:* copy it into the YAML in a PR. After merge, the plan shows no
  changes and the next run closes the issue.
- *Unmanaged object:* import it into code, or delete it.
