# Minimal Private S3 Artifact Bucket + Bootstrap Bundle + Free AWS SSM Standard Parameter Store Entries
# Uses AWS SSM Parameter Store (Standard tier = $0.00/mo) instead of AWS Secrets Manager ($0.40/secret/mo).
# Stores EC2 bootstrap files under s3://<bucket>/bootstrap/ so EC2 user-data stays well under the 16 KiB limit.

resource "aws_s3_bucket" "artifacts" {
  bucket        = "${var.project_name}-${var.environment}-artifacts-${var.account_id}"
  force_destroy = var.force_destroy_sandbox_bucket
  tags          = var.tags
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
    bucket_key_enabled = true
  }
}

# Aggressive sandbox lifecycle keeps S3 usage well below 5 GB Free Tier cap.
resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id

  rule {
    id     = "expire-noncurrent-versions-14d"
    status = "Enabled"
    filter {
      prefix = "tenants/"
    }
    noncurrent_version_expiration {
      noncurrent_days = 14
    }
  }

  rule {
    id     = "retain-backups-7d"
    status = "Enabled"
    filter {
      prefix = "backups/"
    }
    expiration {
      days = 7
    }
  }
}

# Upload lightweight deployment & systemd bootstrap assets privately into S3 (fetched by EC2 user-data.sh via IAM role).
resource "aws_s3_object" "bootstrap_files" {
  for_each               = var.bootstrap_files
  bucket                 = aws_s3_bucket.artifacts.id
  key                    = "bootstrap/${each.key}"
  source                 = each.value
  etag                   = filemd5(each.value)
  server_side_encryption = "AES256"
  tags                   = var.tags
}

# Free SSM Parameter Store (Standard Tier = $0.00) for non-secret RDS host & runtime settings.
resource "aws_ssm_parameter" "db_host" {
  name  = "/${var.project_name}/${var.environment}/db_host"
  type  = "String"
  value = var.rds_endpoint
  tags  = var.tags
}

resource "aws_ssm_parameter" "db_port" {
  name  = "/${var.project_name}/${var.environment}/db_port"
  type  = "String"
  value = tostring(var.rds_port)
  tags  = var.tags
}

resource "aws_ssm_parameter" "db_name" {
  name  = "/${var.project_name}/${var.environment}/db_name"
  type  = "String"
  value = var.rds_db_name
  tags  = var.tags
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "account_id" { type = string }
variable "rds_endpoint" { type = string }
variable "rds_port" {
  type    = number
  default = 3306
}
variable "rds_db_name" {
  type    = string
  default = "finguard_ai_db"
}
variable "bootstrap_files" {
  type        = map(string)
  description = "Map of bootstrap target filename to local file path uploaded privately under s3://<bucket>/bootstrap/"
  default     = {}
}
variable "force_destroy_sandbox_bucket" {
  type    = bool
  default = false
}
variable "tags" {
  type    = map(string)
  default = {}
}

output "bucket_name" { value = aws_s3_bucket.artifacts.bucket }
output "bucket_arn" { value = aws_s3_bucket.artifacts.arn }
output "bootstrap_manifest_hash" {
  description = "Deterministic hash of all uploaded bootstrap objects (enforces S3 upload before EC2 launch)"
  value       = sha256(join(",", [for k in sort(keys(aws_s3_object.bootstrap_files)) : "${k}:${aws_s3_object.bootstrap_files[k].etag}"]))
}
