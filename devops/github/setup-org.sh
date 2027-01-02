#!/usr/bin/env bash
# Applies the OPS-01 GitHub settings to SkillForge-app/SkillForge: org defaults, repo settings,
# teams (sends invites), team access, deployment environments (OPS-05), labels and the rulesets.
# Safe to re-run.
#
# Needs: gh logged in as an org owner with scopes repo, admin:org, workflow.
# Usage (Git Bash, from the repo root):
#   devops/github/setup-org.sh --dry-run   # print the changes, run only read-only lookups
#   devops/github/setup-org.sh             # apply
set -euo pipefail

ORG="${ORG:-SkillForge-app}"
REPO="${REPO:-SkillForge}"
HERE="$(cd "$(dirname "$0")" && pwd)"

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

# Teams: "slug|description"
TEAMS=(
  "ai|AI department: SkillSpec, LLM gateway, NLP, retrieval, evaluation"
  "backend|Backend department: API, workers, compilers, CLI"
  "data-engineering|Data Engineering department: crawler, pipelines, knowledge store"
  "frontend|Frontend department: website"
  "devops|DevOps department: repo rules, CI/CD, infrastructure"
)

# Org owners (GitHub role "admin"). Owners may bypass ruleset-main.json on pull requests.
# mmtrabya, the original repo owner (mmtrabya/AgentForge), reviews all departments' work.
OWNERS=(
  "zaid2658a-debug"
  "mmtrabya"
)

# Members: "team user role". Anyone not listed here is removed from the team.
# The lead (zaid2658a-debug) and the reviewer (mmtrabya) are in every team so they can approve any
# department's PRs. As org owners, GitHub always shows them as maintainer, whatever role is set here.
MEMBERS=(
  "ai zaid2658a-debug maintainer"
  "ai engyousefk04-dot member"
  "ai mmtrabya member"
  "backend AbdelrahmanMohamedahmed22 member"
  "backend abdonader061-wq member"
  "backend zaid2658a-debug member"
  "backend mmtrabya member"
  "data-engineering Mo-mgay1 member"
  "data-engineering mohamed-shahba-dev member"
  "data-engineering zaid2658a-debug member"
  "data-engineering mmtrabya member"
  "frontend omark243 member"
  "frontend mohammedhamdy33 member"
  "frontend zaid2658a-debug member"
  "frontend mmtrabya member"
  "devops zaid2658a-debug maintainer"
  "devops engyousefk04-dot member"
  "devops mmtrabya member"
)

# Deployment environments (OPS-05, devops/secrets.md). staging: no rules. production: one of these
# users must approve each deployment, and only the refs below may deploy. The lead, and the on-call
# backup (devops/oncall.md) for when the lead is away. prevent_self_review stays off: with it on, a
# deployment either of them starts would wait for the other one.
PRODUCTION_REVIEWERS=(
  "zaid2658a-debug"
  "engyousefk04-dot"
)
# "name|type". Release tags (OPS-15, devops/release.md) run on refs/tags/v..., not on a branch. Only org
# owners may create them and nobody may move or delete them (ruleset-release-tags-*.json), and
# release.yml refuses a final release whose commit is not on main.
PRODUCTION_REFS=(
  "main|branch"
  "v*|tag"
)

# Labels: "name|color|description"
LABELS=(
  "task|c5def5|One task from the department plans (has a task ID)"
  "contract-change|d93f0b|Changes a shared contract; consumers must review"
  "ai|7057ff|AI department"
  "backend|1d76db|Backend department"
  "data-engineering|fbca04|Data Engineering department"
  "frontend|0e8a16|Frontend department"
  "devops|5319e7|DevOps department"
  "P0|ededed|Phase P0: Foundations"
  "P1|ededed|Phase P1: Walking skeleton"
  "P2|ededed|Phase P2: MVP features"
  "P3|ededed|Phase P3: Hardening and beta"
  "P4|ededed|Phase P4: Production launch"
  "P5|ededed|Phase P5: After launch"
  "dependencies|0366d6|Dependency updates (Dependabot)"
)

# Prints a command, then runs it unless --dry-run.
run() {
  printf '+ %s\n' "$*"
  [ "$DRY_RUN" = 1 ] || "$@"
}

echo "== Org defaults"
run gh api -X PATCH "orgs/$ORG" --silent \
  -f default_repository_permission=read \
  -F members_can_create_repositories=false

# Merge commits only: squashing a long-lived department branch makes the next `git pull origin main` conflict.
echo "== Repo settings"
run gh api -X PATCH "repos/$ORG/$REPO" --silent \
  -F allow_merge_commit=true -F allow_squash_merge=false -F allow_rebase_merge=false \
  -F delete_branch_on_merge=false \
  -f merge_commit_title=PR_TITLE -f merge_commit_message=BLANK \
  -f 'security_and_analysis[secret_scanning][status]=enabled' \
  -f 'security_and_analysis[secret_scanning_push_protection][status]=enabled' \
  -f 'security_and_analysis[dependabot_security_updates][status]=enabled'
run gh api -X PUT "repos/$ORG/$REPO/actions/permissions/workflow" --silent \
  -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false

# Security (OPS-11, devops/security.md): Dependabot alerts and security updates. Code scanning
# runs from .github/workflows/codeql.yml and trivy.yml; CodeQL "default setup" stays off.
echo "== Security"
run gh api -X PUT "repos/$ORG/$REPO/vulnerability-alerts" --silent
run gh api -X PUT "repos/$ORG/$REPO/automated-security-fixes" --silent

