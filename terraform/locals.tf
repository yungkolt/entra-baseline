locals {
  config_dir   = "${path.module}/../config"
  policies_dir = "${path.module}/../policies"

  break_glass_object_ids = yamldecode(file("${local.config_dir}/break-glass.yaml")).break_glass_object_ids
  groups                 = yamldecode(file("${local.config_dir}/groups.yaml")).groups
  named_locations        = yamldecode(file("${local.config_dir}/named-locations.yaml")).named_locations
  catalog                = yamldecode(file("${local.config_dir}/catalog.yaml"))

  # One Conditional Access policy per file, keyed by policy ID (CA001, ...).
  policies = {
    for f in fileset(local.policies_dir, "*.yaml") :
    yamldecode(file("${local.policies_dir}/${f}")).id => yamldecode(file("${local.policies_dir}/${f}"))
  }

  # Friendly policy states. Every new policy starts as report-only (enforced by
  # tools/policylint on each pull request).
  policy_states = {
    "report-only" = "enabledForReportingButNotEnforced"
    "enabled"     = "enabled"
    "disabled"    = "disabled"
  }

  directory_roles          = local.catalog.directory_roles
  applications             = local.catalog.applications
  user_actions             = local.catalog.user_actions
  authentication_strengths = local.catalog.authentication_strengths

  builtin_locations = ["All", "AllTrusted"]
}
