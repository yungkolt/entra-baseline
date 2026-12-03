# Authentication comes from the environment, so nothing secret is in code:
#   CI:    ARM_USE_OIDC=true, ARM_CLIENT_ID, ARM_TENANT_ID (GitHub OIDC token)
#   Local: `az login --tenant <tenant>` (Azure CLI auth)
provider "azuread" {}
