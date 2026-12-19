# One VPC with one public subnet and no NAT gateway: the instance reaches the internet through its public IPv4
# address, and nothing reaches it. Ingress is Cloudflare Tunnel (an outbound connection from cloudflared) and
# administration is SSM Session Manager (an outbound connection from the SSM agent), so the security group has no
# inbound rule at all.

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
  description = "SkillForge staging host: no inbound; outbound HTTPS, HTTP (Ubuntu mirrors) and Cloudflare Tunnel"
  vpc_id      = aws_vpc.main.id

  tags = { Name = "${var.name}-host" }
}

# No ingress rule, on purpose. Outbound, only what the host uses. DNS (the VPC resolver), NTP (Amazon Time Sync) and
# the instance metadata service are link-local and not filtered by security groups.
locals {
  egress = {
    https        = { protocol = "tcp", port = 443, why = "SSM, ECR, GitHub, Docker Hub, Docker's apt repo, the LLM API" }
    http         = { protocol = "tcp", port = 80, why = "Ubuntu's package mirrors" }
    tunnel_quic  = { protocol = "udp", port = 7844, why = "Cloudflare Tunnel (QUIC)" }
    tunnel_http2 = { protocol = "tcp", port = 7844, why = "Cloudflare Tunnel (HTTP/2 fallback)" }
  }
}

# Trivy AWS-0104 (egress to any address) is accepted here, on purpose: the destinations (SSM, ECR's S3 storage,
# GitHub, Docker Hub, Ubuntu's mirrors, Cloudflare's tunnel edge, the LLM API) publish no stable address ranges to
# narrow to, and the rules are already limited to these ports. The host has no inbound rule at all.
#trivy:ignore:AWS-0104
resource "aws_vpc_security_group_egress_rule" "host" {
  for_each = local.egress

  security_group_id = aws_security_group.host.id
  description       = each.value.why
  ip_protocol       = each.value.protocol
  from_port         = each.value.port
  to_port           = each.value.port
  cidr_ipv4         = "0.0.0.0/0"
}
