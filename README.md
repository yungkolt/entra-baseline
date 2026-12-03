# entra-baseline

[![pull-request](https://github.com/yungkolt/entra-baseline/actions/workflows/pull-request.yml/badge.svg)](https://github.com/yungkolt/entra-baseline/actions/workflows/pull-request.yml)
[![drift](https://github.com/yungkolt/entra-baseline/actions/workflows/drift.yml/badge.svg)](https://github.com/yungkolt/entra-baseline/actions/workflows/drift.yml)

Microsoft Entra ID Conditional Access managed as code with Terraform. Every change goes through
a pull request, every policy runs in report-only before it is enforced, and a nightly job
reports anything changed in the portal.

Conditional Access controls every sign-in to a tenant. One wrong click in the portal can lock
out every user, admins included, and the portal keeps no review history. This repo handles
identity policy the way application code is handled: reviewed, tested, deployed by a
pipeline, and rolled back with `git revert`.

## Features

- **Terraform (`azuread`)** for security groups, dynamic groups, named locations and
  Conditional Access policies.
- **Report-only first.** A new policy cannot ship as `enabled`. It is promoted later in a
  separate PR that changes only its state, after a 7-day soak.
- **Break-glass accounts** excluded from every policy. The exclusion is injected by Terraform,
  enforced by a postcondition, covered by tests and checked against the live tenant nightly.
- **Plan on PR, apply on merge**, over GitHub OIDC. No client secrets exist. PRs use a
  read-only identity, and only the `main`-restricted `production` environment can write.
- **Nightly drift report** covering portal edits, objects created outside Terraform, and any
  live policy missing the break-glass exclusion.
- **Rollback is a revert.** Reverting the PR returns the tenant to its previous state.

## How a change flows

```mermaid
flowchart LR
    A[Edit YAML in<br/>policies/ or config/] --> B[Pull request]
    B --> C{Guardrails<br/>policylint, terraform test,<br/>fmt, validate}
    C -->|pass| D[terraform plan<br/>read-only identity]
    D --> E[Plan posted as<br/>PR comment]
    E --> F[Code owner review]
    F --> G[Merge to main]
    G --> H[terraform apply<br/>production environment]
    H --> I[(Entra ID tenant)]
    J[Nightly drift job<br/>read-only identity] -.->|compares| I
    J -.->|opens / closes| K[GitHub issue]
```

## Guardrails

| Check | Runs | Stops |
|---|---|---|
| Report-only first | PR (`policylint`) | New policies shipping as `enabled` |
| Pure promotion + 7-day soak | PR (`policylint`) | Enforcing config that was never observed in report-only |
| Enforced-edit protection | PR (`policylint`) | Editing a live, enforced policy in place |
| Blast radius | PR (`policylint`) | "Block all users, all apps" with nothing narrowing it |
| Break-glass exclusion | PR (`terraform test`), plan (postcondition), nightly (Graph) | Any policy that could lock out the emergency accounts |
| Destroy guard | PR (plan) | Deleting groups or locations without the `allow-destroy` label |
| Schema and references | PR (`policylint`, `terraform validate`) | Typos, unknown groups, roles, locations or apps |

Overrides are PR labels (`soak-override`, `enforced-edit`, `allow-destroy`), so every exception
is visible in review and in the PR history. See [docs/operating-model.md](docs/operating-model.md).

## Writing a policy

Policies are short YAML files. Groups, locations, roles and apps are referenced by name and
resolved to object IDs by Terraform. A typo fails the PR instead of creating a policy that
matches nobody.

```yaml
# policies/CA003-block-legacy-auth.yaml
id: CA003
name: Block legacy authentication
state: report-only            # report-only | enabled | disabled
description: >-
  Legacy protocols cannot do MFA and are the main target of password spraying.

conditions:
  users:
    include_users: [All]
    exclude_groups: [ca-exclude-legacy-auth]
  applications:
    include: [All]
  client_app_types: [exchangeActiveSync, other]

grant:
  controls: [block]
```

The break-glass accounts are never listed here. They are added to every policy automatically.

## Baseline policies

| ID | Policy | Grant |
|---|---|---|
| CA001 | Admin roles (14 privileged roles) | Phishing-resistant MFA strength |
| CA002 | All member users, all apps | MFA |
| CA003 | Legacy authentication | Block |
| CA004 | Sign-ins outside allowed countries (corporate IPs exempt) | Block |
| CA005 | Azure management (portal, CLI, ARM) | MFA |
| CA006 | Security info registration from untrusted networks | MFA |
| CA007 | Guests: MFA, 12-hour sign-in frequency, no persistent browser | MFA + session |

## Security design

| Identity | Can do | Trusted from |
|---|---|---|
| `entra-baseline-plan` | Read policies, groups, users. Read state. | `pull_request`, `refs/heads/main` |
| `entra-baseline-apply` | Write policies and groups. Write state. | `environment:production` only |
| Break-glass accounts | Global Administrator | Not managed by the pipeline |

- **No long-lived credentials.** Both identities use GitHub OIDC federation, and the state
  storage account has shared-key access disabled.
- **PR code cannot write to the tenant.** Even a PR that edits the workflow file can only get a
  token for the read-only identity. The write identity trusts only the `production`
  environment, which is restricted to `main`.
- **The pipeline cannot touch break-glass accounts.** Neither identity has user write
  permissions.
- **State is recoverable.** Blob versioning and 30-day soft delete are on.

## Repository layout

```
├── config/
│   ├── break-glass.yaml        # emergency account object IDs (CODEOWNERS-protected)
│   ├── catalog.yaml            # role template IDs, app IDs, auth strengths
│   ├── groups.yaml             # assigned + dynamic security groups
│   └── named-locations.yaml    # IP and country locations
├── policies/                   # one Conditional Access policy per file
├── terraform/                  # azuread resources, postconditions, tests (mocked provider)
├── tools/policylint/           # Python: schema, references, promotion and soak rules
├── scripts/
│   ├── bootstrap.sh            # one-time: state storage, OIDC apps, Graph consent
│   ├── plan-summary.sh         # plan -> PR comment
│   └── drift-report.sh         # plan + Graph -> drift issue
├── .github/workflows/          # pull-request, apply, drift
└── docs/                       # setup, operating model, break-glass
```

## Getting started

1. Follow [docs/setup.md](docs/setup.md): create the break-glass accounts, run
   `scripts/bootstrap.sh`, set the GitHub variables, protect `main`.
2. Open a PR. The plan appears as a comment.
3. Merge. All policies deploy in report-only.
4. After a week, review the report-only results in the sign-in logs and promote policies one
   PR at a time.

Run the same checks locally (no Azure credentials needed):

```bash
make check
```

## Design decisions

- **YAML for policies, Terraform for the engine.** Reviewers read a 20-line YAML diff instead of
  nested HCL blocks. The same files are easy to lint with tooling that understands git history.
- **Exclude break-glass by user ID, not group.** Group membership can be changed by anyone with
  group rights. User IDs only change through a reviewed PR.
- **Re-plan on merge rather than applying the PR's plan.** Another PR may have merged in the
  meantime. Applies are serialised with a concurrency group.
- **Separate read and write identities.** The drift job and PR plans run constantly, so they
  should not hold write access to the tenant's front door.
- **Group deletes need a label.** `git revert` recreates a deleted group with a new object ID
  and no members. That is the one case where a revert is not a full rollback.

## Documentation

- [Setup](docs/setup.md): bootstrap, GitHub configuration, adopting an existing tenant
- [Operating model](docs/operating-model.md): lifecycle, promotion, rollback, drift response
- [Break-glass accounts](docs/break-glass.md): exclusion design and procedures
