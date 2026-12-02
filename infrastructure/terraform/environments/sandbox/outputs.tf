output "vpc_id" {
  description = "Sandbox VPC ID"
  value       = module.networking.vpc_id
}

output "ec2_instance_id" {
  description = "FinGuard AI single micro EC2 instance ID (SSM management & GitHub CD target)"
  value       = module.ec2.instance_id
}

output "ec2_launch_template_id" {
  description = "FinGuard AI EC2 Launch Template ID"
  value       = module.ec2.launch_template_id
}

output "ec2_launch_template_version" {
  description = "Latest version of the FinGuard AI EC2 Launch Template"
  value       = module.ec2.launch_template_latest_version
}

output "ec2_public_ip" {
  description = "Public IPv4 address of the FinGuard AI EC2 Nginx reverse proxy"
  value       = module.ec2.public_ip
}

output "rds_instance_id" {
  description = "Private Amazon RDS MySQL 8.4 LTS instance identifier"
  value       = module.rds.db_instance_id
}

output "rds_endpoint" {
  description = "Private VPC endpoint hostname for Amazon RDS MySQL 8.4 LTS (not publicly accessible)"
  value       = module.rds.db_endpoint
}

output "rds_engine_version" {
  description = "Actual Amazon RDS MySQL 8.4 engine version provisioned"
  value       = module.rds.db_engine_version_actual
}

output "s3_artifacts_bucket" {
  description = "Private encrypted S3 bucket for ML artifacts, evidence, reports, and backups"
  value       = module.storage.bucket_name
}

output "ec2_instance_role_arn" {
  description = "FinGuardAI-EC2-InstanceRole ARN"
  value       = module.iam.instance_role_arn
}

output "backend_deploy_role_arn" {
  description = "FinGuardAI-Backend-DeploymentRole ARN (set as GitHub var AWS_DEPLOY_ROLE_ARN in finguard-ai-backend)"
  value       = module.github_oidc.backend_deploy_role_arn
}

output "frontend_deploy_role_arn" {
  description = "FinGuardAI-Frontend-DeploymentRole ARN (set as GitHub var AWS_DEPLOY_ROLE_ARN in finguard-ai-frontend)"
  value       = module.github_oidc.frontend_deploy_role_arn
}

output "budget_name" {
  description = "Free-Tier AWS Budgets notification guard ($0.01 / $1 / $5 alerts)"
  value       = module.budgets.budget_name
}
