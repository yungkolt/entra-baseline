locals {
  # Turn the friendly policy files into the shape the provider expects. Group,
  # location, role and app keys become object IDs here, so a typo fails the
  # plan instead of creating a policy that silently matches nobody.
  ca = {
    for id, p in local.policies : id => {
      display_name = "${p.id} - ${p.name}"
      state        = local.policy_states[p.state]

      client_app_types = p.conditions.client_app_types
      sign_in_risk     = try(p.conditions.sign_in_risk_levels, [])
      user_risk        = try(p.conditions.user_risk_levels, [])

      users = {
        included_users  = try(p.conditions.users.include_users, [])
        included_groups = [for g in try(p.conditions.users.include_groups, []) : azuread_group.this[g].object_id]
        included_roles  = [for r in try(p.conditions.users.include_roles, []) : local.directory_roles[r]]
        excluded_groups = [for g in try(p.conditions.users.exclude_groups, []) : azuread_group.this[g].object_id]
        excluded_roles  = [for r in try(p.conditions.users.exclude_roles, []) : local.directory_roles[r]]

        # The break-glass exclusion is always added. Policy files cannot remove it.
        excluded_users = distinct(concat(
          local.break_glass_object_ids,
          try(p.conditions.users.exclude_users, []),
        ))
      }

      applications = {
        included = [for a in try(p.conditions.applications.include, []) : lookup(local.applications, a, a)]
        excluded = [for a in try(p.conditions.applications.exclude, []) : lookup(local.applications, a, a)]
        actions  = [for a in try(p.conditions.applications.user_actions, []) : local.user_actions[a]]
      }

      locations = try(p.conditions.locations, null) == null ? null : {
        included = [for l in p.conditions.locations.include : contains(local.builtin_locations, l) ? l : azuread_named_location.this[l].object_id]
        excluded = [for l in try(p.conditions.locations.exclude, []) : contains(local.builtin_locations, l) ? l : azuread_named_location.this[l].object_id]
      }

      platforms = try(p.conditions.platforms, null)

      grant = {
        operator                = try(p.grant.operator, "OR")
        built_in_controls       = try(p.grant.controls, [])
        authentication_strength = try(local.authentication_strengths[p.grant.authentication_strength], null)
      }

      session = try(p.session, null)
    }
  }
}

resource "azuread_conditional_access_policy" "this" {
  for_each = local.ca

  display_name = each.value.display_name
  state        = each.value.state

  conditions {
    client_app_types    = each.value.client_app_types
    sign_in_risk_levels = length(each.value.sign_in_risk) > 0 ? each.value.sign_in_risk : null
    user_risk_levels    = length(each.value.user_risk) > 0 ? each.value.user_risk : null

    users {
      included_users  = length(each.value.users.included_users) > 0 ? each.value.users.included_users : null
      included_groups = length(each.value.users.included_groups) > 0 ? each.value.users.included_groups : null
      included_roles  = length(each.value.users.included_roles) > 0 ? each.value.users.included_roles : null
      excluded_users  = each.value.users.excluded_users
      excluded_groups = length(each.value.users.excluded_groups) > 0 ? each.value.users.excluded_groups : null
      excluded_roles  = length(each.value.users.excluded_roles) > 0 ? each.value.users.excluded_roles : null
    }

    applications {
      included_applications = length(each.value.applications.included) > 0 ? each.value.applications.included : null
      excluded_applications = length(each.value.applications.excluded) > 0 ? each.value.applications.excluded : null
      included_user_actions = length(each.value.applications.actions) > 0 ? each.value.applications.actions : null
    }

    dynamic "locations" {
      for_each = each.value.locations == null ? [] : [each.value.locations]
      content {
        included_locations = locations.value.included
        excluded_locations = locations.value.excluded
      }
    }

    dynamic "platforms" {
      for_each = each.value.platforms == null ? [] : [each.value.platforms]
      content {
        included_platforms = platforms.value.include
        excluded_platforms = try(platforms.value.exclude, [])
      }
    }
  }

  grant_controls {
    operator                          = each.value.grant.operator
    built_in_controls                 = length(each.value.grant.built_in_controls) > 0 ? each.value.grant.built_in_controls : null
    authentication_strength_policy_id = each.value.grant.authentication_strength
  }

  dynamic "session_controls" {
    for_each = each.value.session == null ? [] : [each.value.session]
    content {
      sign_in_frequency        = try(session_controls.value.sign_in_frequency_hours, null)
      sign_in_frequency_period = try(session_controls.value.sign_in_frequency_hours, null) != null ? "hours" : null
      persistent_browser_mode  = try(session_controls.value.persistent_browser, null)
    }
  }

  lifecycle {
    # Last line of defence: refuse to plan any policy that does not exclude
    # every break-glass account, whatever happens in the locals above.
    postcondition {
      condition = alltrue([
        for bg in local.break_glass_object_ids :
        contains(self.conditions[0].users[0].excluded_users, bg)
      ])
      error_message = "${each.key} does not exclude every break-glass account."
    }
  }
}
