locals {
  # Parameter Store paths. Every parameter directly under env_path becomes a line of the host's production.env when
  # a deploy runs: String parameters for settings (ssm.tf), SecureString parameters for secrets (secrets.sh).
  param_root         = "/skillforge/staging"
  env_path           = "${local.param_root}/env"
  tunnel_token_param = "${local.param_root}/cloudflared/TUNNEL_TOKEN"

  # The images deploy.sh pulls for the production profile (compose.yaml: api and migrate; model-init, worker and
  # compile-worker; web; objectstore-init). The deploy role may push to skillforge-* only (bootstrap.sh).
  images = ["skillforge-api", "skillforge-worker", "skillforge-web", "skillforge-s3tools"]

  # The secrets secrets.sh makes, which production.env.example leaves empty. Listed for the outputs and the check.
  secret_names = [
    "POSTGRES_PASSWORD", "JWT_SECRET_KEY", "AI_READER_PASSWORD",
    "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_LEDGER_ACCESS_KEY", "S3_LEDGER_SECRET_KEY",
  ]

  # bootstrap.sh's names: change them there too.
  deploy_role_name = "skillforge-staging-deploy"
  deploy_document  = "skillforge-staging-deploy"

  registry = "${var.account_id}.dkr.ecr.${var.region}.amazonaws.com"
}
