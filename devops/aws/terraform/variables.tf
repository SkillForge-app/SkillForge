variable "account_id" {
  description = "The AWS account (12 digits). The provider refuses any other: export TF_VAR_account_id=\"$(aws sts get-caller-identity --query Account --output text)\""
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "account_id is 12 digits."
  }
}

variable "region" {
  description = "Where everything runs. The state backend's region (versions.tf) and bootstrap.sh say eu-north-1 too."
  type        = string
  default     = "eu-north-1"

  validation {
    condition     = var.region == "eu-north-1"
    error_message = "Staging is in eu-north-1: bootstrap.sh's role and the backend name it too."
  }
}

variable "name" {
  description = "Prefix of resource names."
  type        = string
  default     = "skillforge-staging"
}

variable "availability_zone" {
  type    = string
  default = "eu-north-1a"
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "subnet_cidr" {
  type    = string
  default = "10.40.1.0/24"
}

variable "instance_type" {
  description = "x86_64 only (the AMI and the images are amd64). The Free plan allows only its free-tier-eligible types; t3.small is the one that fits the credits (README.md, Sizing). After an upgrade to a paid plan, t3.medium is the next step up."
  type        = string
  default     = "t3.small"

  validation {
    condition     = contains(["t3.small", "c7i-flex.large", "m7i-flex.large", "t3.medium"], var.instance_type)
    error_message = "Use t3.small (default), c7i-flex.large or m7i-flex.large (Free plan), or t3.medium (paid plan). t3.micro (1 GiB) is too small, and the t4g types are arm64."
  }
}

variable "root_volume_gb" {
  description = "Encrypted gp3 root volume: OS, Docker images (current and previous release), the database, objects, backups and the swap file."
  type        = number
  default     = 30

  validation {
    condition     = var.root_volume_gb >= 20 && var.root_volume_gb <= 100
    error_message = "Between 20 and 100 GB."
  }
}

variable "swap_gb" {
  description = "Swap file on the root volume, for memory peaks on a 2 GiB instance."
  type        = number
  default     = 2
}

variable "attach_ssm_managed_core" {
  description = "Also attach AWS's AmazonSSMManagedInstanceCore policy. Off: the host role has only the five SSM agent actions it needs. Turn on only if the instance doesn't show up in Session Manager (README.md, Troubleshooting)."
  type        = bool
  default     = false
}

variable "cloudflared_version" {
  description = "cloudflared release, pinned with the sha256 of its linux-amd64 .deb (GitHub release asset digest)."
  type        = string
  default     = "2026.12.0"
}

variable "cloudflared_deb_sha256" {
  type    = string
  default = "463f9762f77350d19cccfa2e8a518f7d69465af9532ef68427c6d1f740c5417d"

  validation {
    condition     = can(regex("^[0-9a-f]{64}$", var.cloudflared_deb_sha256))
    error_message = "A sha256 in hex."
  }
}

variable "repository_url" {
  description = "The public repository the host clones release tags from (deploy.sh)."
  type        = string
  default     = "https://github.com/SkillForge-app/SkillForge.git"
}

variable "ingress_mode" {
  description = "How browsers reach staging (README.md, Ingress). sslip: Caddy on the host, port 443 open, Let's Encrypt certificates for <ip>.sslip.io names (no domain needed). tunnel: Cloudflare Tunnel, no inbound port at all (needs a domain on Cloudflare, the two hostnames below and the TUNNEL_TOKEN parameter)."
  type        = string
  default     = "sslip"

  validation {
    condition     = contains(["sslip", "tunnel"], var.ingress_mode)
    error_message = "ingress_mode is sslip or tunnel."
  }
}

variable "tunnel_web_hostname" {
  description = "tunnel mode only: the Cloudflare public hostname for the web app (to http://localhost:3000), for example staging.example.org."
  type        = string
  default     = ""

  validation {
    condition     = var.ingress_mode != "tunnel" || can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.tunnel_web_hostname))
    error_message = "tunnel mode needs tunnel_web_hostname, a host name such as staging.example.org."
  }
}

variable "tunnel_files_hostname" {
  description = "tunnel mode only: the Cloudflare public hostname for package downloads (to http://localhost:9000), for example files-staging.example.org."
  type        = string
  default     = ""

  validation {
    condition     = var.ingress_mode != "tunnel" || can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$", var.tunnel_files_hostname))
    error_message = "tunnel mode needs tunnel_files_hostname, a host name such as files-staging.example.org."
  }
}

