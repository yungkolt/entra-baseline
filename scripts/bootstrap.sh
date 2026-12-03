#!/usr/bin/env bash
# One-time setup for entra-baseline. Run it as a Global Administrator (or
# Privileged Role Administrator plus Owner on the subscription) after
# `az login --tenant <tenant>`. Safe to re-run: it skips anything that exists.
#
# Creates:
#   * A storage account for Terraform state (no shared keys, versioning on).
#   * Two app registrations that GitHub Actions signs in as over OIDC. There
#     are no client secrets:
#       entra-baseline-plan   read-only. Used by PR plans and the nightly drift job.
#       entra-baseline-apply  read/write. Only the `production` environment can use it.
#   * Microsoft Graph application permissions (admin consent) for each.
#
# usage:
#   GITHUB_REPO=owner/entra-baseline \
#   SUBSCRIPTION_ID=<sub> LOCATION=eastus \
#   ./scripts/bootstrap.sh
set -euo pipefail

: "${GITHUB_REPO:?set GITHUB_REPO=owner/repo}"
: "${SUBSCRIPTION_ID:?set SUBSCRIPTION_ID}"
LOCATION="${LOCATION:-eastus}"
RESOURCE_GROUP="${RESOURCE_GROUP:-rg-entra-baseline-tfstate}"
# Storage account names are global: 3-24 lowercase letters and digits.
STORAGE_ACCOUNT="${STORAGE_ACCOUNT:-stentrabaseline$(printf '%s' "$SUBSCRIPTION_ID" | sha1sum | cut -c1-8)}"
CONTAINER="tfstate"
GRAPH_APP_ID="00000003-0000-0000-c000-000000000000"

PLAN_PERMISSIONS=(Policy.Read.All Group.Read.All User.Read.All)
# Application.Read.All lets Graph resolve app IDs that policies target.
APPLY_PERMISSIONS=(Policy.Read.All Policy.ReadWrite.ConditionalAccess Group.ReadWrite.All User.Read.All Application.Read.All)

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

az account set --subscription "$SUBSCRIPTION_ID"
TENANT_ID="$(az account show --query tenantId -o tsv)"

# --- State storage ----------------------------------------------------------
log "Resource group $RESOURCE_GROUP"
az group create -n "$RESOURCE_GROUP" -l "$LOCATION" -o none

log "Storage account $STORAGE_ACCOUNT"
if ! az storage account show -n "$STORAGE_ACCOUNT" -g "$RESOURCE_GROUP" -o none 2>/dev/null; then
  az storage account create -n "$STORAGE_ACCOUNT" -g "$RESOURCE_GROUP" -l "$LOCATION" \
    --sku Standard_ZRS --kind StorageV2 \
    --min-tls-version TLS1_2 --https-only true \
    --allow-blob-public-access false --allow-shared-key-access false -o none
fi
# Blob versioning: if state is ever corrupted, an older version can be restored.
az storage account blob-service-properties update -n "$STORAGE_ACCOUNT" -g "$RESOURCE_GROUP" \
  --enable-versioning true --enable-delete-retention true --delete-retention-days 30 -o none

STORAGE_ID="$(az storage account show -n "$STORAGE_ACCOUNT" -g "$RESOURCE_GROUP" --query id -o tsv)"
CONTAINER_SCOPE="$STORAGE_ID/blobServices/default/containers/$CONTAINER"

# The signed-in admin needs data-plane access to create the container (no keys).
ME="$(az ad signed-in-user show --query id -o tsv)"
az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
  --role "Storage Blob Data Contributor" --scope "$STORAGE_ID" -o none 2>/dev/null || true
log "Container $CONTAINER (RBAC can take a minute to propagate)"
for attempt in 1 2 3 4 5 6; do
  az storage container create -n "$CONTAINER" --account-name "$STORAGE_ACCOUNT" --auth-mode login -o none && break
  [[ $attempt == 6 ]] && { echo "could not create container" >&2; exit 1; }
  sleep 20
done

# --- Identities -------------------------------------------------------------
GRAPH_SP_ID="$(az ad sp show --id "$GRAPH_APP_ID" --query id -o tsv)"

ensure_app() { # name -> prints appId
  local name="$1" app_id
  app_id="$(az ad app list --display-name "$name" --query '[0].appId' -o tsv)"
  if [[ -z "$app_id" ]]; then
    app_id="$(az ad app create --display-name "$name" --sign-in-audience AzureADMyOrg --query appId -o tsv)"
  fi
  az ad sp show --id "$app_id" -o none 2>/dev/null || az ad sp create --id "$app_id" -o none
  echo "$app_id"
}

