# One VPC with one public subnet and no NAT gateway: the instance reaches the internet through its Elastic IP.
# Administration is SSM Session Manager (an outbound connection from the SSM agent): never SSH.
# Browsers come in one of two ways (var.ingress_mode, README.md "Ingress"):
#   sslip   TCP 443 is open; Caddy on the host serves the web app and the package downloads (the only inbound rule)
#   tunnel  NO inbound rule at all; Cloudflare Tunnel is an outbound connection from cloudflared

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = var.name }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id

  tags = { Name = var.name }
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.subnet_cidr
  availability_zone       = var.availability_zone
  map_public_ip_on_launch = false # the instance asks for its address itself (instance.tf)

  tags = { Name = "${var.name}-public" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "${var.name}-public" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# The VPC's default security group, emptied: nothing uses it, and an unused one should allow nothing.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id

  tags = { Name = "${var.name}-default-unused" }
}

resource "aws_security_group" "host" {
  name        = "${var.name}-host"
  description = "SkillForge staging host: inbound only TCP 443 in sslip mode, none in tunnel mode; outbound HTTPS and HTTP"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "${var.name}-host" }
}

# The instance's network interface, made before the instance so the Elastic IP is on it from the first boot (an
# address swapped in after launch could cut the first boot's downloads). Both modes keep the same address: switching
# mode never touches the instance or its address.
resource "aws_network_interface" "host" {
  subnet_id       = aws_subnet.public.id
  security_groups = [aws_security_group.host.id]
  description     = "${var.name} host"

  tags = { Name = "${var.name}-host" }
}

# The public address: billed as one in-use public IPv4 address, exactly like an auto-assigned one. In sslip mode
# it is also the site's name (<a-b-c-d>.sslip.io); it survives stop and start.
resource "aws_eip" "host" {
  domain            = "vpc"
  network_interface = aws_network_interface.host.id

  tags = { Name = "${var.name}-host" }

  depends_on = [aws_internet_gateway.main]
}

locals {
  # Inbound: sslip mode only, and only TCP 443. Port 80 stays closed: Caddy gets its certificates with ACME's
  # TLS-ALPN-01 challenge, which runs on 443 itself (HTTP-01, the one that needs 80, is turned off in the
  # Caddyfile), and there is no HTTP-to-HTTPS redirect to serve. Tunnel mode: nothing.
  ingress = var.ingress_mode == "sslip" ? {
    https = { protocol = "tcp", port = 443, why = "Caddy: the web app and package downloads over HTTPS, and the CAs TLS-ALPN-01 checks (LetsEncrypt, ZeroSSL)" }
  } : {}

  # Outbound, only what the host uses. DNS (the VPC resolver), NTP (Amazon Time Sync) and the instance metadata
  # service are link-local and not filtered by security groups. 7844 is the tunnel's, in tunnel mode only.
  egress = merge(
    {
      https = { protocol = "tcp", port = 443, why = "SSM, ECR, GitHub, Docker Hub, Docker apt repo, LetsEncrypt, ZeroSSL, the LLM API" }
      http  = { protocol = "tcp", port = 80, why = "Ubuntu package mirrors" }
    },
    var.ingress_mode == "tunnel" ? {
      tunnel_quic  = { protocol = "udp", port = 7844, why = "Cloudflare Tunnel (QUIC)" }
      tunnel_http2 = { protocol = "tcp", port = 7844, why = "Cloudflare Tunnel (HTTP/2 fallback)" }
    } : {},
  )

  # What EC2 accepts in a security group's and a rule's description: these characters, at most 255 of them. No
  # apostrophe: "Let's" fails at apply, after half the network exists. Checked at plan (the preconditions below,
  # and in CI: tests/sg_descriptions.tftest.hcl).
  sg_description_pattern = "^[a-zA-Z0-9. _\\-:/()#,@\\[\\]+=&;{}!$*]{0,255}$"
}

# Trivy AWS-0107 (ingress from any address) is accepted here, on purpose: in sslip mode this is a public website,
# and browsers come from anywhere. Only TCP 443 is open, to Caddy, which serves just the web app and GET/HEAD
# package downloads; the API, PostgreSQL, Redis and the object store's other ports listen on 127.0.0.1 only. In tunnel
# mode this resource is empty. To keep staging private, use tunnel mode with Cloudflare Access.
#trivy:ignore:AWS-0107
resource "aws_vpc_security_group_ingress_rule" "host" {
  for_each = local.ingress

  security_group_id = aws_security_group.host.id
  description       = each.value.why
  ip_protocol       = each.value.protocol
  from_port         = each.value.port
  to_port           = each.value.port
  cidr_ipv4         = "0.0.0.0/0"

  lifecycle {
    precondition {
      condition     = can(regex(local.sg_description_pattern, each.value.why))
      error_message = "This rule's description has a character EC2 refuses (allowed: a-z A-Z 0-9 space . _ - : / ( ) # , @ [ ] + = & ; { } ! $ *), or is over 255."
    }
  }
}

# Trivy AWS-0104 (egress to any address) is accepted here, on purpose: the destinations (SSM, ECR's S3 storage,
# GitHub, Docker Hub, Ubuntu's mirrors, Let's Encrypt, ZeroSSL, Cloudflare's tunnel edge, the LLM API) publish no
# stable address ranges to narrow to, and the rules are already limited to these ports.
#trivy:ignore:AWS-0104
resource "aws_vpc_security_group_egress_rule" "host" {
  for_each = local.egress

  security_group_id = aws_security_group.host.id
  description       = each.value.why
  ip_protocol       = each.value.protocol
  from_port         = each.value.port
  to_port           = each.value.port
  cidr_ipv4         = "0.0.0.0/0"

  lifecycle {
    precondition {
      condition     = can(regex(local.sg_description_pattern, each.value.why))
      error_message = "This rule's description has a character EC2 refuses (allowed: a-z A-Z 0-9 space . _ - : / ( ) # , @ [ ] + = & ; { } ! $ *), or is over 255."
    }
  }
}
