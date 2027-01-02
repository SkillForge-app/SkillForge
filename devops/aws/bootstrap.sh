#!/usr/bin/env bash
# One-time bootstrap for SkillForge staging on AWS (OPS-04, devops/aws/README.md). Run it in AWS CloudShell, in
# eu-north-1, signed in as the admin IAM user (not the root user). It creates three things and nothing else:
#
#   1. the S3 bucket for Terraform's state: skillforge-tfstate-<account id> (versioned, encrypted, private, TLS only)
#   2. the IAM OIDC identity provider for GitHub Actions (token.actions.githubusercontent.com, audience sts.amazonaws.com)
#   3. the IAM role skillforge-staging-deploy, which only a GitHub Actions job of SkillForge-app/SkillForge, run
#      from main in the `staging` environment, can assume (no access keys anywhere)
#
# Everything else (network, instance, registry, settings, the deploy command, the budget) is Terraform's
# (devops/aws/terraform). Safe to re-run: what exists is kept, and the role's trust and permissions are set again.
# It deletes nothing.
#
#   bash devops/aws/bootstrap.sh            create or update
#   bash devops/aws/bootstrap.sh --check    print what exists, change nothing
#
# The role may do only what a staging deploy needs: push the skillforge-* images to ECR, find the staging instance,
# run the SSM document skillforge-staging-deploy on instances tagged skillforge-deploy=staging, and read that
# command's result. And one more document, skillforge-staging-kb-ingest (the kb-ingest workflow: the knowledge-base
# ingest and the crawler's database role, README.md "Knowledge-base ingest"), on the same instances. Those names
# are Terraform's too (terraform/ecr.tf, terraform/ssm.tf, terraform/locals.tf, terraform/instance.tf): change them
# in both places.
#
# The trust names the repository by its immutable IDs (GitHub's subject format for repositories created after
# 15 July 2026) and needs the repository's OIDC subject to include the ref (README.md, "GitHub settings"):
#   repo:SkillForge-app@349914269/SkillForge@1438762792:environment:staging:ref:refs/heads/main
# If GitHub sends another subject, the deploy workflow prints the one it got; then run this again with
# GITHUB_OIDC_SUB='<that subject>' (only after checking it names this repository, `staging` and main).
set -euo pipefail

REGION=eu-north-1
ROLE=skillforge-staging-deploy
DOCUMENT=skillforge-staging-deploy
KB_INGEST_DOCUMENT=skillforge-staging-kb-ingest
HOST_TAG_KEY=skillforge-deploy
HOST_TAG_VALUE=staging
OIDC_HOST=token.actions.githubusercontent.com
SUB="${GITHUB_OIDC_SUB:-repo:SkillForge-app@349914269/SkillForge@1438762792:environment:staging:ref:refs/heads/main}"

CHECK=0
case "${1:-}" in
  "") ;;
  --check) CHECK=1 ;;
  *) echo "usage: bash devops/aws/bootstrap.sh [--check]" >&2; exit 64 ;;
esac

say() { printf 'bootstrap: %s\n' "$*"; }
die() { printf 'bootstrap: ERROR: %s\n' "$*" >&2; exit 1; }

command -v aws > /dev/null || die "no aws CLI: run this in AWS CloudShell"
export AWS_REGION="${REGION}" AWS_DEFAULT_REGION="${REGION}" AWS_PAGER=""

identity="$(aws sts get-caller-identity --query '[Account,Arn]' --output text)" || die "aws sts get-caller-identity failed: are you signed in?"
read -r ACCOUNT CALLER <<< "${identity}"
[[ "${ACCOUNT}" =~ ^[0-9]{12}$ ]] || die "unexpected account id '${ACCOUNT}'"
if [[ "${CALLER}" == *":root" ]] && [ "${SKILLFORGE_ALLOW_ROOT:-0}" != 1 ]; then
  die "signed in as the root user. Sign in as the admin IAM user instead (README.md, step 2)"
fi
case "${SUB}" in
  "repo:SkillForge-app@349914269/SkillForge@1438762792:"*":ref:refs/heads/main" | "repo:SkillForge-app/SkillForge:"*":ref:refs/heads/main") ;;
  *) die "GITHUB_OIDC_SUB '${SUB}' is not SkillForge-app/SkillForge on refs/heads/main" ;;
