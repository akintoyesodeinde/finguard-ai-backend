terraform {
  required_version = ">= 1.10.0, < 2.0.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.95"
    }
  }

  # Remote state backend configuration (pass bucket/dynamodb_table via -backend-config at init time):
  # backend "s3" {
  #   bucket         = "finguard-ai-terraform-state-<account-id>"
  #   key            = "sandbox/terraform.tfstate"
  #   region         = "us-east-1"
  #   encrypt        = true
  #   use_lockfile   = true
  # }
}
