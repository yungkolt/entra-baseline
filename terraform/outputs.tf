output "conditional_access_policies" {
  description = "Managed policies with their object IDs and current state."
  value = {
    for k, p in azuread_conditional_access_policy.this : k => {
      object_id = p.object_id
      name      = p.display_name
      state     = p.state
    }
  }
}

output "groups" {
  description = "Managed group object IDs, by key."
  value       = { for k, g in azuread_group.this : k => g.object_id }
}

output "named_locations" {
  description = "Managed named location object IDs, by key."
  value       = { for k, l in azuread_named_location.this : k => l.object_id }
}

output "break_glass_object_ids" {
  description = "Accounts excluded from every Conditional Access policy."
  value       = local.break_glass_object_ids
}
