# Dedicated EC2 Runtime Role: FinGuardAI-EC2-InstanceRole
# Least-privilege access to AWS SSM (management + Standard Parameter Store secrets) and private S3 artifacts.
# NEVER attaches AdministratorAccess.

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ec2_instance" {
  name               = "FinGuardAI-EC2-InstanceRole"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
  tags               = var.tags
}

resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.ec2_instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

data "aws_iam_policy_document" "ec2_least_privilege" {
  statement {
    sid = "ReadSandboxSSMParameters"
    actions = [
      "ssm:GetParameter",
      "ssm:GetParameters",
      "ssm:GetParametersByPath"
    ]
    resources = [
      "arn:aws:ssm:${var.aws_region}:${var.account_id}:parameter/${var.project_name}/${var.environment}/*"
    ]
  }

  statement {
    sid = "DecryptSSMManagedKMSKey"
    actions = [
      "kms:Decrypt"
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.aws_region}.amazonaws.com"]
    }
  }

  statement {
    sid = "PrivateS3BucketAccess"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:ListBucket"
    ]
    resources = [
      var.s3_bucket_arn,
      "${var.s3_bucket_arn}/*"
    ]
  }
}

resource "aws_iam_role_policy" "ec2_least_privilege" {
  name   = "${var.project_name}-${var.environment}-ec2-runtime-policy"
  role   = aws_iam_role.ec2_instance.id
  policy = data.aws_iam_policy_document.ec2_least_privilege.json
}

resource "aws_iam_instance_profile" "this" {
  name = "FinGuardAI-EC2-InstanceProfile"
  role = aws_iam_role.ec2_instance.name
  tags = var.tags
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "account_id" { type = string }
variable "s3_bucket_arn" { type = string }
variable "tags" {
  type    = map(string)
  default = {}
}

output "instance_profile_name" { value = aws_iam_instance_profile.this.name }
output "instance_role_arn" { value = aws_iam_role.ec2_instance.arn }
output "instance_role_name" { value = aws_iam_role.ec2_instance.name }
