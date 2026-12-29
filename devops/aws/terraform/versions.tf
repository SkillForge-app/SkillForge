# SkillForge staging on AWS (OPS-04, devops/aws/README.md). Applied by a person from AWS CloudShell; GitHub Actions
# never runs Terraform (its role can only push images and run the deploy document: devops/aws/bootstrap.sh).

terraform {
  # Exact pins. .terraform.lock.hcl holds the provider's checksums for linux_amd64, linux_arm64 (CloudShell) and
  # windows_amd64 / darwin_arm64 (laptops, `validate` only). Releases at least 14 days old when pinned.
  required_version = "= 1.17.3"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.75.0"
    }
  }

  # The bucket is made by bootstrap.sh and named after the account, so it is given at init:
  #   terraform init -backend-config="bucket=skillforge-tfstate-<account id>"
  # use_lockfile: S3's own lock file (no DynamoDB table). The state holds no secret: every secret is a SecureString
  # parameter created outside Terraform (devops/aws/secrets.sh).
  backend "s3" {
    key          = "staging/terraform.tfstate"
    region       = "eu-north-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  # Refuses to touch any other account, whoever is signed in.
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      Project     = "skillforge"
      Environment = "staging"
      ManagedBy   = "terraform"
    }
  }
}
