output "vpc_id" {
  description = "Sandbox VPC ID"
  value       = module.networking.vpc_id
}

output "ec2_instance_id" {
  description = "Sandbox EC2 instance ID (target for AWS SSM Session Manager and CI/CD deployment)"
  value       = module.ec2.instance_id
}

output "ec2_public_ip" {
  description = "Elastic IP attached to FinGuard AI sandbox Nginx reverse proxy"
  value       = module.ec2.public_ip
}

output "ec2_launch_template_id" {
  description = "Reusable EC2 Launch Template ID"
  value       = module.ec2.launch_template_id
}

output "persistent_data_volume_id" {
  description = "Encrypted gp3 EBS volume ID storing MySQL data and ML artifacts"
  value       = module.ec2.data_volume_id
}

output "s3_artifacts_bucket" {
  description = "Private encrypted S3 bucket for ML models, evidence, reports, and MySQL backups"
  value       = module.storage.bucket_name
}

output "github_deploy_role_arn" {
  description = "AWS IAM Role ARN assumed via GitHub OIDC by backend & frontend deployment workflows"
  value       = module.github_oidc.deploy_role_arn
}

output "cloudwatch_log_group" {
  description = "CloudWatch log group receiving structured application logs"
  value       = module.monitoring.log_group_name
}

output "cognito_user_pool_id" {
  description = "Amazon Cognito User Pool ID (when enable_cognito = true)"
  value       = module.cognito.user_pool_id
}

output "cognito_client_id" {
  description = "Amazon Cognito public PKCE client ID"
  value       = module.cognito.user_pool_client_id
}

output "cognito_oidc_issuer_url" {
  description = "OIDC Discovery Issuer URL for Cognito"
  value       = module.cognito.oidc_issuer_url
}
