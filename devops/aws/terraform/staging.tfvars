# Staging's choices that are neither secret nor personal (README.md). Not here, on purpose:
#   - secrets: SecureString parameters made by devops/aws/secrets.sh, never in git or in the state;
#   - the account id and the budget emails: TF_VAR_account_id and TF_VAR_budget_emails (README.md, step 6).

instance_type  = "t3.small" # 2 vCPU, 2 GiB: README.md, "Sizing and cost"
root_volume_gb = 30
swap_gb        = 2

# The budget's custom period starts here and runs 210 days: the thresholds count everything spent since.
budget_start = "2026-12-01_00:00"

# The Cloudflare Tunnel hostname for package downloads (README.md, "Cloudflare"). Required: set it once the
# hostname exists, then commit it (it is a public URL, not a secret).
# s3_public_endpoint = "https://files-staging.example.org"

# production.env's other settings (devops/deploy/production.env.example). fake + fake: the canned pipeline, no
# model calls and no OpenRouter key. For real model calls, set real + litellm and add the key with
# `secrets.sh --set OPENROUTER_API_KEY` first (a deploy refuses real without it).
settings = {
  SKILLFORGE_ENV          = "production"
  SKILLFORGE_PIPELINE     = "fake"
  SKILLFORGE_LLM_BACKEND  = "fake"
  PACKAGE_STORAGE_ENABLED = "true"
  WEB_PORT                = "3000"
  API_PORT                = "8000"
  S3_PORT                 = "9000"
  POSTGRES_PORT           = "5433"
  REDIS_PORT              = "6379"
}