variable "acme_email" {
  description = "sslip mode: the ACME account email for ZeroSSL, Caddy's fallback when Let's Encrypt can't issue (Caddy gets ZeroSSL's EAB credentials with it; no key needed). Not committed: export TF_VAR_acme_email (README, step 6). It is stored in Parameter Store and Terraform's state, not in git."
  type        = string
  default     = ""

  validation {
    condition     = var.ingress_mode != "sslip" || can(regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\\.[A-Za-z0-9-]+)+$", var.acme_email))
    error_message = "sslip mode needs acme_email, an email address for the ZeroSSL fallback: export TF_VAR_acme_email='team@example.org' (not committed)."
  }
}

variable "caddy_version" {
  description = "Caddy release for sslip mode, pinned with the sha256 of its linux-amd64 .deb (GitHub release asset digest)."
  type        = string
  default     = "2.11.9"
}

variable "caddy_deb_sha256" {
  type    = string
  default = "bbea4aeaadc86b233c168cc33bad9daa1cbce756dc08949b783b45398f8e65cb"

  validation {
    condition     = can(regex("^[0-9a-f]{64}$", var.caddy_deb_sha256))
    error_message = "A sha256 in hex."
  }
}

variable "settings" {
  description = "production.env's settings that are not secrets (devops/deploy/production.env.example). Stored as String parameters; secrets are SecureString parameters made by secrets.sh, never here."
  type        = map(string)

  validation {
    condition = length(setintersection(keys(var.settings), [
      "POSTGRES_PASSWORD", "JWT_SECRET_KEY", "SESSION_SECRET_KEY", "AI_READER_PASSWORD", "S3_ACCESS_KEY",
      "S3_SECRET_KEY", "S3_LEDGER_ACCESS_KEY", "S3_LEDGER_SECRET_KEY", "OPENROUTER_API_KEY", "S3_PUBLIC_ENDPOINT",
      "PUBLIC_BASE_URL", "CRAWLER_DB_PASSWORD",
    ])) == 0
    error_message = "A secret is never a Terraform setting (it would be in git and in the state): use secrets.sh. S3_PUBLIC_ENDPOINT and PUBLIC_BASE_URL come from the ingress (locals.tf)."
  }

  validation {
    condition     = contains(["staging", "production"], lookup(var.settings, "APP_ENV", ""))
    error_message = "settings needs APP_ENV = production or staging: without it Backend runs as development and skips its deployment checks (devops/deploy/production.env.example)."
  }

  validation {
    condition     = length(setintersection(keys(var.settings), ["SKILLFORGE_PIPELINE", "SKILLFORGE_LLM_BACKEND"])) == 0
    error_message = "The LLM mode is not a Terraform setting: devops/aws/llm-mode.sh switches it (README.md, \"LLM mode\"), and Terraform only creates its two parameters (ssm.tf)."
  }

  validation {
    condition     = alltrue([for k in keys(var.settings) : can(regex("^[A-Z][A-Z0-9_]*$", k))])
    error_message = "Setting names are environment variable names (A-Z, 0-9, _)."
  }
}

variable "backup_retention_days" {
  description = "Days each daily backup archive is kept in the backup bucket (backup.tf). A replaced or expired version is kept as many days again."
  type        = number
  default     = 14

  validation {
    condition     = var.backup_retention_days >= 1 && var.backup_retention_days <= 90 && floor(var.backup_retention_days) == var.backup_retention_days
    error_message = "A whole number of days, from 1 to 90."
  }
}

variable "budget_emails" {
  description = "Who gets the budget alerts. Personal data, so not in git: export TF_VAR_budget_emails='[\"you@example.org\"]'."
  type        = list(string)

  validation {
    condition     = length(var.budget_emails) > 0 && alltrue([for e in var.budget_emails : can(regex("^[^@[:space:]]+@[^@[:space:]]+\\.[^@[:space:]]+$", e))])
    error_message = "At least one email address."
  }
}

variable "budget_start" {
  description = "Start of the budget's custom period (YYYY-MM-DD_00:00 UTC). The period runs 210 days, past the Free plan's six months."
  type        = string

  validation {
    condition     = can(regex("^20[0-9]{2}-[01][0-9]-[0-3][0-9]_00:00$", var.budget_start))
    error_message = "YYYY-MM-DD_00:00."
  }
}

variable "budget_limit_usd" {
  description = "The credits the budget measures against."
  type        = number
  default     = 100
}

variable "budget_thresholds_usd" {
  description = "Email when gross spend (before credits) passes each amount."
  type        = list(number)
  default     = [25, 50, 80]
}
