resource "azuread_group" "this" {
  for_each = local.groups

  display_name     = each.value.display_name
  description      = try(each.value.description, null)
  security_enabled = true
  mail_enabled     = false

  types = try(each.value.dynamic_rule, null) != null ? ["DynamicMembership"] : []

  dynamic "dynamic_membership" {
    for_each = try(each.value.dynamic_rule, null) != null ? [each.value.dynamic_rule] : []
    content {
      enabled = true
      rule    = dynamic_membership.value
    }
  }

  # Stops a second group with the same name from being created by accident.
  prevent_duplicate_names = true

  lifecycle {
    # Members of assigned groups are added by hand, so Terraform does not
    # manage them and does not report them as drift.
    ignore_changes = [members]
  }
}
