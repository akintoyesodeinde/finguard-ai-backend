# GitHub OpenID Connect (OIDC) Provider & Two Dedicated Least-Privilege Deployment Roles:
#   1. FinGuardAI-Backend-DeploymentRole  -> trusted ONLY by akintoyesodeinde/finguard-ai-backend
#   2. FinGuardAI-Frontend-DeploymentRole -> trusted ONLY by akintoyesodeinde/finguard-ai-frontend
# ZERO permanent AWS access keys stored in GitHub Actions.

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1",
    "1c58a3a8518e8759bf075b76b750d4f2df264fcd"
  ]
  tags = var.tags
}

locals {
  oidc_provider_arn = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : "arn:aws:iam::${var.account_id}:oidc-provider/token.actions.githubusercontent.com"
  target_instance_arn = (
    var.ec2_instance_id != ""
    ? "arn:aws:ec2:${var.aws_region}:${var.account_id}:instance/${var.ec2_instance_id}"
    : "arn:aws:ec2:${var.aws_region}:${var.account_id}:instance/*"
  )
}

# 1. Backend Deployment Role Trust Policy
data "aws_iam_policy_document" "backend_trust" {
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
        "repo:${var.github_owner}@*/${var.backend_repo}@*:environment:${var.github_environment}",
        "repo:${var.github_owner}/${var.backend_repo}:ref:refs/heads/main",
        "repo:${var.github_owner}@*/${var.backend_repo}@*:ref:refs/heads/main"
      ]
    }
  }
}

resource "aws_iam_role" "backend_deploy" {
  name                 = "FinGuardAI-Backend-DeploymentRole"
  assume_role_policy   = data.aws_iam_policy_document.backend_trust.json
  max_session_duration = 3600
  tags                 = var.tags
}

# 2. Frontend Deployment Role Trust Policy
data "aws_iam_policy_document" "frontend_trust" {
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
        "repo:${var.github_owner}/${var.frontend_repo}:environment:${var.github_environment}",
        "repo:${var.github_owner}@*/${var.frontend_repo}@*:environment:${var.github_environment}",
        "repo:${var.github_owner}/${var.frontend_repo}:ref:refs/heads/main",
        "repo:${var.github_owner}@*/${var.frontend_repo}@*:ref:refs/heads/main"
      ]
    }
  }
}

resource "aws_iam_role" "frontend_deploy" {
  name                 = "FinGuardAI-Frontend-DeploymentRole"
  assume_role_policy   = data.aws_iam_policy_document.frontend_trust.json
  max_session_duration = 3600
  tags                 = var.tags
}

# Shared Least-Privilege SSM Deployment Policy restricted strictly to the approved sandbox EC2 instance.
# NOTE: AWS IAM evaluates ssm:SendCommand separately against the SSM Document AND the EC2 Instance.
# Applying ssm:resourceTag/DeployTarget to the AWS-managed document ARN would deny all calls; therefore
# document authorization and instance authorization are cleanly separated into two least-privilege statements.
data "aws_iam_policy_document" "ssm_deploy_only" {
  statement {
    sid     = "AllowAWSRunShellScriptDocument"
    effect  = "Allow"
    actions = ["ssm:SendCommand"]
    resources = [
      "arn:aws:ssm:${var.aws_region}::document/AWS-RunShellScript"
    ]
  }

  statement {
    sid     = "AllowSSMRunShellOnApprovedSandboxInstance"
    effect  = "Allow"
    actions = ["ssm:SendCommand"]
    resources = [
      local.target_instance_arn
    ]
    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/DeployTarget"
      values   = ["${var.project_name}-${var.environment}"]
    }
  }

  statement {
    sid    = "ReadSSMCommandExecutionStatus"
    effect = "Allow"
    actions = [
      "ssm:GetCommandInvocation",
      "ssm:ListCommandInvocations",
      "ssm:ListCommands"
    ]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "backend_ssm_deploy" {
  name   = "FinGuardAI-Backend-SSMDeployPolicy"
  role   = aws_iam_role.backend_deploy.id
  policy = data.aws_iam_policy_document.ssm_deploy_only.json
}

resource "aws_iam_role_policy" "frontend_ssm_deploy" {
  name   = "FinGuardAI-Frontend-SSMDeployPolicy"
  role   = aws_iam_role.frontend_deploy.id
  policy = data.aws_iam_policy_document.ssm_deploy_only.json
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "account_id" { type = string }
variable "ec2_instance_id" {
  type    = string
  default = ""
}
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

output "oidc_provider_arn" { value = local.oidc_provider_arn }
output "backend_deploy_role_arn" { value = aws_iam_role.backend_deploy.arn }
output "frontend_deploy_role_arn" { value = aws_iam_role.frontend_deploy.arn }
