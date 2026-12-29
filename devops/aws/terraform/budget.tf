# The budget alarm: email at $25, $50 and $80 of gross spend over the whole staging period.
#
# Gross means BEFORE credits. A budget counts credits by default, and while the $100 of credits cover the bill the
# net cost is $0, so a default budget would never fire. Credits and refunds are filtered out (FilterExpression and
# Metrics, which AWS recommends over the deprecated CostTypes).
#
# One CUSTOM period instead of a monthly budget, so the thresholds are cumulative across months, as the credits are.
# AWS deletes the budget after its end date. Budgets refresh about three times a day: an alert can be hours behind.
# One budget with notifications only (no actions) costs nothing.

locals {
  budget_end = formatdate("YYYY-MM-DD_00:00", timeadd("${replace(var.budget_start, "_00:00", "")}T00:00:00Z", "${210 * 24}h"))
}

resource "aws_budgets_budget" "credits" {
  name              = "${var.name}-credits"
  budget_type       = "COST"
  limit_amount      = format("%.2f", var.budget_limit_usd)
  limit_unit        = "USD"
  time_unit         = "CUSTOM"
  time_period_start = var.budget_start
  time_period_end   = local.budget_end
  metrics           = ["UnblendedCost"]

  filter_expression {
    not {
      dimensions {
        key    = "RECORD_TYPE"
        values = ["Credit", "Refund"]
      }
    }
  }

  dynamic "notification" {
    for_each = var.budget_thresholds_usd

    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "ABSOLUTE_VALUE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = var.budget_emails
    }
  }
}
