# The instance's role: the SSM agent (Session Manager and Run Command), its own parameters, and pulling the
# skillforge-* images. Nothing else. The deploy role GitHub Actions uses is bootstrap.sh's, not Terraform's.

data "aws_iam_policy_document" "host_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "host" {
  name               = "${var.name}-host"
  description        = "SkillForge staging instance: SSM agent, its parameters, pulling its images"
  assume_role_policy = data.aws_iam_policy_document.host_trust.json
}

resource "aws_iam_instance_profile" "host" {
  name = "${var.name}-host"
  role = aws_iam_role.host.name
}

data "aws_iam_policy_document" "host" {
  # The SSM agent's minimum for Session Manager; Run Command uses the same ssmmessages channel. ec2messages is not
  # needed (AWS: "You can safely remove ec2messages:* permissions"). No session logging, so no S3, logs or KMS.
  statement {
    sid = "SsmAgent"
    actions = [
      "ssm:UpdateInstanceInformation",
      "ssmmessages:CreateControlChannel",
      "ssmmessages:CreateDataChannel",
      "ssmmessages:OpenControlChannel",
      "ssmmessages:OpenDataChannel",
    ]
    resources = ["*"]
  }

  # production.env when a deploy runs, the ingress settings every minute, and the tunnel token when cloudflared
  # starts (tunnel mode). Decrypting uses the AWS managed key aws/ssm, whose key policy already allows this
  # account's principals through SSM.
  statement {
    sid     = "ReadItsSettings"
    actions = ["ssm:GetParametersByPath"]
    resources = [
      "arn:aws:ssm:${var.region}:${var.account_id}:parameter${local.env_path}",
      "arn:aws:ssm:${var.region}:${var.account_id}:parameter${local.ingress_path}",
    ]
  }

  statement {
    sid       = "ReadTheTunnelToken"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter${local.tunnel_token_param}"]
  }

  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid       = "PullItsImages"
    actions   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
    resources = [for repo in aws_ecr_repository.image : repo.arn]
  }

  # The daily backup (backup.tf, files/skillforge-backup.sh): new archives under daily/ in the backup bucket, and
  # nothing else there. No read, list or delete, so whoever controls the host can't read old backups or remove them.
  # SSE-S3 needs no KMS permission. One PUT per archive, so no multipart permissions either.
  statement {
    sid       = "PutBackups"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.backup.arn}/daily/*"]
  }
}

resource "aws_iam_role_policy" "host" {
  name   = "staging-host"
  role   = aws_iam_role.host.id
  policy = data.aws_iam_policy_document.host.json
}

resource "aws_iam_role_policy_attachment" "ssm_managed_core" {
  count = var.attach_ssm_managed_core ? 1 : 0

  role       = aws_iam_role.host.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# bootstrap.sh's role, read only for its ARN (the GitHub variable AWS_STAGING_ROLE_ARN). Plan fails here when the
# bootstrap has not run.
data "aws_iam_role" "deploy" {
  name = local.deploy_role_name
}
