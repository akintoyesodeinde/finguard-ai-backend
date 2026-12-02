variable "project_name" {
  type        = string
  description = "Short DNS-safe project prefix"
  default     = "finguard-ai"
}

variable "environment" {
  type        = string
  description = "Deployment environment identifier"
  default     = "sandbox"
}

variable "aws_region" {
  type        = string
  description = "Target AWS region for sandbox deployment"
  default     = "us-east-1"
}

variable "availability_zone" {
  type        = string
  description = "Availability zone for single-host sandbox subnet and persistent EBS volume"
  default     = "us-east-1a"
}

variable "expected_aws_account_id" {
  type        = string
  description = "12-digit AWS account ID permitted for this sandbox state (safety guardrail)"
}

variable "vpc_cidr" {
  type    = string
  default = "10.42.0.0/16"
}

variable "public_subnet_cidr" {
  type    = string
  default = "10.42.1.0/24"
}

variable "allowed_ingress_cidrs" {
  type        = list(string)
  description = "CIDRs permitted to reach HTTPS (443) and HTTP redirect (80)"
  default     = ["0.0.0.0/0"]
}

variable "instance_type" {
  type        = string
  description = "EC2 instance size (t3.large = 2 vCPU / 8 GiB RAM fits the full FinGuard AI sandbox stack)"
  default     = "t3.large"
}

variable "root_volume_size_gb" {
  type    = number
  default = 40
}

variable "data_volume_size_gb" {
  type    = number
  default = 30
}

variable "github_owner" {
  type        = string
  description = "GitHub user or organization owning the two FinGuard AI repositories"
  default     = "akintoyesodeinde"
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
  description = "Docker Hub namespace holding finguard-ai-backend and finguard-ai-frontend images"
  default     = "akintoyesodeinde"
}

variable "create_github_oidc_provider" {
  type        = bool
  description = "Set to false if token.actions.githubusercontent.com OIDC provider already exists in this AWS account"
  default     = true
}

variable "enable_cognito" {
  type        = bool
  description = "Provision Amazon Cognito User Pool for AWS sandbox OIDC+PKCE authentication"
  default     = true
}

variable "cognito_callback_urls" {
  type    = list(string)
  default = ["https://sandbox.finguard-ai.local/api/v1/auth/oidc/callback"]
}

variable "cognito_logout_urls" {
  type    = list(string)
  default = ["https://sandbox.finguard-ai.local/login"]
}

variable "monthly_budget_usd" {
  type        = number
  description = "AWS Budgets email notification threshold in USD (alerts only; does not auto-stop)"
  default     = 85
}

variable "budget_alert_email" {
  type        = string
  description = "Email address to receive AWS Budgets 80% actual and 100% forecasted cost alerts"
}
