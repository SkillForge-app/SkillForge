# Restore staging from a backup in S3

The AWS staging host ([devops/aws/README.md](../aws/README.md)) backs itself up once a day into the private bucket
`skillforge-staging-backups-<account id>` ([Backups](../aws/README.md#backups)). This runbook takes one of those
archives back to the host and restores it with OPS-12's `restore.sh --into-main`
([backup-restore.md](backup-restore.md)), through the host's helper `skillforge-backup`.

## What it means

Use it when staging lost data or the host itself is gone:

- the instance was replaced or lost (`terraform apply -replace=aws_instance.host`, a broken volume);
- a volume was deleted, or a migration or a script damaged the data, and fixing it forward is harder than going
  back to last night's backup.

Not for a container that is merely down: redeploy the running tag instead (Actions → deploy-staging, action = the
tag). A restore loses everything written since the backup. The archives are at most a day old, and the bucket keeps
14 days of them.

Two kinds of restore:

| | Full (A) | Database only (B) |
|---|---|---|
| When | the host is new, or the object store's data is lost or damaged too | only the database is lost or damaged; the buckets are fine |
| Emptied before the restore | the database **and** the object store | the database |
| `restore` options | none | `--db-only --keep-buckets` |
| The takedown ledger | comes back from the backup: takedowns made after the backup are **not** re-applied, so `restore.sh` ends with exit 4 ([why](backup-restore.md#the-ledger-replay)) | the live ledger in the buckets is replayed: exit 0 when it works |

## How to check

**Is there a backup, and from when?** In CloudShell (region eu-north-1):

```bash
B="skillforge-staging-backups-$(aws sts get-caller-identity --query Account --output text)"
aws s3 ls "s3://${B}/daily/"
```

Each name is `staging-<UTC time>-<release tag>.tar.gz`. Pick the last one from **before** the damage. The tag in the
name is the release that ran when it was taken.

**Do the backups run?** Without a shell: Actions → deploy-staging, action = `status`. Its output ends with the
`backup:` lines (the last run, the last upload, a newer error, a WARNING when nothing was uploaded for 26 hours;
[Backups](../aws/README.md#backups)). In a Session Manager shell on the host:

```bash
sudo skillforge-backup status
journalctl -u skillforge-backup -n 30      # the last run ends with "put s3://..."
```

**Can this host restore at all?** `restore.sh` replays the takedown ledger with Backend's code in the API image, and
refuses an image built from a backend before Backend's BE-14 (and #160: see
[the ledger replay](backup-restore.md#the-ledger-replay)). Step 5 below checks that before anything is emptied. If it
refuses, stop: nothing was changed, and the release's backend pin must move first ([escalate](#when-to-escalate)).

## How to fix

Everything on the host runs in a Session Manager shell (README, [Get a shell](../aws/README.md#running-it)).

1. **The host is gone (A only):** rebuild it, then deploy the tag named in the archive. In CloudShell, with the
   exports from the README's step 6: `terraform apply -var-file=staging.tfvars -replace=aws_instance.host`. Wait
   for the first boot (README, step 7), then **Actions → deploy-staging**, action = that tag. The deploy also
   installs `skillforge-backup` and its timer. The restored roles bring their password hashes from the backup, so
   the `\password` step of the README's step 8 is not needed. A host that still runs: go to step 2.

2. **The archive, from CloudShell.** Its sha256, and a download link valid for 15 minutes:

   ```bash
   K="daily/staging-<UTC time>-<tag>.tar.gz"
   aws s3api head-object --bucket "${B}" --key "${K}" --query Metadata    # {"sha256": "...", "release": "<tag>"}
   aws s3 presign "s3://${B}/${K}" --expires-in 900
   ```

   The link is a key to that archive for 15 minutes: paste it only into the host's shell, never into a chat or an
   issue. The host itself can't read the bucket: its role may only put new backups.

3. **Back up what is there now** (a host that still runs; skip on a new host), so the restore can be undone:
   `sudo systemctl start skillforge-backup`, then `journalctl -u skillforge-backup -n 5` shows the archive it put.

4. **Download it on the host**, as `skillforge`:

   ```bash
   sudo -iu skillforge
   mkdir -p ~/skillforge/restore-in && cd ~/skillforge/restore-in
   curl -fsS -o staging-<UTC time>-<tag>.tar.gz '<the presigned link>'
   sha256sum staging-<UTC time>-<tag>.tar.gz     # must equal the metadata's sha256
   ```

5. **Check, changing nothing:** `skillforge-backup restore --check ~/skillforge/restore-in/staging-<...>.tar.gz`. It
   unpacks the archive into `~/skillforge/restore/`, checks its `SHA256SUMS`, and checks that the running release's
   API image has the ledger replay. Go on only when it ends with "check passed".

6. **Empty what the restore fills.** This **deletes staging's current data** (step 3 kept a copy):

   ```bash
   skillforge-backup compose stop web api worker compile-worker
   skillforge-backup compose rm -sf postgres
   docker volume rm skillforge_pgdata
   skillforge-backup compose up -d --wait postgres
   # (A) full restore only: the object store too
   skillforge-backup compose rm -sf objectstore
   docker volume rm skillforge_objectdata
   skillforge-backup compose up -d --wait objectstore
   ```

   `skillforge-backup compose` is `docker compose` with deploy.sh's files, profile and `production.env` for the tag that
   runs. Don't run `objectstore-init`: the restore brings the buckets, their rules and the ledger's policy.

7. **Restore:** `skillforge-backup restore ~/skillforge/restore-in/staging-<...>.tar.gz`, adding
   `--db-only --keep-buckets` for (B). It runs the release's own `restore.sh -p skillforge --into-main`, which checks
   again that the database (and, for A, the buckets) are empty and asks you to type `restore skillforge`. It holds
   deploy.sh's lock, so no deploy runs meanwhile. Its report goes to `~/skillforge/restore/report-<time>/`.

8. **Then, by its exit code:**
   - **0:** restored, and every ledger event is in the database. Redeploy the running tag (Actions → deploy-staging,
     action = the tag): it starts web, api and the workers with staging's settings. Check: sign in with an account
     from before the backup, and download a package.
   - **4:** the data is restored and matches the backup, but the takedown ledger was not replayed from a live copy
     (always the case for A). Keep api and the workers stopped, and follow
     [When the gate stays closed](backup-restore.md#when-the-gate-stays-closed). Opening the registry without the
     later takedowns is Backend's and the moderation owner's decision, not this runbook's. Once it is made, redeploy
     the running tag.
   - **1:** refused or failed; the output says which. A refusal before the prompt changed nothing, but the volumes
     emptied in step 6 are still empty. Fix the cause and run step 7 again, or redeploy the running tag for an empty,
     working staging.

9. **Clean up:** `rm -rf ~/skillforge/restore-in ~/skillforge/restore/staging-*` (the archive holds password hashes).
   Keep the report folder until the incident is closed.

## When to escalate

- **No archive newer than two days**, or the last run failed: backups are not running. DevOps: look at
  `journalctl -u skillforge-backup` before anything else breaks.
- **Step 5 says the API image has no ledger replay:** the release pins a backend from before BE-14. Nothing was
  changed. Backend and DevOps choose a pin with BE-14 and #160 (`devops/release/sources.env`), make a release, deploy
  it, then start again at step 1 or 2.
- **Exit 4:** Backend and whoever owns moderation decide whether the registry may open (step 8).
- **Exit 1 after step 6**, when the cause isn't clear from the output: the DevOps lead, with the report folder.
- A restore never needs a new secret. If Parameter Store's secrets were rotated after the backup, PostgreSQL's
  passwords come back as they were in the backup: set them again as the README's
  [Rotating a secret](../aws/README.md#rotating-a-secret) says.
