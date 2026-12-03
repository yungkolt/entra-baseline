#!/usr/bin/env bash
# Summarise a saved Terraform plan as Markdown for a pull request comment.
#
#   usage: plan-summary.sh <planfile>    (run from the terraform/ directory)
#
# Writes Markdown to stdout. In GitHub Actions it also sets these step outputs:
#   has_changes, has_destroy, enforcing (number of policies being switched to enforce)
set -euo pipefail

plan="${1:?usage: plan-summary.sh <planfile>}"
json="$(terraform show -json "$plan")"
text="$(terraform show -no-color "$plan")"

count() { jq --arg a "$1" '[.resource_changes[]? | select(.change.actions | join(",") == $a)] | length' <<<"$json"; }
create=$(count create)
update=$(count update)
delete=$(count delete)
replace=$(( $(count "delete,create") + $(count "create,delete") ))

# Conditional Access state transitions are the changes reviewers care most about.
ca_states="$(jq -r '
  def friendly(missing): if . == null then missing
    elif . == "enabledForReportingButNotEnforced" then "report-only" else . end;
  .resource_changes[]?
  | select(.type == "azuread_conditional_access_policy")
  | select(.change.before.state != .change.after.state)
  | [.change.after.display_name // .change.before.display_name,
     (.change.before.state | friendly("(new)")),
     (.change.after.state  | friendly("(deleted)"))]
  | @tsv' <<<"$json")"

enforcing=$(jq '[.resource_changes[]?
  | select(.type == "azuread_conditional_access_policy")
  | select(.change.after.state == "enabled" and .change.before.state != "enabled")] | length' <<<"$json")

destroys="$(jq -r '.resource_changes[]? | select(.change.actions | index("delete")) | "- `\(.address)`"' <<<"$json")"

echo "<!-- entra-baseline:plan -->"
echo "### Terraform plan"
echo
if (( create + update + delete + replace == 0 )); then
  echo "No changes. The tenant matches the code."
else
  echo "**${create}** to create, **${update}** to update, **${replace}** to replace, **${delete}** to delete."
fi

if [[ -n "$ca_states" ]]; then
  echo
  echo "#### Conditional Access state changes"
  echo
  echo "| Policy | From | To |"
  echo "|---|---|---|"
  while IFS=$'\t' read -r name from to; do
    marker=""
    [[ "$to" == "enabled" ]] && marker=" **(enforcing)**"
    echo "| ${name} | ${from} | ${to}${marker} |"
  done <<<"$ca_states"
fi

if [[ -n "$destroys" ]]; then
  echo
  echo "#### :warning: Destructive changes"
  echo
  echo "Deleting a group gives it a new object ID if it is recreated, and assigned"
  echo "members are lost. A revert does not bring them back. Needs the \`allow-destroy\` label."
  echo
  echo "$destroys"
fi

echo
echo "<details><summary>Full plan output</summary>"
echo
echo '```'
# GitHub comments are capped at 65,536 characters.
if (( ${#text} > 55000 )); then
  echo "${text:0:55000}"
  echo "... (truncated; see the workflow log for the full plan)"
else
  echo "$text"
fi
echo '```'
echo "</details>"

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  {
    echo "has_changes=$([[ $((create + update + delete + replace)) -gt 0 ]] && echo true || echo false)"
    echo "has_destroy=$([[ -n "$destroys" ]] && echo true || echo false)"
    echo "enforcing=${enforcing}"
  } >>"$GITHUB_OUTPUT"
fi
