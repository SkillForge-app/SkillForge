# A secret leaked

Index: [README.md](README.md). On-call policy: [../oncall.md](../oncall.md). Scanning and who triages:
[../security.md](../security.md). Every secret, where it lives, and rotation: [../secrets.md](../secrets.md).

## What it means
A credential is somewhere it must not be: a commit (on any branch, even a closed PR's), a PR or issue comment, a
log, a screenshot, a chat message, or a file someone shared. Typical signals:
- gitleaks fails the `secret-scan` check;
- GitHub push protection blocks a push, or Security → Secret scanning shows an alert;
- someone just notices it.

**The repository is public, and its history is copied by anyone who cloned or forked it.** Once a secret has
been pushed, treat it as known to everyone: deleting it from Git does not make it safe again.

## How to check
1. **Is it real?** gitleaks also matches placeholders such as `.env.example`'s local values and test sentinels.
   Checked non-secrets are listed in `devops/ci/gitleaksignore`, with the reason. A real one is a live provider
   key, a bot token, or a GitHub token.
2. **Which secret, and whose?**

   | Secret | Lives in | Owner |
   |---|---|---|
   | OpenRouter key (the demo key, or the main one) | Codespaces secret `OPENROUTER_API_KEY`, or a shell variable | DevOps (OPS-17) |
   | Telegram bot token | Codespaces secret `ONCALL_TELEGRAM_BOT_TOKEN`, or a shell variable | DevOps (OPS-10) |
   | A GitHub token (personal access token, `gh` login) | A person's account | That person |
   | Anything else (a provider key in `ai/` or `backend/`) | The secret store or a shell | The owning department |

3. **Where is it, and since when?** The commit, the comment, or the log line, and whether it was pushed. A
   blocked push never reached GitHub, so nothing has leaked.

## How to fix
**Rotate first, then clean up.** In this order:
1. **Revoke or rotate the secret at its provider. This is the step that makes it safe:**
   - **OpenRouter:** delete the key in the OpenRouter dashboard and create a new one with the same small credit
     limit. Update the Codespaces secret. Check the key's usage page for spend you don't recognise.
   - **Telegram bot token:** in @BotFather, `/revoke` for the bot, then update `ONCALL_TELEGRAM_BOT_TOKEN`. Run
     `monitor.sh up` and `monitor.sh test` to prove alerts still arrive.
   - **GitHub token:** delete it in that person's settings (Developer settings → tokens), and check the
     account's security log.
2. **Update every place that uses it.** Codespaces secrets reach a codespace only on start, so restart it.
3. **Remove it from where it is visible.** Edit or delete the comment, or remove it from the file with a new
   commit. **No history rewrite (no force push, no rebase) without the DevOps lead's OK.** The department
   branches block force pushes anyway, and the rotation already made the old value useless.
4. **Close the alert:** Security → Secret scanning → "Revoked". For a gitleaks false positive, add its fingerprint
   to `devops/ci/gitleaksignore` with the reason, in a PR.
5. **Check:** run gitleaks the way CI does on the branch
   (`gitleaks git --log-opts=HEAD --config devops/ci/gitleaks.toml --gitleaks-ignore-path devops/ci/gitleaksignore --redact --no-banner .`).

## When to escalate
- **Always tell the DevOps lead** (`zaid2658a-debug`), and the backup if the lead doesn't answer within 15
  minutes. A real leaked secret is an incident: declare it ([../incidents/README.md](../incidents/README.md)) and
  write a postmortem.
- The secret isn't DevOps': rotate it with its owner (the table above). Never wait on a fix to the code before
  rotating.
- You find spend or messages you can't explain: say so in the incident. The key may have been used.
