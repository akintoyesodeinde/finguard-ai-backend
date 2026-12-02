# FinGuard AI AWS Sandbox — Ultra-Low-Cost Free Trial Architecture
# Provisions strictly:
# - 1 EC2 micro instance via Launch Template + Standard CPU credits + IMDSv2 + user-data.sh
# - 1 Single-AZ Private Amazon RDS MySQL 8.4 LTS db.t3.micro (20 GiB gp2, autoscaling disabled)
# - 3 Dedicated Least-Privilege IAM Roles (EC2 Instance + Backend OIDC Deploy + Frontend OIDC Deploy)
# - Minimal Private S3 bucket + Free SSM Standard Parameter Store + Free $0.01/$1/$5 AWS Budget alerts
# ZERO NAT Gateways, ZERO Load Balancers, ZERO EKS/ECS/ElastiCache/MQ, ZERO static AWS keys.

locals {
  account_id = data.aws_caller_identity.current.account_id

  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "Terraform"
    OwnerEmail  = var.budget_alert_email
    Repository  = "${var.github_owner}/${var.backend_repo}"
    CostCenter  = "finguard-free-trial-sandbox"
  }
}

module "networking" {
  source = "../../modules/networking"

  project_name             = var.project_name
  environment              = var.environment
  vpc_cidr                 = var.vpc_cidr
  public_subnet_cidr       = var.public_subnet_cidr
  private_db_subnet_a_cidr = var.private_db_subnet_a_cidr
  private_db_subnet_b_cidr = var.private_db_subnet_b_cidr
  primary_az               = var.primary_az
  secondary_az             = var.secondary_az
  allowed_ingress_cidrs    = var.allowed_ingress_cidrs
  tags                     = local.common_tags
}

module "rds" {
  source = "../../modules/rds"

  project_name          = var.project_name
  environment           = var.environment
  engine_version        = var.rds_engine_version
  instance_class        = var.rds_instance_class
  allocated_storage_gb  = var.rds_allocated_storage_gb
  storage_type          = var.rds_storage_type
  db_name               = var.rds_db_name
  db_admin_username     = var.rds_admin_username
  db_admin_password     = var.rds_admin_password
  db_subnet_group_name  = module.networking.db_subnet_group_name
  rds_security_group_id = module.networking.rds_security_group_id
  backup_retention_days = var.rds_backup_retention_days
  tags                  = local.common_tags
}

module "storage" {
  source = "../../modules/storage"

  project_name                 = var.project_name
  environment                  = var.environment
  account_id                   = local.account_id
  rds_endpoint                 = module.rds.db_endpoint
  rds_port                     = module.rds.db_port
  rds_db_name                  = module.rds.db_name
  force_destroy_sandbox_bucket = var.force_destroy_sandbox_bucket
  bootstrap_files = {
    "compose.aws.yaml"    = "${path.module}/../../../deployment/compose.aws.yaml"
    "nginx.conf"          = "${path.module}/../../../deployment/nginx.conf"
    "finguard-ai.service" = "${path.module}/../../../ec2/finguard-ai.service"
    "deploy-backend.sh"   = "${path.module}/../../../deployment/deploy-backend.sh"
    "deploy-frontend.sh"  = "${path.module}/../../../deployment/deploy-frontend.sh"
    "migrate-database.sh" = "${path.module}/../../../deployment/migrate-database.sh"
    "health-check.sh"     = "${path.module}/../../../deployment/health-check.sh"
    "rollback.sh"         = "${path.module}/../../../deployment/rollback.sh"
  }
  tags = local.common_tags
}

module "iam" {
  source = "../../modules/iam"

  project_name  = var.project_name
  environment   = var.environment
  aws_region    = var.aws_region
  account_id    = local.account_id
  s3_bucket_arn = module.storage.bucket_arn
  tags          = local.common_tags
}

module "ec2" {
  source = "../../modules/ec2"

  project_name            = var.project_name
  environment             = var.environment
  aws_region              = var.aws_region
  subnet_id               = module.networking.public_subnet_id
  security_group_id       = module.networking.ec2_security_group_id
  instance_profile_name   = module.iam.instance_profile_name
  instance_type           = var.ec2_instance_type
  root_volume_size_gb     = var.ec2_root_volume_size_gb
  create_eip              = var.create_eip
  enable_swap_file        = var.enable_swap_file
  user_data_path          = "${path.module}/../../../ec2/user-data.sh"
  s3_bucket_name          = module.storage.bucket_name
  bootstrap_manifest_hash = module.storage.bootstrap_manifest_hash
  dockerhub_owner         = var.dockerhub_owner
  rds_endpoint            = module.rds.db_endpoint
  rds_port                = module.rds.db_port
  rds_db_name             = module.rds.db_name
  backend_image_tag       = var.backend_image_tag
  frontend_image_tag      = var.frontend_image_tag
  tags                    = local.common_tags
}

module "github_oidc" {
  source = "../../modules/github_oidc"

  project_name         = var.project_name
  environment          = var.environment
  aws_region           = var.aws_region
  account_id           = local.account_id
  ec2_instance_id      = module.ec2.instance_id
  github_owner         = var.github_owner
  backend_repo         = var.backend_repo
  frontend_repo        = var.frontend_repo
  github_environment   = var.environment
  create_oidc_provider = var.create_github_oidc_provider
  tags                 = local.common_tags
}

module "budgets" {
  source = "../../modules/budgets"

  project_name       = var.project_name
  environment        = var.environment
  monthly_budget_usd = var.monthly_budget_usd
  alert_email        = var.budget_alert_email
}
