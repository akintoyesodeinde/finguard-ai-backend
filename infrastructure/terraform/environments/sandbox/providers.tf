provider "aws" {
  region = var.aws_region

  # Safety guardrail: prevent accidental deployment into an unintended AWS account.
  allowed_account_ids = [var.expected_aws_account_id]

  default_tags {
    tags = local.common_tags
  }
}

data "aws_caller_identity" "current" {}
