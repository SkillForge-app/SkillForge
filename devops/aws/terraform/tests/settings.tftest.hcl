# production.env's settings (variables.tf, var.settings; ssm.tf): Backend's APP_ENV must be production or staging,
# PUBLIC_BASE_URL and S3_PUBLIC_ENDPOINT come from the ingress, and no secret is a setting. A mock provider: no AWS
# credentials and no AWS call.
#   terraform -chdir=devops/aws/terraform init -backend=false && terraform -chdir=devops/aws/terraform test

mock_provider "aws" {
  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{}"
    }
  }
}

variables {
  account_id    = "123456789012"
  acme_email    = "ci@example.org"
  budget_emails = ["ci@example.org"]
  budget_start  = "2026-12-01_00:00"
  settings      = { APP_ENV = "production", SKILLFORGE_ENV = "production" }
}

run "the_ingress_sets_both_urls" {
  command = plan

  assert {
    condition     = contains(keys(aws_ssm_parameter.setting), "PUBLIC_BASE_URL") && contains(keys(aws_ssm_parameter.setting), "S3_PUBLIC_ENDPOINT")
    error_message = "PUBLIC_BASE_URL and S3_PUBLIC_ENDPOINT must be production.env settings made from the ingress."
  }
}

run "app_env_is_required" {
  command = plan

  variables {
    settings = { SKILLFORGE_ENV = "production" }
  }

  expect_failures = [var.settings]
}

run "app_env_development_is_refused" {
  command = plan

  variables {
    settings = { APP_ENV = "development" }
  }

  expect_failures = [var.settings]
}

run "public_base_url_is_not_a_setting" {
  command = plan

  variables {
    settings = { APP_ENV = "production", PUBLIC_BASE_URL = "https://example.org" }
  }

  expect_failures = [var.settings]
}

run "session_secret_is_not_a_setting" {
  command = plan

  variables {
    settings = { APP_ENV = "production", SESSION_SECRET_KEY = "not-here" }
  }

  expect_failures = [var.settings]
}
