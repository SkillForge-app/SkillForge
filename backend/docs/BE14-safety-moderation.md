# BE-14: Safety Gate and Admin Moderation

## Implemented
- Prequeue request and answer safety screening.
- Persisted safety clearance and screened design continuation.
- Administrative skill takedown.
- Persistent spec and package SHA256 blocklists.
- Moderation audit logging.
- Budget enforcement and screening usage accounting.
- Versioned JSONL moderation ledger.
- Ledger export and idempotent replay.
- PostgreSQL restore-state simulation.
- Updated OpenAPI contracts.

## Verification
- 1053 tests passed.
- 0 failed.
- 6 skipped.
- 12 warnings.
- 2 subtests passed.
- API coverage: 94.00%.
- Compiler coverage: 97.09%.
- Ruff, Mypy and Git diff checks passed.

## Ledger commands

Export:
python -m backend.scripts.moderation_ledger export /secure/ledger.jsonl

Replay:
python -m backend.scripts.moderation_ledger replay /secure/ledger.jsonl

Use the appropriate DATABASE_URL and a trusted ledger.

## Outstanding DevOps dependencies

- Durable external append-only ledger storage.
- Guaranteed external persistence of takedown events.
- Restricted storage permissions.
- Restore runbook with mandatory ledger replay.
- Registry readiness gate until replay succeeds.
- Real backup restore drill.
- Physical object deletion and retention integration.

The local restore simulation is not a real backup restore drill.
Existing signed URLs may remain valid until expiration.
Ledger replay requires valid administrative references.
The ledger export is not itself an external durable store.
Live AI verification and legacy queued-job migration
remain deployment validation requirements.

## External ledger storage integration

- Bucket: skillforge-ledger.
- Key: ledger/<yyyy>/<mm>/<event_id>.json.
- Conditional PutObject with IfNoneMatch=*.
- Ledger event is written before database mutation.
- Storage failure rejects takedown with HTTP 503.
- Backend does not delete physical package objects.

## Deployment requirements

- Verify conditional writes against the deployed object store.
- Reconcile persisted ledger events after database failures.
- Keep registry closed during restore and reconciliation.
- DevOps owns physical package deletion and retention.
- Object Lock remains an OPS-16 dependency.
- Real restore drill remains pending.
- Automated storage tests use mocked object storage.
