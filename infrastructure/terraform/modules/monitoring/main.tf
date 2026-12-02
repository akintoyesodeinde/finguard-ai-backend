resource "aws_cloudwatch_log_group" "app" {
  name              = "/${var.project_name}/${var.environment}/application"
  retention_in_days = 30
  tags              = var.tags
}

resource "aws_cloudwatch_metric_alarm" "high_cpu" {
  alarm_name          = "${var.project_name}-${var.environment}-high-cpu"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  metric_name         = "CPUUtilization"
  namespace           = "AWS/EC2"
  period              = 300
  statistic           = "Average"
  threshold           = 85
  alarm_description   = "FinGuard AI sandbox EC2 sustained high CPU utilization (>85% for 15m)"
  dimensions = {
    InstanceId = var.instance_id
  }
  tags = var.tags
}

resource "aws_cloudwatch_metric_alarm" "status_check" {
  alarm_name          = "${var.project_name}-${var.environment}-status-check-failed"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 2
  metric_name         = "StatusCheckFailed"
  namespace           = "AWS/EC2"
  period              = 60
  statistic           = "Maximum"
  threshold           = 1
  alarm_description   = "FinGuard AI sandbox EC2 instance or system status check failed"
  dimensions = {
    InstanceId = var.instance_id
  }
  tags = var.tags
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "instance_id" { type = string }
variable "tags" {
  type    = map(string)
  default = {}
}

output "log_group_name" { value = aws_cloudwatch_log_group.app.name }
output "log_group_arn" { value = aws_cloudwatch_log_group.app.arn }
