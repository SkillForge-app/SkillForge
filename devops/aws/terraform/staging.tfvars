# Staging's choices that are neither secret nor personal (README.md). Not here, on purpose:
#   - secrets: SecureString parameters made by devops/aws/secrets.sh, never in git or in the state;
#   - the account id, the budget emails and the ACME email: TF_VAR_account_id, TF_VAR_budget_emails and
#     TF_VAR_acme_email (README.md, step 6).

instance_type  = "t3.small" # 2 vCPU, 2 GiB: README.md, "Sizing and cost"
root_volume_gb = 30
swap_gb        = 2

# The budget's custom period starts here and runs 210 days: the thresholds count everything spent since.
budget_start = "2026-12-01_00:00"

# How browsers reach staging (README.md, "Ingress"). sslip: Caddy on 443 with Let's Encrypt (ZeroSSL as the
# fallback, with TF_VAR_acme_email), at https://<elastic ip, dashed>.sslip.io (no domain needed). tunnel: Cloudflare Tunnel and no open port; set the two
# hostnames and `secrets.sh --set TUNNEL_TOKEN` first (README.md, "Switching to tunnel mode").
ingress_mode = "sslip"
# tunnel_web_hostname   = "staging.example.org"
# tunnel_files_hostname = "files-staging.example.org"

# production.env's other settings (devops/deploy/production.env.example). fake + fake: the canned pipeline, no
# model calls and no OpenRouter key. KEEP fake while staging is public (sslip mode: anyone can sign up, and every
# new account gets its own spending allowance): real model calls only with sign-up restricted, or in tunnel mode
# behind Cloudflare Access (README.md, "Real LLM calls on a public staging"). Then set real + litellm and add the
# key with `secrets.sh --set OPENROUTER_API_KEY` first (a deploy refuses real without it).
#
# APP_ENV is Backend's environment: production, not staging, so staging runs Backend's exact production checks
# (an https PUBLIC_BASE_URL and S3_PUBLIC_ENDPOINT, both from the ingress; two independent login secrets from
# secrets.sh). All staging mode would add is PREVIEW_ALLOWED_ORIGIN_REGEX (OPS-08's preview origins): switch to
# "staging" when previews are turned on. SKILLFORGE_ENV is AI's profile and stays production.
settings = {
  APP_ENV                 = "production"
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
