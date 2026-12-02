# FinGuard AI Private Single-AZ Amazon RDS MySQL 8.4 LTS Module
# Strictly configured for AWS Free Tier eligibility and zero surprise charges:
# - db.t3.micro (2 vCPU, 1 GiB RAM)
# - MySQL 8.4 LTS
# - 20 GiB gp2 (Free Tier eligible! NOTE: gp3 is NOT Free Tier eligible on RDS)
# - max_allocated_storage = 0 (storage autoscaling DISABLED)
# - Single-AZ, publicly_accessible = false, encrypted at rest, TLS required
# - ZERO paid Enhanced Monitoring, ZERO Performance Insights, ZERO Read Replicas

resource "aws_db_parameter_group" "mysql84" {
  name        = "${var.project_name}-${var.environment}-mysql84-params"
  family      = "mysql8.4"
  description = "FinGuard AI MySQL 8.4 LTS TLS-enforced UTC parameter group"

  parameter {
    name  = "require_secure_transport"
    value = "1"
  }

  parameter {
    name  = "time_zone"
    value = "+00:00"
  }

  parameter {
    name  = "character_set_server"
    value = "utf8mb4"
  }

  parameter {
    name  = "collation_server"
    value = "utf8mb4_0900_ai_ci"
  }

  tags = var.tags
}

resource "aws_db_instance" "mysql" {
  identifier     = "${var.project_name}-${var.environment}-mysql"
  engine         = "mysql"
  engine_version = var.engine_version
  instance_class = var.instance_class

  # Strictly 20 GiB gp2 with autoscaling DISABLED for AWS Free Tier compliance.
  allocated_storage     = var.allocated_storage_gb
  max_allocated_storage = 0
  storage_type          = var.storage_type
  storage_encrypted     = true

  db_name  = var.db_name
  username = var.db_admin_username
  password = var.db_admin_password
  port     = 3306

  multi_az               = false
  publicly_accessible    = false
  db_subnet_group_name   = var.db_subnet_group_name
  vpc_security_group_ids = [var.rds_security_group_id]
  parameter_group_name   = aws_db_parameter_group.mysql84.name

  # Smallest supported automated retention (1 day) within 20 GB Free Tier backup storage.
  backup_retention_period    = var.backup_retention_days
  backup_window              = "03:00-04:00"
  maintenance_window         = "sun:04:30-sun:05:30"
  auto_minor_version_upgrade = true

  # Disable all chargeable monitoring add-ons.
  monitoring_interval             = 0
  performance_insights_enabled    = false
  enabled_cloudwatch_logs_exports = []

  # Sandbox teardown friendliness (prevents orphaned paid final snapshots on destroy).
  deletion_protection      = false
  skip_final_snapshot      = true
  delete_automated_backups = true
  apply_immediately        = true
  copy_tags_to_snapshot    = true

  tags = merge(var.tags, {
    Name = "${var.project_name}-${var.environment}-mysql"
  })
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "engine_version" {
  type    = string
  default = "8.4"
}
variable "instance_class" {
  type    = string
  default = "db.t3.micro"
}
variable "allocated_storage_gb" {
  type    = number
  default = 20
}
variable "storage_type" {
  type    = string
  default = "gp2"
}
variable "db_name" {
  type    = string
  default = "finguard_ai_db"
}
variable "db_admin_username" {
  type    = string
  default = "finguard_admin"
}
variable "db_admin_password" {
  type      = string
  sensitive = true
}
variable "db_subnet_group_name" { type = string }
variable "rds_security_group_id" { type = string }
variable "backup_retention_days" {
  type    = number
  default = 1
}
variable "tags" {
  type    = map(string)
  default = {}
}

output "db_instance_id" { value = aws_db_instance.mysql.identifier }
output "db_endpoint" { value = aws_db_instance.mysql.address }
output "db_port" { value = aws_db_instance.mysql.port }
output "db_name" { value = aws_db_instance.mysql.db_name }
output "db_engine_version_actual" { value = aws_db_instance.mysql.engine_version_actual }
