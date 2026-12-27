# Security group descriptions only take the characters EC2 allows (network.tf, local.sg_description_pattern). An
# apostrophe passed fmt and validate and failed at apply, so CI plans both ingress modes against a mock provider:
# no AWS credentials and no AWS call. The rules' own preconditions fail the plan; the asserts below say which text.
#   terraform -chdir=devops/aws/terraform init -backend=false && terraform -chdir=devops/aws/terraform test

mock_provider "aws" {
  # The mock's random strings are not JSON, and the role and its policy are given these documents.
  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{}"
    }
  }
}

variables {
  account_id    = "123456789012"
  acme_email    = "ci@example.org"
  budget_emails = ["ci@example.org"]
  budget_start  = "2026-12-01_00:00"
  settings      = { APP_ENV = "production", SKILLFORGE_ENV = "production" }
}

run "the_pattern_refuses_an_apostrophe" {
  command = plan

  assert {
    condition     = !can(regex(local.sg_description_pattern, "Let's Encrypt")) && can(regex(local.sg_description_pattern, "LetsEncrypt (HTTP/2), #1: a-b_c [x]"))
    error_message = "sg_description_pattern no longer refuses an apostrophe, or refuses allowed characters."
  }
}

run "sslip" {
  command = plan

  variables {
    ingress_mode = "sslip"
  }

  assert {
    condition     = can(regex(local.sg_description_pattern, aws_security_group.host.description))
    error_message = "The security group's description has a character EC2 refuses: ${aws_security_group.host.description}"
  }

  assert {
    condition     = alltrue([for r in values(aws_vpc_security_group_ingress_rule.host) : can(regex(local.sg_description_pattern, r.description))])
    error_message = "An ingress rule's description has a character EC2 refuses: ${join(" | ", [for r in values(aws_vpc_security_group_ingress_rule.host) : r.description])}"
  }

  assert {
    condition     = alltrue([for r in values(aws_vpc_security_group_egress_rule.host) : can(regex(local.sg_description_pattern, r.description))])
    error_message = "An egress rule's description has a character EC2 refuses: ${join(" | ", [for r in values(aws_vpc_security_group_egress_rule.host) : r.description])}"
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.host) == 1 && length(aws_vpc_security_group_egress_rule.host) == 2
    error_message = "sslip mode: expected 1 ingress and 2 egress rules."
  }
}

run "tunnel" {
  command = plan

  variables {
    ingress_mode          = "tunnel"
    tunnel_web_hostname   = "staging.example.org"
    tunnel_files_hostname = "files-staging.example.org"
  }

  assert {
    condition     = alltrue([for r in values(aws_vpc_security_group_egress_rule.host) : can(regex(local.sg_description_pattern, r.description))])
    error_message = "An egress rule's description has a character EC2 refuses: ${join(" | ", [for r in values(aws_vpc_security_group_egress_rule.host) : r.description])}"
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.host) == 0 && length(aws_vpc_security_group_egress_rule.host) == 4
    error_message = "tunnel mode: expected no ingress and 4 egress rules."
  }
}
