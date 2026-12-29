# Remove one URL (takedown request)

Status: **written on 1 December 2026, tested locally with fakes of AI's functions. Never used on real data.** DE-13, question 9 of
[proposals/de-13-user-data.md](proposals/de-13-user-data.md). Decided on 8 December 2026 (Zaid): content removal requests are **in
scope**, come through the GitHub issue template "Content removal request" and are answered within 7 days (`privacy.md`).
**10 December 2026:** the crawler and the re-fetch job now read the deny-list by themselves.

## Use

From `data/`, with `DATABASE_URL` set and AI's package installed ([ai-install.md](ai-install.md)):

Set `SKILLFORGE_DENY_LIST` to the deny-list file, the same for this command and for every crawl; `--deny-list` is then not needed.

```
python -m skillforge_data.takedown "https://site.example/page" --deny-list <file> --audit <file>            # dry run
python -m skillforge_data.takedown "https://site.example/page" --deny-list <file> --audit <file> --apply
```

1. **Dry run first** (the default). It prints counts and writes nothing. `found: false` means no source has this URL: check `http` or
   `https`, `www` and the query string, because each spelling that AI's `normalise_url` keeps apart is a separate URL.
2. If `visible_copies` is not empty, other sources hold a hidden copy of the page, and removing it would make one of them **visible in
   search**. `--apply` then refuses (exit code 2). Remove each copy first (each is its own run), or pass `--accept-copies`.
3. `--apply`. Run it again at any time: it is safe.

## What `--apply` does

| Step | What |
|---|---|
| 1 | adds the sha256 of the canonical URL to the deny-list file |
| 2 | deletes the `sources` row: `documents`, `chunks`, `embeddings` and `source_domains` go by cascade, in one transaction |
| 3 | appends one JSON line to the audit file: time, `remove_url`, the sha256, `found`, and counts. No URL, host, name or e-mail |

**No object is deleted by this command.** The raw and clean objects are left referenced by nothing; `storage.jobs.sweep_orphans` (part of
the daily storage job) deletes them **when they are 24 hours old and the job runs. Nothing schedules that job today**, so run it yourself, from `data/`:
`python -m skillforge_data.daily --storage` (a dry run), then the same with `--apply` ([runbook.md](runbook.md), "Run the jobs").
A raw object that another source also uses (same host, same bytes) stays; it is counted as `raw_shared`.

## The crawler reads the deny-list by itself (10 December 2026)

`Crawler.run()` and the re-fetch job (`run_refetch()`) read the file **once, when they start**: the path is `FetchConfig.deny_list_file`, else
`SKILLFORGE_DENY_LIST`. **Without a readable file they stop with `DenyListError` before anything is written or requested**: no path, no such file, a
line that is not a hash. Where nothing was ever removed, create an empty file. Nothing has to be passed by hand:

```python
config = FetchConfig()                                         # or FetchConfig(deny_list_file=path)
fetcher = HttpFetcher(config)
crawler = Crawler(conn, fetcher, normalise_url, config=config, pipeline_version=version)
```

A denied URL is not requested, gets no source row and counts as `pages_blocked`. The list is a text file, one sha256 per line, read at each
run (a `UrlDenyList` still passed by hand as `denied=` or `url_denied=` is read at each check). It needs no schema.
A fetcher that is not `HttpFetcher` has to offer `use_removed_urls()`, or a redirect to a removed URL is not stopped. There is still no command or
scheduler that builds a crawler. **Where it lives when more than one machine crawls, and its backup, are open (DevOps).** A hash of a URL is not
anonymous: whoever guesses the URL can check it. `FetchConfig.denylist` is a different thing: whole hosts, in the configuration.

## What stays after a removal

- **Other pages** that mention the same person, and copies you did not remove.
- A page that **redirected** to the removed URL before: its content is stored under its own URL. Remove that URL too.
- **`crawl_runs.error`** may hold the URL (or `skill_domain` a name): kept 12 months. This command does not edit it.
- **Logs** written before the removal, and the shell history of the command itself.
- **Backups and a rebuild database**: restoring one brings the page back. Run the command again after a restore. How long backups are kept
  is open (question 8).
- Raw and clean objects until the sweep runs.

## Not tried

- On real data, with S3 storage, or with AI's real `normalise_url` (tests use a fake with the same rules for the cases they cover).
- While a crawl is running: the run read the list when it started, so a URL removed after that **can still be fetched and stored by that run**. Stop
  the crawler first, or run the command again when it has ended.
- `process_document` does **not** check the deny-list: a caller that hands it a page from somewhere else than the crawler can store a
  removed URL again. The GitHub collector does not check it either.
- Database roles: which role may delete is not set up.
