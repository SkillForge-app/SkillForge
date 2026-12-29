# The staging host: one EC2 instance running the compose stack with devops/deploy/deploy.sh, unchanged. No key pair
# and no SSH: a person connects with SSM Session Manager, and GitHub Actions deploys with the SSM document in ssm.tf.

# Every new EBS volume in this region is encrypted (the account setting), not only this instance's.
resource "aws_ebs_encryption_by_default" "on" {
  enabled = true
}

# Canonical's current Ubuntu 24.04 LTS image. Read once: ignore_changes below keeps a newer image from replacing
# the instance (and its data).
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

locals {
  # The first-boot script (files/user-data.sh), after its values as shell assignments and the two host tools
  # (files/skillforge-aws.py, files/skillforge-ingress.sh). Only fixed strings from this configuration: nothing a
  # user types reaches the script. The ingress MODE is NOT here: the host reads it from Parameter Store every
  # minute, so changing var.ingress_mode never needs a new instance.
  user_data = join("\n", [
    "#!/bin/bash",
    "set -euo pipefail",
    "SKILLFORGE_REGION='${var.region}'",
    "SKILLFORGE_SWAP_GB='${var.swap_gb}'",
    "SKILLFORGE_CLOUDFLARED_VERSION='${var.cloudflared_version}'",
    "SKILLFORGE_CLOUDFLARED_SHA256='${var.cloudflared_deb_sha256}'",
    "SKILLFORGE_CADDY_VERSION='${var.caddy_version}'",
    "SKILLFORGE_CADDY_SHA256='${var.caddy_deb_sha256}'",
    "SKILLFORGE_TUNNEL_TOKEN_PARAM='${local.tunnel_token_param}'",
    "SKILLFORGE_INGRESS_PATH='${local.ingress_path}'",
    "install -d -m 0755 /usr/local/sbin",
    "cat > /usr/local/sbin/skillforge-aws << 'SKILLFORGE_AWS_PY'",
    trimsuffix(file("${path.module}/files/skillforge-aws.py"), "\n"),
    "SKILLFORGE_AWS_PY",
    "cat > /usr/local/sbin/skillforge-ingress << 'SKILLFORGE_INGRESS_SH'",
    trimsuffix(file("${path.module}/files/skillforge-ingress.sh"), "\n"),
    "SKILLFORGE_INGRESS_SH",
    "chmod 0755 /usr/local/sbin/skillforge-aws /usr/local/sbin/skillforge-ingress",
    file("${path.module}/files/user-data.sh"),
  ])
}

resource "aws_instance" "host" {
  ami                  = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type        = var.instance_type
  iam_instance_profile = aws_iam_instance_profile.host.name
  monitoring           = false # basic 5-minute metrics are free; detailed monitoring is not
  user_data            = local.user_data

  # The interface with the Elastic IP and the security group (network.tf), so the address is there from the first
  # boot and a mode change never replaces the instance.
  primary_network_interface {
    network_interface_id = aws_network_interface.host.id
  }

  # Standard, not unlimited (t3's default): when the CPU credits run out the instance slows to its baseline instead
  # of billing surplus credits.
  credit_specification {
    cpu_credits = "standard"
  }

  # IMDSv2 only, and a hop limit of 1: containers on Docker's bridge network can't reach the metadata service, so
  # nothing in the stack can take the instance role's credentials.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "disabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.root_volume_gb
    encrypted             = true # AWS's aws/ebs key: no monthly key fee
    delete_on_termination = true

    tags = { Name = "${var.name}-root" }
  }

  tags = {
    Name = var.name
    # The deploy role may run its document only on instances with this tag (bootstrap.sh).
    skillforge-deploy = "staging"
  }

  lifecycle {
    precondition {
      condition     = length(local.user_data) <= 16384
      error_message = "user_data is over EC2's 16 KB limit."
    }

    # user_data runs on the first boot only, so a change could only stop and start the instance for nothing; a new
    # image is not worth a new instance. To rebuild the host on purpose (its data goes with it, take a backup
    # first): terraform apply -replace=aws_instance.host
    ignore_changes = [ami, user_data]
  }

  # The first boot reads the ingress parameters and pulls through the Elastic IP: both exist before it starts.
  depends_on = [aws_eip.host, aws_ssm_parameter.ingress]
}
