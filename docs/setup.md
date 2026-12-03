# Setup

Takes about 30 minutes. You need:

- An Entra ID tenant with **Entra ID P1** (Conditional Access and dynamic groups need it). A
  [Microsoft 365 developer tenant](https://developer.microsoft.com/microsoft-365/dev-program) or
  an E5 trial works well as a lab.
- An Azure subscription in the same tenant, for the Terraform state storage account.
- **Global Administrator** for the one-time bootstrap (it grants admin consent to Graph
  permissions).
- `az` CLI, `jq`, and optionally `gh`.

## 1. Create the break-glass accounts (by hand, on purpose)

Create two cloud-only accounts in the portal. Terraform never creates or changes them (see
[break-glass.md](break-glass.md) for why).

1. **Entra ID > Users > New user**: `bg-admin-01@<tenant>.onmicrosoft.com` and `bg-admin-02@...`.
2. Give each a long random password (or a FIDO2 key, as Microsoft recommends) and keep them in
   separate safes.
3. Assign **Global Administrator** permanently (not through PIM activation).
4. Copy each account's **Object ID** into [`config/break-glass.yaml`](../config/break-glass.yaml).

## 2. Run the bootstrap

```bash
az login --tenant <tenant-id>
```

```bash
GITHUB_REPO=<owner>/entra-baseline SUBSCRIPTION_ID=<subscription-id> LOCATION=eastus ./scripts/bootstrap.sh
```

This creates:

| Resource | Purpose |
|---|---|
| `rg-entra-baseline-tfstate` / storage account / `tfstate` container | Remote state. Shared keys disabled (RBAC only), blob versioning and soft delete on. |
| App registration `entra-baseline-plan` | Read-only. Federated to `pull_request` and `refs/heads/main`. Used for PR plans and nightly drift. |
| App registration `entra-baseline-apply` | Read/write. Federated **only** to `environment:production`. |

Neither app has a client secret or certificate. GitHub Actions signs in with a short-lived OIDC
token, so there is nothing to rotate or leak.

### Graph permissions granted

| Permission | plan | apply | Why |
|---|:-:|:-:|---|
| `Policy.Read.All` | ✓ | ✓ | Read Conditional Access policies and named locations |
| `Policy.ReadWrite.ConditionalAccess` | | ✓ | Create and update them |
| `Group.Read.All` | ✓ | | Read groups |
| `Group.ReadWrite.All` | | ✓ | Create and update groups |
| `User.Read.All` | ✓ | ✓ | Check that the break-glass accounts exist and are enabled |
| `Application.Read.All` | | ✓ | Resolve app IDs that policies target |

Neither identity has `User.ReadWrite.All` or any directory role, so the pipeline cannot change
the break-glass accounts.

## 3. Add the GitHub variables

The script prints the six values and the matching `gh variable set` commands. Add them under
**Settings > Secrets and variables > Actions > Variables**. They are identifiers, not secrets.

## 4. Lock down the repository

These settings are what makes "apply only from main, after review" actually enforced.

**Environment** (**Settings > Environments > New environment** `production`):

- Deployment branches and tags: **Selected branches**, `main` only. The apply identity only
  trusts tokens for this environment, so a workflow on any other branch cannot get write access
  to the tenant, even if someone edits the workflow file.
- Optional: add yourself as a required reviewer to approve each apply by hand.

**Branch protection / ruleset** on `main`:

- Require a pull request, with 1 approval and review from Code Owners.
- Require status checks: `Guardrails, lint and tests` and `Plan against the tenant`.
- Require branches to be up to date before merging.
- Block force pushes and deletions.

**Labels** (used as visible, auditable overrides): `soak-override`, `enforced-edit`,
`allow-destroy`, `drift`.

## 5. First apply

Open a PR (for example, filling in `config/break-glass.yaml`), check the plan comment, and merge.
`apply.yml` creates the groups, named locations and all policies in **report-only**.

## Adopting an existing tenant

If the tenant already has Conditional Access policies, either:

- write them as YAML in `policies/` and `terraform import` them, using an `import` block in
  `terraform/` keyed by policy ID, or
- leave them alone. The nightly drift report lists them under *Not managed by Terraform* and
  checks that they exclude the break-glass accounts.

## Running locally

```bash
make check
```

This runs `terraform fmt`/`validate`/`test` (mocked provider, no credentials), the policylint
unit tests, and ShellCheck.

To plan against the real tenant from your machine (Azure CLI auth instead of OIDC):

```bash
az login --tenant <tenant-id>
```

```bash
cd terraform && terraform init -backend-config="resource_group_name=rg-entra-baseline-tfstate" -backend-config="storage_account_name=<account>" -backend-config="container_name=tfstate"
```

```bash
terraform plan
```

Your own account needs **Storage Blob Data Reader** on the state container and the matching
Entra roles (for example, Conditional Access Administrator and Groups Administrator).
