terraform {
  required_version = ">= 1.9.0"

  required_providers {
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.10"
    }
  }

  # State is kept in an Azure Storage account created by bootstrap/bootstrap.sh.
  # The CI workflows pass the account details with -backend-config.
  # Access uses Entra ID (RBAC). Storage account keys are not used.
  # CI sets ARM_USE_OIDC=true; locally the Azure CLI login is used.
  backend "azurerm" {
    use_azuread_auth = true
    key              = "entra-baseline.tfstate"
  }
}
