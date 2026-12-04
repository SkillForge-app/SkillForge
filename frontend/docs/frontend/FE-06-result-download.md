# FE-06 — Result and download page v0

**Status:** UI states implemented; compilation and BE-10 download-link integration pending
**Route:** `/skills/jobs/[jobId]/result`  
**Dependencies:** BE-08 job status, BE-10 package/download

## Frontend work completed

- Added pending, failed, and ready result states.
- Pending state never shows a made-up progress percentage or ETA.
- Failed state gives a safe recovery path to start a new request.
- Ready state shows Claude Code and Codex package cards; download stays disabled without a real
  package URL. Preview and install actions stay disabled until those routes exist.
- The route reads the job ID and uses the FE-03 color and responsive tokens.

## Previewing the states

The route defaults to the pending state. For UI review, use `?preview=failed` or `?preview=ready`.
These query values are local presentation previews, not backend status values. The ready preview
clearly identifies itself as sample UI and does not pretend to download a package.

## API boundary and BE-10 download link

BE-10 documents `POST /api/v1/runs/{run_id}/download-link` ([package-builder contract](https://github.com/SkillForge-app/SkillForge/blob/be-10-package-builder/backend/docs/package-builder.md)), returning `package_id`,
`compilation_id`, `download_url`, `checksum`, `size_bytes`, `file_count`, `expires_in`, and
`expires_at`. The frontend will use the returned expiring URL for the download action and display
the package metadata where useful. The existing `GET /api/v1/runs/{run_id}/download` ZIP route
remains available.

The `{run_id}` for this endpoint is a **compilation run ID**, not the Design Run ID used by the
current page route. Full wiring therefore needs the completed Design Run's `project_id` and
`spec_version_id`, a compilation `POST /api/v1/runs` for the selected platform, and the resulting
compilation ID. The route should not request a download link until that compilation is completed.

BE-10 currently notes that object storage is disabled by default and auth/ownership authorization
is pending. Live download-link verification needs a configured storage-enabled integration
environment and a confirmed access-control setup. Keep the download disabled until the frontend
has a real completed compilation ID and receives a valid link. FE-06 is complete when creation,
status, link issuance, and package download work end to end in the agreed environment.
