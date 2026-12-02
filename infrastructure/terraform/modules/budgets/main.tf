# Free-Tier Notification-Only AWS Cost Budget ($0.00/mo; zero paid budget actions or reports).
# Sends alerts to zakinssodeinde123@gmail.com at $0.01 (0.2%), $1.00 (20%), and $5.00 (100% actual & forecasted).
# IMPORTANT: AWS Budgets send email notifications ONLY — they do NOT automatically stop spending.

resource "aws_budgets_budget" "sandbox_low_cost_guard" {
  name         = "${var.project_name}-${var.environment}-free-tier-guard"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # Alert 1: $0.01 actual spend (0.2% of $5.00 budget) — catches first penny immediately!
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 0.2
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  # Alert 2: $1.00 actual spend (20% of $5.00 budget)
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 20
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  # Alert 3: $5.00 actual spend (100% of $5.00 budget)
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  # Alert 4: $5.00 forecasted spend (100% forecasted)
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
  default = 5
}
variable "alert_email" {
  type    = string
  default = "zakinssodeinde123@gmail.com"
}

output "budget_name" { value = aws_budgets_budget.sandbox_low_cost_guard.name }