esac
[[ "${SUB}" == *":environment:staging:"* ]] || die "GITHUB_OIDC_SUB '${SUB}' does not name the staging environment"

BUCKET="skillforge-tfstate-${ACCOUNT}"
PROVIDER_ARN="arn:aws:iam::${ACCOUNT}:oidc-provider/${OIDC_HOST}"
say "account ${ACCOUNT}, region ${REGION}, as ${CALLER}"

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

# ---------------------------------------------------------------- what exists

bucket_state() {
  local err
  if err="$(aws s3api head-bucket --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" 2>&1)"; then
    echo ours
  elif [[ "${err}" == *"404"* || "${err}" == *"Not Found"* ]]; then
    echo missing
  else
    echo "other: ${err}"
  fi
}
provider_exists() { aws iam get-open-id-connect-provider --open-id-connect-provider-arn "${PROVIDER_ARN}" > /dev/null 2>&1; }
role_exists() { aws iam get-role --role-name "${ROLE}" > /dev/null 2>&1; }

if [ "${CHECK}" = 1 ]; then
  say "state bucket ${BUCKET}: $(bucket_state)"
  if provider_exists; then say "OIDC provider: exists"; else say "OIDC provider: missing"; fi
  if role_exists; then
    say "role ${ROLE}: $(aws iam get-role --role-name "${ROLE}" --query Role.Arn --output text)"
    say "trusted subject: $(aws iam get-role --role-name "${ROLE}" --query "Role.AssumeRolePolicyDocument.Statement[0].Condition.StringEquals.\"${OIDC_HOST}:sub\"" --output text)"
  else
    say "role ${ROLE}: missing"
  fi
  exit 0
fi

# ---------------------------------------------------------------- 1. the state bucket

state="$(bucket_state)"
case "${state}" in
  ours) say "state bucket ${BUCKET}: exists" ;;
  missing)
    say "state bucket ${BUCKET}: creating"
    aws s3api create-bucket --bucket "${BUCKET}" --create-bucket-configuration "LocationConstraint=${REGION}" > /dev/null
    aws s3api wait bucket-exists --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}"
    ;;
  *) die "state bucket ${BUCKET}: ${state#other: } (it may belong to another account)" ;;
esac
aws s3api put-public-access-block --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" \
  --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-ownership-controls --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" \
  --ownership-controls 'Rules=[{ObjectOwnership=BucketOwnerEnforced}]'
aws s3api put-bucket-versioning --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" \
  --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" \
  --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'
