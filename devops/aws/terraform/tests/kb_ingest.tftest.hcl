# The kb-ingest document (ssm.tf; README.md, "Knowledge-base ingest") and its secret, against a mock provider: no
# AWS credentials and no AWS call.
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

run "kb_ingest_document" {
  command = plan

  assert {
    condition     = aws_ssm_document.kb_ingest.name == "skillforge-staging-kb-ingest" && aws_ssm_document.kb_ingest.name == local.kb_ingest_document
    error_message = "The document is skillforge-staging-kb-ingest: bootstrap.sh and kb-ingest.yml name it too."
  }

  # Three values, each with a pattern SSM checks before anything runs: no free-form command can be sent.
  assert {
    condition = (
      yamldecode(aws_ssm_document.kb_ingest.content).parameters.command.allowedPattern == "^(kb-sources|crawler-role)$"
      && yamldecode(aws_ssm_document.kb_ingest.content).parameters.limit.allowedPattern == "^[1-9][0-9]{0,2}$"
      && yamldecode(aws_ssm_document.kb_ingest.content).parameters.apply.allowedPattern == "^(true|false)$"
      && yamldecode(aws_ssm_document.kb_ingest.content).parameters.apply["default"] == "false"
      && length(keys(yamldecode(aws_ssm_document.kb_ingest.content).parameters)) == 3
    )
    error_message = "kb-ingest takes exactly command, limit and apply, each with its allowedPattern, and apply defaults to false."
  }

  # The values reach the script only as quoted arguments, once each.
  assert {
    condition = (
      contains(yamldecode(aws_ssm_document.kb_ingest.content).mainSteps[0].inputs.runCommand, "/bin/bash \"$script\" '{{ command }}' '{{ limit }}' '{{ apply }}' || rc=$?")
      && length(regexall("[{][{]", join("\n", yamldecode(aws_ssm_document.kb_ingest.content).mainSteps[0].inputs.runCommand))) == 3
      && length(aws_ssm_document.kb_ingest.content) < 65536
    )
    error_message = "The kb-ingest document must pass command, limit and apply only as the script's quoted arguments, and stay under SSM's 64 KB."
  }

  # Both files reach the host byte for byte: the decoded lines between each heredoc's markers are the file.
  assert {
    condition = alltrue([
      for h in [["SKILLFORGE_KB_STEPS", "kb-ingest-steps.py", "steps"], ["SKILLFORGE_KB_COMMAND", "kb-ingest-command.sh", "script"]] :
      join("\n", slice(
        yamldecode(aws_ssm_document.kb_ingest.content).mainSteps[0].inputs.runCommand,
        index(yamldecode(aws_ssm_document.kb_ingest.content).mainSteps[0].inputs.runCommand, format("cat > \"$%s\" <<'%s'", h[2], h[0])) + 1,
        index(yamldecode(aws_ssm_document.kb_ingest.content).mainSteps[0].inputs.runCommand, h[0]),
      )) == trimsuffix(file("${path.module}/files/${h[1]}"), "\n")
    ])
    error_message = "A file in the kb-ingest document differs from its file in files/."
  }

  assert {
    condition     = contains(output.secret_parameters, "/skillforge/staging/env/CRAWLER_DB_PASSWORD")
    error_message = "CRAWLER_DB_PASSWORD is one of secrets.sh's parameters."
  }
}

run "crawler_password_is_not_a_setting" {
  command = plan

  variables {
    settings = { APP_ENV = "production", SKILLFORGE_ENV = "production", CRAWLER_DB_PASSWORD = "x" }
  }

  expect_failures = [var.settings]
}
