resource "azuread_named_location" "this" {
  for_each = local.named_locations

  display_name = each.value.display_name

  dynamic "ip" {
    for_each = each.value.type == "ip" ? [each.value] : []
    content {
      ip_ranges = ip.value.ip_ranges
      trusted   = try(ip.value.trusted, false)
    }
  }

  dynamic "country" {
    for_each = each.value.type == "country" ? [each.value] : []
    content {
      countries_and_regions                 = country.value.countries
      include_unknown_countries_and_regions = try(country.value.include_unknown, false)
    }
  }

  lifecycle {
    precondition {
      condition     = contains(["ip", "country"], each.value.type)
      error_message = "Named location ${each.key}: type must be 'ip' or 'country'."
    }
  }
}
