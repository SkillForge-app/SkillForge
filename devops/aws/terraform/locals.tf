locals {
  # Parameter Store paths. Every parameter directly under env_path becomes a line of the host's production.env when
  # a deploy runs: String parameters for settings (ssm.tf), SecureString parameters for secrets (secrets.sh).
  param_root         = "/skillforge/staging"
  env_path           = "${local.param_root}/env"
  tunnel_token_param = "${local.param_root}/cloudflared/TUNNEL_TOKEN"
  # MODE, WEB_HOST, FILES_HOST: what /usr/local/sbin/skillforge-ingress on the host turns on (ssm.tf).
  ingress_path = "${local.param_root}/ingress"

  # The public names. sslip: sslip.io answers <a-b-c-d>.sslip.io and files-<a-b-c-d>.sslip.io with a.b.c.d, the
  # Elastic IP, so no domain is needed. Downloads get their own host name, not a path: the API signs path-style
  # links (<endpoint>/skillforge-packages/...), and a path prefix stripped by a proxy would break the signature.
  ip_dashed  = replace(aws_eip.host.public_ip, ".", "-")
  web_host   = var.ingress_mode == "sslip" ? "${local.ip_dashed}.sslip.io" : var.tunnel_web_hostname
  files_host = var.ingress_mode == "sslip" ? "files-${local.ip_dashed}.sslip.io" : var.tunnel_files_hostname

  # The images deploy.sh pulls for the production profile (compose.yaml: api and migrate; model-init, worker and
  # compile-worker; web; objectstore-init). The deploy role may push to skillforge-* only (bootstrap.sh).
  images = ["skillforge-api", "skillforge-worker", "skillforge-web", "skillforge-s3tools"]

  # The secrets secrets.sh makes, which production.env.example leaves empty. Listed for the outputs and the check.
  # CRAWLER_DB_PASSWORD too (skillforge_crawler's, for kb-ingest only): production.env.example has it commented out,
  # so a deploy does not need it.
  secret_names = [
    "POSTGRES_PASSWORD", "JWT_SECRET_KEY", "SESSION_SECRET_KEY", "AI_READER_PASSWORD",
    "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_LEDGER_ACCESS_KEY", "S3_LEDGER_SECRET_KEY", "CRAWLER_DB_PASSWORD",
  ]

  # bootstrap.sh's names: change them there too.
  deploy_role_name   = "skillforge-staging-deploy"
  deploy_document    = "skillforge-staging-deploy"
  kb_ingest_document = "skillforge-staging-kb-ingest"

  registry = "${var.account_id}.dkr.ecr.${var.region}.amazonaws.com"
}
