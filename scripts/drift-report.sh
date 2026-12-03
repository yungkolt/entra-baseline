#!/usr/bin/env bash
# Build the nightly drift report.
#
#   usage: drift-report.sh <plan.json> <live-policies.json> <live-locations.json> <break-glass.yaml>
#
#   plan.json            terraform show -json <planfile>  (from a normal, refreshing plan)
#   live-*.json          Microsoft Graph list responses for
#                        /identity/conditionalAccess/policies and /namedLocations
#   break-glass.yaml     config/break-glass.yaml
#
# Reports three kinds of problems:
#   1. Managed objects changed in the portal (Terraform's resource_drift).
#   2. Objects created in the portal that Terraform does not manage. A plan
#      cannot see these, so they are found by comparing Graph with state.
#   3. Live policies, managed or not, that do not exclude every break-glass account.
#
# Writes Markdown to stdout and sets `drift=true|false` as a step output.
set -euo pipefail

plan="${1:?plan.json required}"
live_policies="${2:?live-policies.json required}"
live_locations="${3:?live-locations.json required}"
break_glass_file="${4:?break-glass.yaml required}"

# Object IDs from the YAML, ignoring comments. No YAML parser needed.
break_glass="$(sed 's/#.*//' "$break_glass_file" \
  | grep -oiE '[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}' \
  | tr 'A-F' 'a-f' | jq -R . | jq -sc .)"

managed_ids() {
  jq -c --arg t "$1" '[.prior_state.values.root_module.resources[]?
    | select(.mode == "managed" and .type == $t)
    | (.values.object_id // (.values.id | split("/") | last)) | ascii_downcase]' "$plan"
}
managed_policies="$(managed_ids azuread_conditional_access_policy)"
managed_locations="$(managed_ids azuread_named_location)"

changed_outside="$(jq -r '.resource_drift[]?
  | select(.mode == "managed")
  | "- `\(.address)` (\(.change.actions | join("/")))"' "$plan")"

pending="$(jq -r '.resource_changes[]?
  | select(.mode == "managed")
  | select(.change.actions != ["no-op"] and .change.actions != ["read"])
  | ({"create": "created", "update": "updated", "delete": "deleted",
      "delete,create": "replaced", "create,delete": "replaced"}[.change.actions | join(",")]) as $verb
  | "- `\(.address)` will be \($verb)"' "$plan")"

unmanaged="$(
  jq -r --argjson m "$managed_policies" '.value[]
    | select((.id | ascii_downcase) as $id | $m | index($id) | not)
    | "| Conditional Access policy | \(.displayName) | \(.state) | `\(.id)` |"' "$live_policies"
  jq -r --argjson m "$managed_locations" '.value[]
    | select((.id | ascii_downcase) as $id | $m | index($id) | not)
    | "| Named location | \(.displayName) | n/a | `\(.id)` |"' "$live_locations"
)"

# Report-only policies count: they are one state change away from enforcing.
bg_gaps="$(jq -r --argjson bg "$break_glass" '.value[]
  | select(.state != "disabled")
  | ($bg - ([.conditions.users.excludeUsers[]? | ascii_downcase])) as $missing
  | select($missing | length > 0)
  | "| \(.displayName) | \(.state) | \($missing | join(", ")) |"' "$live_policies")"

drift=false
[[ -n "$changed_outside$pending$unmanaged$bg_gaps" ]] && drift=true

echo "<!-- entra-baseline:drift -->"
echo "## Entra drift report"
echo
echo "Run: $(date -u '+%Y-%m-%d %H:%M UTC')${GITHUB_RUN_ID:+ · [workflow run](${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions/runs/${GITHUB_RUN_ID})}"
echo

if [[ "$drift" == false ]]; then
  echo "No drift. The tenant matches \`main\`."
fi

if [[ -n "$bg_gaps" ]]; then
  echo "### :rotating_light: Policies missing a break-glass exclusion"
  echo
  echo "Fix these first. If any of them is enforced, the emergency accounts may be locked out."
  echo
  echo "| Policy | State | Missing object IDs |"
  echo "|---|---|---|"
  echo "$bg_gaps"
  echo
fi

if [[ -n "$changed_outside" ]]; then
  echo "### Changed outside Terraform"
  echo
  echo "$changed_outside"
  echo
fi

if [[ -n "$pending" ]]; then
  echo "### What the next apply will do"
  echo
  echo "Merging any PR (or re-running the apply workflow) puts these back to match the code."
  echo "If the portal change was intended, copy it into the YAML in a PR instead."
  echo
  echo "$pending"
  echo
fi

if [[ -n "$unmanaged" ]]; then
  echo "### Not managed by Terraform"
  echo
  echo "Created outside this repo. Add them to code (and \`terraform import\`) or delete them."
  echo
  echo "| Type | Name | State | Object ID |"
  echo "|---|---|---|---|"
  echo "$unmanaged"
  echo
fi

[[ -n "${GITHUB_OUTPUT:-}" ]] && echo "drift=${drift}" >>"$GITHUB_OUTPUT"
exit 0
