variable "project_name" {
  type        = string
  description = "Short DNS-safe project identifier"
  default     = "finguard-ai"
}

variable "environment" {
  type        = string
  description = "Deployment environment name"
  default     = "sandbox"
}

variable "aws_region" {
  type        = string
  description = "Target low-cost Free Tier eligible AWS region"
  default     = "us-east-1"
}

variable "primary_az" {
  type        = string
  description = "Primary AZ hosting the public EC2 subnet and primary private DB subnet"
  default     = "us-east-1a"
}

variable "secondary_az" {
  type        = string
  description = "Secondary AZ required for AWS RDS subnet group (RDS remains Single-AZ)"
  default     = "us-east-1b"
}

variable "expected_aws_account_id" {
  type        = string
  description = "12-digit verified AWS account ID guardrail (prevents deploying into wrong AWS account)"
}

variable "vpc_cidr" {
  type    = string
  default = "10.42.0.0/16"
}

variable "public_subnet_cidr" {
  type    = string
  default = "10.42.1.0/24"
}

variable "private_db_subnet_a_cidr" {
  type    = string
  default = "10.42.11.0/24"
}

variable "private_db_subnet_b_cidr" {
  type    = string
  default = "10.42.12.0/24"
}

variable "allowed_ingress_cidrs" {
  type        = list(string)
  description = "CIDR blocks permitted to access EC2 Nginx ports 443 and 80"
  default     = ["0.0.0.0/0"]
}

# EC2 configuration — user requested t3a.micro; note t3.micro is AWS Free Tier eligible while t3a.micro is NOT!
# Do NOT silently substitute; explicitly choose in terraform.tfvars after reviewing docs/aws-free-tier-eligibility.md.
variable "ec2_instance_type" {
  type        = string
  description = "EC2 instance type (user requested t3a.micro; recommend t3.micro for AWS Free Tier eligibility)"
  default     = "t3a.micro"
}

variable "ec2_root_volume_size_gb" {
  type        = number
  description = "Minimum practical encrypted EBS root volume in GiB (fits inside 30 GiB EBS Free Tier)"
  default     = 20
}

variable "create_eip" {
  type        = bool
  description = "Allocate an Elastic IP (false by default to avoid $0.005/hr idle EIP charges when EC2 is stopped)"
  default     = false
}

variable "enable_swap_file" {
  type        = bool
  description = "Create a 1 GiB chmod-600 swapfile on the encrypted EBS root volume as burst RAM safety for 1 GiB micro"
  default     = true
}

# Amazon RDS MySQL 8.4 LTS configuration (strictly Free Tier compliant defaults)
variable "rds_engine_version" {
  type        = string
  description = "Amazon RDS MySQL 8.4 LTS version"
  default     = "8.4"
}

variable "rds_instance_class" {
  type        = string
  description = "Amazon RDS DB instance class (Free Tier eligible db.t3.micro)"
  default     = "db.t3.micro"
}

variable "rds_allocated_storage_gb" {
  type        = number
  description = "Fixed RDS storage in GiB (20 GiB Free Tier max; storage autoscaling strictly disabled)"
  default     = 20
}

variable "rds_storage_type" {
  type        = string
  description = "RDS storage type (gp2 is AWS Free Tier eligible; gp3 is NOT Free Tier eligible on RDS)"
  default     = "gp2"
}

variable "rds_db_name" {
  type    = string
  default = "finguard_ai_db"
}

variable "rds_admin_username" {
  type    = string
  default = "finguard_admin"
}

variable "rds_admin_password" {
  type        = string
  description = "RDS master admin password passed via TF_VAR_rds_admin_password (NEVER committed to Git)"
  sensitive   = true
}

variable "rds_backup_retention_days" {
  type        = number
  description = "Minimum automated backup retention in days (fits inside 20 GB RDS Free Tier backup storage)"
  default     = 1
}

variable "force_destroy_sandbox_bucket" {
  type        = bool
  description = "Allow terraform destroy to empty sandbox S3 artifacts bucket cleanly"
  default     = false
}

# GitHub & Docker Hub settings
variable "github_owner" {
  type    = string
  default = "akintoyesodeinde"
}

variable "backend_repo" {
  type    = string
  default = "finguard-ai-backend"
}

variable "frontend_repo" {
  type    = string
  default = "finguard-ai-frontend"
}

variable "dockerhub_owner" {
  type        = string
  description = "Verified Docker Hub username holding finguard-ai-backend and finguard-ai-frontend images"
  default     = "akintoyesodeinde"
}

variable "backend_image_tag" {
  type    = string
  default = "latest"
}

variable "frontend_image_tag" {
  type    = string
  default = "latest"
}

variable "create_github_oidc_provider" {
  type        = bool
  description = "Set to false if https://token.actions.githubusercontent.com OIDC provider already exists in your AWS account"
  default     = true
}

# AWS Budgets ($0.00 notification-only budget with $0.01, $1, and $5 alerts)
variable "monthly_budget_usd" {
  type        = number
  description = "Monthly budget cap in USD ($5 triggers alerts at $0.01 actual, $1 actual, $5 actual, and $5 forecasted)"
  default     = 5
}

variable "budget_alert_email" {
  type        = string
  description = "Email address receiving AWS Budgets Free Trial cost notifications"
  default     = "zakinssodeinde123@gmail.com"
}