ensure_federation() { # appId name subject
  local app_id="$1" name="$2" subject="$3"
  if [[ -z "$(az ad app federated-credential list --id "$app_id" --query "[?subject=='$subject'].id" -o tsv)" ]]; then
    az ad app federated-credential create --id "$app_id" -o none --parameters "$(jq -n \
      --arg name "$name" --arg subject "$subject" \
      '{name: $name, issuer: "https://token.actions.githubusercontent.com", subject: $subject, audiences: ["api://AzureADTokenExchange"]}')"
  fi
}

grant_graph() { # appId permission...
  local app_id="$1"; shift
  local sp_id role_id perm
  sp_id="$(az ad sp show --id "$app_id" --query id -o tsv)"
  for perm in "$@"; do
    role_id="$(az ad sp show --id "$GRAPH_APP_ID" \
      --query "appRoles[?value=='$perm' && contains(allowedMemberTypes, 'Application')].id | [0]" -o tsv)"
    [[ -n "$role_id" ]] || { echo "unknown Graph permission $perm" >&2; exit 1; }
    if [[ -z "$(az rest --method GET \
      --url "https://graph.microsoft.com/v1.0/servicePrincipals/$sp_id/appRoleAssignments" \
      --query "value[?appRoleId=='$role_id'].id" -o tsv)" ]]; then
      az rest --method POST -o none \
        --url "https://graph.microsoft.com/v1.0/servicePrincipals/$sp_id/appRoleAssignments" \
        --body "$(jq -n --arg p "$sp_id" --arg r "$GRAPH_SP_ID" --arg a "$role_id" \
          '{principalId: $p, resourceId: $r, appRoleId: $a}')"
    fi
    echo "    granted $perm"
  done
}

log "App registration entra-baseline-plan (read-only)"
PLAN_APP_ID="$(ensure_app entra-baseline-plan)"
ensure_federation "$PLAN_APP_ID" github-pull-request "repo:${GITHUB_REPO}:pull_request"
ensure_federation "$PLAN_APP_ID" github-main "repo:${GITHUB_REPO}:ref:refs/heads/main"
grant_graph "$PLAN_APP_ID" "${PLAN_PERMISSIONS[@]}"
az role assignment create --assignee "$PLAN_APP_ID" --role "Storage Blob Data Reader" \
  --scope "$CONTAINER_SCOPE" -o none 2>/dev/null || true

log "App registration entra-baseline-apply (read/write, production environment only)"
APPLY_APP_ID="$(ensure_app entra-baseline-apply)"
ensure_federation "$APPLY_APP_ID" github-production "repo:${GITHUB_REPO}:environment:production"
grant_graph "$APPLY_APP_ID" "${APPLY_PERMISSIONS[@]}"
az role assignment create --assignee "$APPLY_APP_ID" --role "Storage Blob Data Contributor" \
  --scope "$CONTAINER_SCOPE" -o none 2>/dev/null || true

# --- Output -----------------------------------------------------------------
cat <<OUT

Done. Add these as GitHub Actions *variables* (not secrets; none of them are sensitive):

  AZURE_TENANT_ID          $TENANT_ID
  AZURE_PLAN_CLIENT_ID     $PLAN_APP_ID
  AZURE_APPLY_CLIENT_ID    $APPLY_APP_ID
  TFSTATE_SUBSCRIPTION_ID  $SUBSCRIPTION_ID
  TFSTATE_RESOURCE_GROUP   $RESOURCE_GROUP
  TFSTATE_STORAGE_ACCOUNT  $STORAGE_ACCOUNT

Or with the GitHub CLI:

  gh variable set AZURE_TENANT_ID         -R $GITHUB_REPO -b $TENANT_ID
  gh variable set AZURE_PLAN_CLIENT_ID    -R $GITHUB_REPO -b $PLAN_APP_ID
  gh variable set AZURE_APPLY_CLIENT_ID   -R $GITHUB_REPO -b $APPLY_APP_ID
  gh variable set TFSTATE_SUBSCRIPTION_ID -R $GITHUB_REPO -b $SUBSCRIPTION_ID
  gh variable set TFSTATE_RESOURCE_GROUP  -R $GITHUB_REPO -b $RESOURCE_GROUP
  gh variable set TFSTATE_STORAGE_ACCOUNT -R $GITHUB_REPO -b $STORAGE_ACCOUNT

Then create the 'production' environment, restricted to the main branch
(docs/setup.md, step 4).
OUT
