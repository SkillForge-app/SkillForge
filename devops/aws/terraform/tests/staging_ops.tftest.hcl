# The LLM mode parameters (ssm.tf, llm-mode.sh) and the daily backups (backup.tf, iam.tf, files/skillforge-backup.sh),
# against a mock provider: no AWS credentials and no AWS call.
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

run "llm_mode_starts_fake_and_is_not_a_setting" {
  command = plan

  assert {
    condition = alltrue([
      for k in ["SKILLFORGE_PIPELINE", "SKILLFORGE_LLM_BACKEND"] :
      nonsensitive(aws_ssm_parameter.llm_mode[k].value) == "fake" && !contains(keys(aws_ssm_parameter.setting), k)
    ])
    error_message = "Both LLM mode parameters must start as fake, in aws_ssm_parameter.llm_mode and not in settings."
  }

  assert {
    condition     = strcontains(file("${path.module}/../llm-mode.sh"), "DESCRIPTION=\"${local.llm_mode_description}\"")
    error_message = "llm-mode.sh must write the parameters with local.llm_mode_description, or every switch shows as drift."
  }
}

run "llm_mode_in_settings_is_refused" {
  command = plan

  variables {
    settings = { APP_ENV = "production", SKILLFORGE_ENV = "production", SKILLFORGE_LLM_BACKEND = "litellm" }
  }

  expect_failures = [var.settings]
}

run "backup_bucket" {
  command = plan

  assert {
    condition     = aws_s3_bucket.backup.bucket == "skillforge-staging-backups-123456789012" && !aws_s3_bucket.backup.force_destroy
    error_message = "The backup bucket is skillforge-staging-backups-<account>, and destroy must not empty it by itself."
  }

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.backup.block_public_acls,
      aws_s3_bucket_public_access_block.backup.block_public_policy,
      aws_s3_bucket_public_access_block.backup.ignore_public_acls,
      aws_s3_bucket_public_access_block.backup.restrict_public_buckets,
    ])
    error_message = "The backup bucket must block every kind of public access."
  }

  assert {
    condition     = aws_s3_bucket_versioning.backup.versioning_configuration[0].status == "Enabled"
    error_message = "The backup bucket must be versioned."
  }

  assert {
    condition = alltrue(flatten([
      for r in aws_s3_bucket_server_side_encryption_configuration.backup.rule :
      [for d in r.apply_server_side_encryption_by_default : d.sse_algorithm == "AES256"]
    ]))
    error_message = "The backup bucket must encrypt with SSE-S3."
  }

  assert {
    condition = (
      aws_s3_bucket_lifecycle_configuration.backup.rule[0].status == "Enabled"
      && aws_s3_bucket_lifecycle_configuration.backup.rule[0].expiration[0].days == 14
      && aws_s3_bucket_lifecycle_configuration.backup.rule[0].noncurrent_version_expiration[0].noncurrent_days == 14
    )
    error_message = "Archives, and replaced or expired versions, are kept 14 days."
  }
}

# apply (mocked): the policy documents' inputs need the bucket's ARN.
run "host_may_only_put_backups" {
  command = apply

  assert {
    condition = alltrue([
      for s in data.aws_iam_policy_document.host.statement : s.sid == "PutBackups" ? (
        s.actions == toset(["s3:PutObject"]) && s.resources == toset(["${aws_s3_bucket.backup.arn}/daily/*"])
      ) : !anytrue([for a in s.actions : startswith(a, "s3:")])
    ])
    error_message = "The host role's only S3 permission is s3:PutObject on the backup bucket's daily/."
  }

  assert {
    condition     = length([for s in data.aws_iam_policy_document.host.statement : s if s.sid == "PutBackups"]) == 1
    error_message = "The host role must have the PutBackups statement."
  }

  # The YAML folds long lines, so the commands are checked decoded.
  assert {
    condition = (
      contains(yamldecode(aws_ssm_document.deploy.content).mainSteps[0].inputs.runCommand, "install -m 0755 \"$tool\" /usr/local/sbin/skillforge-backup")
      && anytrue([for l in yamldecode(aws_ssm_document.deploy.content).mainSteps[0].inputs.runCommand : strcontains(l, "SKILLFORGE_BACKUP_BUCKET='${aws_s3_bucket.backup.bucket}'")])
      && length(aws_ssm_document.deploy.content) < 65536
    )
    error_message = "The deploy document must install skillforge-backup, pass the bucket, and stay under SSM's 64 KB."
  }

  # Both scripts reach the host byte for byte: the decoded lines between each heredoc's markers are the file.
  assert {
    condition = alltrue([
      for h in [["SKILLFORGE_BACKUP_TOOL", "skillforge-backup.sh", "tool"], ["SKILLFORGE_DEPLOY_COMMAND", "deploy-command.sh", "script"]] :
      join("\n", slice(
        yamldecode(aws_ssm_document.deploy.content).mainSteps[0].inputs.runCommand,
        index(yamldecode(aws_ssm_document.deploy.content).mainSteps[0].inputs.runCommand, format("cat > \"$%s\" <<'%s'", h[2], h[0])) + 1,
        index(yamldecode(aws_ssm_document.deploy.content).mainSteps[0].inputs.runCommand, h[0]),
      )) == trimsuffix(file("${path.module}/files/${h[1]}"), "\n")
    ])
    error_message = "A script in the deploy document differs from its file in files/."
  }
}
