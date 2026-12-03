# Offline tests: the azuread provider is mocked, so these run in CI with no
# tenant and no credentials. `terraform test` from the terraform/ directory.

mock_provider "azuread" {
  mock_data "azuread_user" {
    defaults = {
      account_enabled         = true
      onpremises_sync_enabled = false
      user_principal_name     = "bg-admin@contoso.onmicrosoft.com"
    }
  }
}

run "every_policy_excludes_every_break_glass_account" {
  command = apply

  assert {
    condition = alltrue(flatten([
      for p in azuread_conditional_access_policy.this : [
        for bg in local.break_glass_object_ids :
        contains(p.conditions[0].users[0].excluded_users, bg)
      ]
    ]))
    error_message = "A Conditional Access policy is missing a break-glass exclusion."
  }
}

run "break_glass_accounts_are_never_targeted" {
  command = apply

  assert {
    condition = alltrue(flatten([
      for p in azuread_conditional_access_policy.this : [
        for bg in local.break_glass_object_ids :
        !contains(coalesce(p.conditions[0].users[0].included_users, []), bg)
      ]
    ]))
    error_message = "A policy explicitly includes a break-glass account."
  }
}

run "policy_states_are_valid_graph_values" {
  command = apply

  assert {
    condition = alltrue([
      for p in azuread_conditional_access_policy.this :
      contains(["enabledForReportingButNotEnforced", "enabled", "disabled"], p.state)
    ])
    error_message = "A policy has a state Graph does not accept."
  }
}

run "display_names_are_prefixed_with_policy_id" {
  command = apply

  assert {
    condition = alltrue([
      for k, p in azuread_conditional_access_policy.this : startswith(p.display_name, "${k} - ")
    ])
    error_message = "Policy display names must start with their ID, e.g. 'CA001 - ...'."
  }
}

run "dynamic_groups_have_dynamic_membership" {
  command = apply

  assert {
    condition = alltrue([
      for k, g in azuread_group.this :
      (try(local.groups[k].dynamic_rule, null) != null) == contains(coalesce(g.types, []), "DynamicMembership")
    ])
    error_message = "Group membership type does not match groups.yaml."
  }

  assert {
    condition     = alltrue([for g in azuread_group.this : g.security_enabled && !g.mail_enabled])
    error_message = "All baseline groups must be security groups with mail disabled."
  }
}

run "legacy_auth_policy_blocks" {
  command = apply

  assert {
    condition     = contains(azuread_conditional_access_policy.this["CA003"].grant_controls[0].built_in_controls, "block")
    error_message = "CA003 must block legacy authentication."
  }

  assert {
    condition = (
      toset(azuread_conditional_access_policy.this["CA003"].conditions[0].client_app_types)
      == toset(["exchangeActiveSync", "other"])
    )
    error_message = "CA003 must target only legacy client app types."
  }
}

run "admin_policy_uses_phishing_resistant_strength" {
  command = apply

  assert {
    condition     = endswith(azuread_conditional_access_policy.this["CA001"].grant_controls[0].authentication_strength_policy_id, "00000000-0000-0000-0000-000000000004")
    error_message = "CA001 must require the built-in phishing-resistant MFA strength."
  }
}
