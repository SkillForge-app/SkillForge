# Daily backups of the staging host, off the host (README.md, "Backups"; restore: devops/runbooks/staging-restore.md).
# The host's timer (files/skillforge-backup.sh) runs OPS-12's devops/backup/backup.sh from the running release and puts
# one archive a day under daily/. The host may only PUT there (iam.tf): it can't read, list or delete a backup, and
# writing over one leaves the old version in place. A person reads them from CloudShell.
#
# Private (public access blocked, ACLs off), SSE-S3 (no key fee), versioned, TLS only. Each archive is kept
# backup_retention_days; a version that is replaced or expires is kept as many days again, so an overwrite can't
# destroy a backup before then. At most 2 x backup_retention_days of archives are stored: cents a month.

resource "aws_s3_bucket" "backup" {
  bucket = "${var.name}-backups-${var.account_id}"
  # terraform destroy refuses while it holds backups: empty it first, on purpose (README.md, "Tearing it down").
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "backup" {
  bucket = aws_s3_bucket.backup.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "backup" {
  bucket = aws_s3_bucket.backup.id

  rule {
    object_ownership = "BucketOwnerEnforced" # ACLs off
  }
}

resource "aws_s3_bucket_versioning" "backup" {
  bucket = aws_s3_bucket.backup.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Trivy AWS-0132 (no customer-managed KMS key) is accepted here, on purpose (DevOps, 20 Dec 2026): SSE-S3 with S3's
# own key, like the state bucket (bootstrap.sh) and ECR. A customer key would cost $1 a month, more than the bucket
# itself, and the host role would need kms:GenerateDataKey on it.
#trivy:ignore:AWS-0132
resource "aws_s3_bucket_server_side_encryption_configuration" "backup" {
  bucket = aws_s3_bucket.backup.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "backup" {
  bucket = aws_s3_bucket.backup.id

  rule {
    id     = "keep-${var.backup_retention_days}-days"
    status = "Enabled"
    filter {}

    expiration {
      days = var.backup_retention_days
    }

    noncurrent_version_expiration {
      noncurrent_days = var.backup_retention_days
    }

    # The host uploads in one PUT; an interrupted multipart upload (none expected) is not left behind.
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  # When the last version of a key is gone, its delete marker is removed too.
  rule {
    id     = "expired-delete-markers"
    status = "Enabled"
    filter {}

    expiration {
      expired_object_delete_marker = true
    }
  }

  # Lifecycle rules for noncurrent versions need versioning on first.
  depends_on = [aws_s3_bucket_versioning.backup]
}

data "aws_iam_policy_document" "backup_bucket" {
  statement {
    sid       = "TlsOnly"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.backup.arn, "${aws_s3_bucket.backup.arn}/*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "backup" {
  bucket = aws_s3_bucket.backup.id
  policy = data.aws_iam_policy_document.backup_bucket.json

  # One bucket setting at a time: S3 can refuse two at once (OperationAborted).
  depends_on = [aws_s3_bucket_public_access_block.backup]
}
