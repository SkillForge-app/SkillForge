# The private registry for the release images. GitHub Actions builds and pushes them (devops/aws/build-images.sh),
# so the 2 GiB instance never builds: deploy.sh pulls them (SKILLFORGE_DEPLOY_REGISTRY). Pulls from the same region
# carry no data transfer charge.

resource "aws_ecr_repository" "image" {
  for_each = toset(local.images)

  name                 = each.key
  image_tag_mutability = "IMMUTABLE" # a version's image never changes, like its v* tag
  force_delete         = true        # staging is torn down after about six weeks (README.md)

  image_scanning_configuration {
    scan_on_push = true # basic scanning: free
  }

  encryption_configuration {
    encryption_type = "AES256" # no customer KMS key, no key fee
  }
}

resource "aws_ecr_lifecycle_policy" "image" {
  for_each = aws_ecr_repository.image

  repository = each.value.name
  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Untagged layers left by a failed push"
        selection    = { tagStatus = "untagged", countType = "sinceImagePushed", countUnit = "days", countNumber = 1 }
        action       = { type = "expire" }
      },
      {
        rulePriority = 2
        description  = "Keep the last 5 versions (deploy.sh keeps the current and previous release)"
        selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 5 }
        action       = { type = "expire" }
      },
    ]
  })
}
