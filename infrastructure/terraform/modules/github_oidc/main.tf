# GitHub OpenID Connect (OIDC) provider and least-privilege SSM deployment role.
# Eliminates static AWS access keys from GitHub Actions completely.

resource "aws_iam_openid_connect_provider" "github" {
  count           = var.create_oidc_provider ? 1 : 0
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
  tags            = var.tags
}

locals {
  oidc_provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : "arn:aws:iam::${var.account_id}:oidc-provider/token.actions.githubusercontent.com"
}

data "aws_iam_policy_document" "github_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values = [
        "repo:${var.github_owner}/${var.backend_repo}:environment:${var.github_environment}",
        "repo:${var.github_owner}/${var.frontend_repo}:environment:${var.github_environment}"
      ]
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  name                 = "${var.project_name}-${var.environment}-github-deploy-role"
  assume_role_policy   = data.aws_iam_policy_document.github_trust.json
  max_session_duration = 3600
  tags                 = var.tags
}

data "aws_iam_policy_document" "ssm_deploy_only" {
  statement {
    sid     = "AllowSSMRunShellOnApprovedSandboxInstance"
    effect  = "Allow"
    actions = ["ssm:SendCommand"]
    resources = [
      "arn:aws:ssm:${var.aws_region}::document/AWS-RunShellScript",
      "arn:aws:ec2:${var.aws_region}:${var.account_id}:instance/*"
    ]
    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/DeployTarget"
      values   = ["${var.project_name}-${var.environment}"]
    }
  }

  statement {
    sid       = "ReadSSMCommandStatus"
    effect    = "Allow"
    actions   = ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations", "ec2:DescribeInstances"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "ssm_deploy_only" {
  name   = "${var.project_name}-${var.environment}-ssm-deploy-policy"
  role   = aws_iam_role.github_deploy.id
  policy = data.aws_iam_policy_document.ssm_deploy_only.json
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "account_id" { type = string }
variable "github_owner" { type = string }
variable "backend_repo" { type = string }
variable "frontend_repo" { type = string }
variable "github_environment" {
  type    = string
  default = "sandbox"
}
variable "create_oidc_provider" {
  type    = bool
  default = true
}
variable "tags" {
  type    = map(string)
  default = {}
}

output "deploy_role_arn" { value = aws_iam_role.github_deploy.arn }
