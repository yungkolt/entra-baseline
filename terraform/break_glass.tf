# Break-glass accounts are looked up, never managed. If an object ID is wrong or
# the account was deleted, the plan fails here, before any policy is changed.
data "azuread_user" "break_glass" {
  for_each  = toset(local.break_glass_object_ids)
  object_id = each.value
}

check "break_glass_accounts_healthy" {
  assert {
    condition     = length(local.break_glass_object_ids) >= 2
    error_message = "Microsoft recommends at least two emergency-access accounts. Only ${length(local.break_glass_object_ids)} configured."
  }

  assert {
    condition     = alltrue([for u in data.azuread_user.break_glass : u.account_enabled])
    error_message = "One or more break-glass accounts are disabled: ${join(", ", [for u in data.azuread_user.break_glass : u.user_principal_name if !u.account_enabled])}"
  }

  assert {
    condition     = alltrue([for u in data.azuread_user.break_glass : !coalesce(u.onpremises_sync_enabled, false)])
    error_message = "Break-glass accounts must be cloud-only. Synced accounts fail when on-premises AD or sync is down."
  }
}