cat > "${WORK}/lifecycle.json" << 'EOF'
{"Rules": [{"ID": "old-state-versions", "Status": "Enabled", "Filter": {},
            "NoncurrentVersionExpiration": {"NoncurrentDays": 90},
            "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7}}]}
EOF
aws s3api put-bucket-lifecycle-configuration --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" \
  --lifecycle-configuration "file://${WORK}/lifecycle.json"
cat > "${WORK}/bucket-policy.json" << EOF
{"Version": "2012-10-17", "Statement": [{"Sid": "TlsOnly", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
  "Resource": ["arn:aws:s3:::${BUCKET}", "arn:aws:s3:::${BUCKET}/*"],
  "Condition": {"Bool": {"aws:SecureTransport": "false"}}}]}
EOF
aws s3api put-bucket-policy --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" --policy "file://${WORK}/bucket-policy.json"
aws s3api put-bucket-tagging --bucket "${BUCKET}" --expected-bucket-owner "${ACCOUNT}" \
  --tagging 'TagSet=[{Key=Project,Value=skillforge},{Key=Environment,Value=staging},{Key=ManagedBy,Value=bootstrap}]'
say "state bucket ${BUCKET}: private, versioned, SSE-S3, TLS only"

# ---------------------------------------------------------------- 2. the GitHub OIDC provider

if provider_exists; then
  say "OIDC provider ${OIDC_HOST}: exists"
  if ! aws iam get-open-id-connect-provider --open-id-connect-provider-arn "${PROVIDER_ARN}" \
    --query ClientIDList --output text | tr '\t' '\n' | grep -qx sts.amazonaws.com; then
    aws iam add-client-id-to-open-id-connect-provider --open-id-connect-provider-arn "${PROVIDER_ARN}" --client-id sts.amazonaws.com
    say "OIDC provider: audience sts.amazonaws.com added"
  fi
else
  # No thumbprint: IAM checks GitHub's certificate against its own trusted CAs for this provider.
  aws iam create-open-id-connect-provider --url "https://${OIDC_HOST}" --client-id-list sts.amazonaws.com \
    --tags Key=Project,Value=skillforge Key=ManagedBy,Value=bootstrap > /dev/null
  say "OIDC provider ${OIDC_HOST}: created"
fi

# ---------------------------------------------------------------- 3. the deploy role

cat > "${WORK}/trust.json" << EOF
{"Version": "2012-10-17", "Statement": [{
  "Sid": "GitHubStagingOnMain", "Effect": "Allow",
  "Principal": {"Federated": "${PROVIDER_ARN}"},
  "Action": "sts:AssumeRoleWithWebIdentity",
  "Condition": {"StringEquals": {
    "${OIDC_HOST}:aud": "sts.amazonaws.com",
    "${OIDC_HOST}:sub": "${SUB}"}}}]}
EOF
cat > "${WORK}/permissions.json" << EOF
{"Version": "2012-10-17", "Statement": [
  {"Sid": "EcrLogin", "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
  {"Sid": "EcrPushSkillforgeImages", "Effect": "Allow",
   "Action": ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:DescribeImages",
              "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage"],
   "Resource": "arn:aws:ecr:${REGION}:${ACCOUNT}:repository/skillforge-*"},
  {"Sid": "FindStagingInstance", "Effect": "Allow", "Action": "ec2:DescribeInstances", "Resource": "*",
   "Condition": {"StringEquals": {"aws:RequestedRegion": "${REGION}"}}},
  {"Sid": "RunOnlyTheDeployDocuments", "Effect": "Allow", "Action": "ssm:SendCommand",
   "Resource": ["arn:aws:ssm:${REGION}:${ACCOUNT}:document/${DOCUMENT}",
                "arn:aws:ssm:${REGION}:${ACCOUNT}:document/${KB_INGEST_DOCUMENT}"]},
  {"Sid": "OnlyOnTheStagingInstance", "Effect": "Allow", "Action": "ssm:SendCommand",
   "Resource": "arn:aws:ec2:${REGION}:${ACCOUNT}:instance/*",
   "Condition": {"StringEquals": {"ssm:resourceTag/${HOST_TAG_KEY}": "${HOST_TAG_VALUE}"}}},
  {"Sid": "ReadTheCommandResult", "Effect": "Allow", "Action": ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations"],
   "Resource": "*", "Condition": {"StringEquals": {"aws:RequestedRegion": "${REGION}"}}}]}
EOF

if role_exists; then
  aws iam update-assume-role-policy --role-name "${ROLE}" --policy-document "file://${WORK}/trust.json"
  say "role ${ROLE}: trust set again"
else
  aws iam create-role --role-name "${ROLE}" --assume-role-policy-document "file://${WORK}/trust.json" \
    --description "GitHub Actions: SkillForge-app/SkillForge, main, environment staging (devops/aws)" \
    --max-session-duration 3600 \
    --tags Key=Project,Value=skillforge Key=Environment,Value=staging Key=ManagedBy,Value=bootstrap > /dev/null
  say "role ${ROLE}: created"
fi
aws iam put-role-policy --role-name "${ROLE}" --policy-name staging-deploy --policy-document "file://${WORK}/permissions.json"
say "role ${ROLE}: permissions set (ECR push to skillforge-*, SendCommand ${DOCUMENT} and ${KB_INGEST_DOCUMENT} on ${HOST_TAG_KEY}=${HOST_TAG_VALUE})"

ROLE_ARN="$(aws iam get-role --role-name "${ROLE}" --query Role.Arn --output text)"
cat << EOF

Done. Nothing else was created.
  state bucket   ${BUCKET}
  deploy role    ${ROLE_ARN}
  trusted sub    ${SUB}

Next (README.md): the GitHub settings (OIDC subject, staging branch rule, variable AWS_STAGING_ROLE_ARN=${ROLE_ARN}),
then Terraform:  terraform init -backend-config="bucket=${BUCKET}"
EOF
