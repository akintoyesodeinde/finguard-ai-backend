# Optional Amazon Cognito User Pool for AWS Sandbox OIDC + PKCE authentication.
# Local development uses Keycloak (infrastructure/keycloak/finguard-realm.json);
# AWS sandbox can use either Amazon Cognito (enable_cognito = true) or Keycloak.

resource "aws_cognito_user_pool" "this" {
  count = var.enable_cognito ? 1 : 0
  name  = "${var.project_name}-${var.environment}-users"

  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  mfa_configuration        = "OPTIONAL"

  software_token_mfa_configuration {
    enabled = true
  }

  password_policy {
    minimum_length                   = 14
    require_lowercase                = true
    require_numbers                  = true
    require_symbols                  = true
    require_uppercase                = true
    temporary_password_validity_days = 7
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  tags = var.tags
}

resource "aws_cognito_user_pool_domain" "this" {
  count        = var.enable_cognito ? 1 : 0
  domain       = "${var.project_name}-${var.environment}-${var.account_id}"
  user_pool_id = aws_cognito_user_pool.this[0].id
}

resource "aws_cognito_user_pool_client" "web" {
  count        = var.enable_cognito ? 1 : 0
  name         = "${var.project_name}-${var.environment}-web-client"
  user_pool_id = aws_cognito_user_pool.this[0].id

  # Public PKCE client — no embedded client secret in browser.
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = var.callback_urls
  logout_urls                          = var.logout_urls
  prevent_user_existence_errors        = "ENABLED"

  access_token_validity  = 15
  id_token_validity      = 15
  refresh_token_validity = 7

  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "account_id" { type = string }
variable "enable_cognito" {
  type    = bool
  default = true
}
variable "callback_urls" {
  type    = list(string)
  default = ["https://sandbox.finguard-ai.local/api/v1/auth/oidc/callback"]
}
variable "logout_urls" {
  type    = list(string)
  default = ["https://sandbox.finguard-ai.local/login"]
}
variable "tags" {
  type    = map(string)
  default = {}
}

output "user_pool_id" {
  value = var.enable_cognito ? aws_cognito_user_pool.this[0].id : null
}

output "user_pool_client_id" {
  value = var.enable_cognito ? aws_cognito_user_pool_client.web[0].id : null
}

output "oidc_issuer_url" {
  value = var.enable_cognito ? "https://cognito-idp.${var.aws_region}.amazonaws.com/${aws_cognito_user_pool.this[0].id}" : null
}

variable "aws_region" { type = string }
