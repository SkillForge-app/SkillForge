# Parameter Store: the stack's settings (here) and secrets (secrets.sh, never here), and the deploy command.

# Non-secret production.env lines, as String parameters. Standard tier: free.
resource "aws_ssm_parameter" "setting" {
  # S3_PUBLIC_ENDPOINT and PUBLIC_BASE_URL follow the ingress: the API signs download links for the files host, and
  # Backend checks browser origins and builds OAuth callbacks from the web host (the web_url output). They reach the
  # stack at the next deploy (production.env is written at each one).
  for_each = merge(var.settings, {
    S3_PUBLIC_ENDPOINT = "https://${local.files_host}"
    PUBLIC_BASE_URL    = "https://${local.web_host}"
  })

  name        = "${local.env_path}/${each.key}"
  type        = "String"
  tier        = "Standard"
  value       = each.value
  description = "production.env setting (devops/aws/terraform/staging.tfvars)"
}

# The LLM mode, two production.env lines: fake = fake + fake (the canned pipeline, no model calls), real = real +
# litellm (OpenRouter). devops/aws/llm-mode.sh switches it, with the OpenRouter key and a redeploy. Terraform only
# creates the parameters, as fake, and then ignores their values, so an apply never undoes a switch. llm-mode.sh
# writes the same description, so its writes show no drift either.
locals {
  llm_mode_description = "LLM mode: devops/aws/llm-mode.sh switches it (Terraform only creates it)"
}

resource "aws_ssm_parameter" "llm_mode" {
  for_each = { SKILLFORGE_PIPELINE = "fake", SKILLFORGE_LLM_BACKEND = "fake" }

  name        = "${local.env_path}/${each.key}"
  type        = "String"
  tier        = "Standard"
  value       = each.value
  description = local.llm_mode_description

  lifecycle {
    ignore_changes = [value]
  }
}

# Both were in var.settings before llm-mode.sh existed: the same parameters, not new ones.
moved {
  from = aws_ssm_parameter.setting["SKILLFORGE_PIPELINE"]
  to   = aws_ssm_parameter.llm_mode["SKILLFORGE_PIPELINE"]
}

moved {
  from = aws_ssm_parameter.setting["SKILLFORGE_LLM_BACKEND"]
  to   = aws_ssm_parameter.llm_mode["SKILLFORGE_LLM_BACKEND"]
}

# What the host's ingress turns on (files/skillforge-ingress.sh reads these every minute): sslip starts Caddy for
# WEB_HOST and FILES_HOST and stops cloudflared; tunnel stops Caddy and starts cloudflared (which needs the
# TUNNEL_TOKEN parameter). The security group changes in the same apply (network.tf). ACME_EMAIL (sslip only) is
# the ZeroSSL account for Caddy's fallback issuer; it comes from TF_VAR_acme_email, never from git.
resource "aws_ssm_parameter" "ingress" {
  for_each = merge(
    {
      MODE       = var.ingress_mode
      WEB_HOST   = local.web_host
      FILES_HOST = local.files_host
    },
    var.ingress_mode == "sslip" ? { ACME_EMAIL = var.acme_email } : {},
  )

  name        = "${local.ingress_path}/${each.key}"
  type        = "String"
  tier        = "Standard"
  value       = each.value
  description = "Ingress for the staging host (devops/aws/terraform, var.ingress_mode)"
}

# The only thing GitHub Actions may run on the instance (bootstrap.sh's role): deploy a release tag, roll back, or
# print the status. allowedPattern is checked by SSM before anything runs, and the value reaches the script as an
# argument, never as code. The script is files/deploy-command.sh; it runs as root and runs deploy.sh as skillforge.
# Every run, status included, first installs files/skillforge-backup.sh as /usr/local/sbin/skillforge-backup, and
# deploy-command.sh has it write the daily backup timer: user_data runs only on the first boot, so this is how the
# running host gets the backup and its updates (README.md, "Backups").
resource "aws_ssm_document" "deploy" {
  name            = local.deploy_document
  document_type   = "Command"
  document_format = "YAML"
  target_type     = "/AWS::EC2::Instance"

  lifecycle {
    precondition {
      # SSM would read "{{" in a script as a parameter (and "{{ssm:...}}" as a parameter lookup).
      condition = alltrue([
        for f in ["deploy-command.sh", "skillforge-backup.sh"] : !strcontains(file("${path.module}/files/${f}"), "{{")
      ])
      error_message = "files/deploy-command.sh and files/skillforge-backup.sh must not contain \"{{\": SSM substitutes it."
    }
  }

  content = yamlencode({
    schemaVersion = "2.2"
    description   = "SkillForge staging: deploy a release tag with devops/deploy/deploy.sh, roll back, or print the status (devops/aws/README.md)"
    parameters = {
      action = {
        type           = "String"
        description    = "vX.Y.Z or vX.Y.Z-rc.N to deploy that tag; rollback; or status"
        allowedPattern = "^(v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)(-rc\\.[1-9][0-9]*)?|rollback|status)$"
      }
    }
    mainSteps = [
      {
        action = "aws:runShellScript"
        name   = "deploy"
        inputs = {
          timeoutSeconds = "3600"
          # The script goes into a file and runs with bash (SSM's own shell is sh), with the action as $1.
          runCommand = concat(
            [
              "set -eu",
              "tool=\"$(mktemp /root/skillforge-backup.XXXXXX)\"",
              "cat > \"$tool\" <<'SKILLFORGE_BACKUP_TOOL'",
            ],
            split("\n", trimsuffix(file("${path.module}/files/skillforge-backup.sh"), "\n")),
            [
              "SKILLFORGE_BACKUP_TOOL",
              "install -m 0755 \"$tool\" /usr/local/sbin/skillforge-backup",
              "rm -f \"$tool\"",
              "script=\"$(mktemp /root/skillforge-deploy.XXXXXX)\"",
              "cat > \"$script\" <<'SKILLFORGE_DEPLOY_COMMAND'",
            ],
            split("\n", trimsuffix(file("${path.module}/files/deploy-command.sh"), "\n")),
            [
              "SKILLFORGE_DEPLOY_COMMAND",
              "rc=0",
              "SKILLFORGE_REGION='${var.region}' SKILLFORGE_REGISTRY='${local.registry}' SKILLFORGE_ENV_PATH='${local.env_path}' SKILLFORGE_REPO_URL='${var.repository_url}' SKILLFORGE_BACKUP_BUCKET='${aws_s3_bucket.backup.bucket}' /bin/bash \"$script\" '{{ action }}' || rc=$?",
              "rm -f \"$script\"",
              "exit \"$rc\"",
            ],
          )
        }
      },
    ]
  })
}
