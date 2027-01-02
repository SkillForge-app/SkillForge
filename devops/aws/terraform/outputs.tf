output "web_url" {
  description = "The web app"
  value       = "https://${local.web_host}"
}

output "files_url" {
  description = "Package downloads (S3_PUBLIC_ENDPOINT): the API signs links for this host"
  value       = "https://${local.files_host}"
}

output "ingress_mode" {
  value = var.ingress_mode
}

output "public_ip" {
  description = "The Elastic IP: outbound traffic always, and in sslip mode the site's address"
  value       = aws_eip.host.public_ip
}

output "instance_id" {
  description = "Connect: aws ssm start-session --target <this>"
  value       = aws_instance.host.id
}

output "session_command" {
  description = "A shell on the host (Session Manager), from CloudShell. Then: sudo -iu skillforge"
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.host.id}"
}

output "registry" {
  description = "Where the release images live (SKILLFORGE_DEPLOY_REGISTRY on the host)"
  value       = local.registry
}

output "deploy_role_arn" {
  description = "The GitHub repository variable AWS_STAGING_ROLE_ARN (README.md, GitHub settings)"
  value       = data.aws_iam_role.deploy.arn
}

output "backup_bucket" {
  description = "The daily backups, under daily/ (README.md, Backups; devops/runbooks/staging-restore.md)"
  value       = aws_s3_bucket.backup.bucket
}

output "deploy_document" {
  value = aws_ssm_document.deploy.name
}

output "kb_ingest_document" {
  description = "The SSM document the kb-ingest workflow runs (README.md, Knowledge-base ingest)"
  value       = aws_ssm_document.kb_ingest.name
}

output "secret_parameters" {
  description = "SecureString parameters secrets.sh creates; a deploy refuses while one is missing (CRAWLER_DB_PASSWORD aside: only kb-ingest reads it)"
  value       = concat([for n in local.secret_names : "${local.env_path}/${n}"], [local.tunnel_token_param])
}
