locals {
  account_id     = data.aws_caller_identity.current.account_id
  log_group_name = "/${var.project_name}/${var.environment}/application"
  log_group_arn  = "arn:aws:logs:${var.aws_region}:${local.account_id}:log-group:${local.log_group_name}"

  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
    Repository  = "${var.github_owner}/${var.backend_repo}"
    CostCenter  = "sandbox-portfolio"
  }
}

module "networking" {
  source = "../../modules/networking"

  project_name          = var.project_name
  environment           = var.environment
  vpc_cidr              = var.vpc_cidr
  public_subnet_cidr    = var.public_subnet_cidr
  availability_zone     = var.availability_zone
  allowed_ingress_cidrs = var.allowed_ingress_cidrs
  tags                  = local.common_tags
}

module "storage" {
  source = "../../modules/storage"

  project_name = var.project_name
  environment  = var.environment
  account_id   = local.account_id
  tags         = local.common_tags
}

module "iam" {
  source = "../../modules/iam"

  project_name  = var.project_name
  environment   = var.environment
  aws_region    = var.aws_region
  account_id    = local.account_id
  s3_bucket_arn = module.storage.bucket_arn
  log_group_arn = local.log_group_arn
  tags          = local.common_tags
}

module "ec2" {
  source = "../../modules/ec2"

  project_name          = var.project_name
  environment           = var.environment
  aws_region            = var.aws_region
  availability_zone     = var.availability_zone
  subnet_id             = module.networking.public_subnet_id
  security_group_id     = module.networking.security_group_id
  instance_profile_name = module.iam.instance_profile_name
  instance_type         = var.instance_type
  root_volume_size_gb   = var.root_volume_size_gb
  data_volume_size_gb   = var.data_volume_size_gb
  user_data_path        = "${path.module}/../../../ec2/user-data.sh"
  s3_bucket_name        = module.storage.bucket_name
  log_group_name        = local.log_group_name
  dockerhub_owner       = var.dockerhub_owner
  tags                  = local.common_tags
}

module "monitoring" {
  source = "../../modules/monitoring"

  project_name = var.project_name
  environment  = var.environment
  instance_id  = module.ec2.instance_id
  tags         = local.common_tags
}

module "github_oidc" {
  source = "../../modules/github_oidc"

  project_name         = var.project_name
  environment          = var.environment
  aws_region           = var.aws_region
  account_id           = local.account_id
  github_owner         = var.github_owner
  backend_repo         = var.backend_repo
  frontend_repo        = var.frontend_repo
  github_environment   = var.environment
  create_oidc_provider = var.create_github_oidc_provider
  tags                 = local.common_tags
}

module "cognito" {
  source = "../../modules/cognito"

  project_name   = var.project_name
  environment    = var.environment
  aws_region     = var.aws_region
  account_id     = local.account_id
  enable_cognito = var.enable_cognito
  callback_urls  = var.cognito_callback_urls
  logout_urls    = var.cognito_logout_urls
  tags           = local.common_tags
}

module "budgets" {
  source = "../../modules/budgets"

  project_name       = var.project_name
  environment        = var.environment
  monthly_budget_usd = var.monthly_budget_usd
  alert_email        = var.budget_alert_email
}