# A non-member gets an org invite with the owner role; a pending invite is left as it is.
echo "== Org owners"
for user in "${OWNERS[@]}"; do
  role="$(gh api "orgs/$ORG/memberships/$user" --jq .role 2>/dev/null)" || role=""
  if [ "$role" = "admin" ]; then
    echo "   $user is an owner"
  elif [ -z "$role" ] && gh api "orgs/$ORG/invitations" --jq '.[].login' | grep -qx "$user"; then
    echo "   $user has a pending invite"
  else
    run gh api -X PUT "orgs/$ORG/memberships/$user" --silent -f role=admin
  fi
done

echo "== Teams"
for entry in "${TEAMS[@]}"; do
  team="${entry%%|*}"; desc="${entry#*|}"
  if gh api "orgs/$ORG/teams/$team" --silent 2>/dev/null; then
    echo "   team $team exists"
  else
    run gh api -X POST "orgs/$ORG/teams" --silent -f name="$team" -f privacy=closed -f description="$desc"
  fi
  run gh api -X PUT "orgs/$ORG/teams/$team/repos/$ORG/$REPO" --silent -f permission=push
done

echo "== Team members (non-members get an org invite)"
for entry in "${MEMBERS[@]}"; do
  read -r team user role <<<"$entry"
  run gh api -X PUT "orgs/$ORG/teams/$team/memberships/$user" --silent -f role="$role"
done

# Creating a team makes its creator a maintainer; drop anyone not listed above.
echo "== Remove unlisted team members"
for entry in "${TEAMS[@]}"; do
  team="${entry%%|*}"
  current="$(gh api "orgs/$ORG/teams/$team/members" --jq '.[].login' 2>/dev/null)" || continue
  for user in $current; do
    if ! printf '%s\n' "${MEMBERS[@]}" | grep -qx "$team $user [a-z]*"; then
      run gh api -X DELETE "orgs/$ORG/teams/$team/memberships/$user" --silent
    fi
  done
done

echo "== Environments"
run gh api -X PUT "repos/$ORG/$REPO/environments/staging" --silent
# preview (OPS-08, devops/previews/README.md): the Cloudflare token for Frontend PR previews. No rules:
# PR refs deploy to it. Its two secrets are added by hand.
run gh api -X PUT "repos/$ORG/$REPO/environments/preview" --silent
reviewers=""
for user in "${PRODUCTION_REVIEWERS[@]}"; do
  id="$(gh api "users/$user" --jq .id)"
  reviewers="${reviewers:+$reviewers,}{\"type\":\"User\",\"id\":$id}"
done
production="{\"wait_timer\":0,\"prevent_self_review\":false,\"reviewers\":[$reviewers],"
production="$production\"deployment_branch_policy\":{\"protected_branches\":false,\"custom_branch_policies\":true}}"
printf '+ production environment: %s\n' "$production"
[ "$DRY_RUN" = 1 ] || printf '%s' "$production" \
  | gh api -X PUT "repos/$ORG/$REPO/environments/production" --silent --input -
policies="$(gh api "repos/$ORG/$REPO/environments/production/deployment-branch-policies" \
  --jq '.branch_policies[] | "\(.name)|\(.type)"' 2>/dev/null)" || policies=""
for policy in "${PRODUCTION_REFS[@]}"; do
  IFS='|' read -r name type <<<"$policy"
  if printf '%s\n' "$policies" | grep -qxF "$policy"; then
    echo "   production accepts the $type $name"
  else
    run gh api -X POST "repos/$ORG/$REPO/environments/production/deployment-branch-policies" --silent \
      -f name="$name" -f type="$type"
  fi
done

echo "== Labels"
for entry in "${LABELS[@]}"; do
  IFS='|' read -r name color desc <<<"$entry"
  run gh label create "$name" --repo "$ORG/$REPO" --color "$color" --description "$desc" --force
done

echo "== Rulesets"
# ruleset-main-ci.json has no bypass actors: CI is required for everyone, the owner included.
# The department branches require the check that runs on their PRs (ruleset-<branch>-ci.json): ci-ok, or
# Backend's `test` (Backend has only backend-tests.yml). Org owners may bypass those on PRs. Data-Engineering
# has none yet: its team pushes directly, and a required check would block that.
# Release tags v* (OPS-15): only org owners create them (release-tags-create), and nobody, owners
# included, moves or deletes them (release-tags-immutable, no bypass; disable it on purpose if ever needed).
for file in "$HERE/ruleset-main.json" "$HERE/ruleset-main-ci.json" "$HERE/ruleset-departments.json" \
  "$HERE/ruleset-ai-ci.json" "$HERE/ruleset-backend-ci.json" "$HERE/ruleset-devops-ci.json" \
  "$HERE/ruleset-frontend-ci.json" \
  "$HERE/ruleset-release-tags-create.json" "$HERE/ruleset-release-tags-immutable.json"; do
  name="$(sed -n 's/^  "name": "\(.*\)",$/\1/p' "$file")"
  id="$(gh api "repos/$ORG/$REPO/rulesets" --jq ".[] | select(.name == \"$name\") | .id")"
  if [ -n "$id" ]; then
    run gh api -X PUT "repos/$ORG/$REPO/rulesets/$id" --silent --input "$file"
  else
    run gh api -X POST "repos/$ORG/$REPO/rulesets" --silent --input "$file"
  fi
done

echo "Done."
