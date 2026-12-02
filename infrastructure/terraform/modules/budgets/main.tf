# Monthly AWS cost notification budget.
# IMPORTANT: AWS Budgets send email alerts ONLY — they do NOT automatically stop spending.

resource "aws_budgets_budget" "monthly_sandbox" {
  name         = "${var.project_name}-${var.environment}-monthly-budget"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}

variable "project_name" { type = string }
variable "environment" { type = string }
variable "monthly_budget_usd" {
  type    = number
  default = 85
}
variable "alert_email" { type = string }

output "budget_name" { value = aws_budgets_budget.monthly_sandbox.name }
