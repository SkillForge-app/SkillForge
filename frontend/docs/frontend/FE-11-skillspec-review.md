# FE-11 — SkillSpec review and edit

**Status:** AI-01 confirmed frozen on `main`; Backend's current OpenAPI contract is imported and generated API types are available. The editor is not yet connected to those operations.
**Route:** `/skills/[skillId]/review`

## Frontend work completed

- Imported `apps/web/lib/skillspec/schema.json` from the AI-01-clean branch at commit `565ae041`.
- Generated review fields from SkillSpec v0.2 `$defs`, `$ref`s, nested objects, arrays, enums, constraints, and nullable fields.
- Added add/remove controls for repeated objects and JSON Pointer field-level errors/warnings with validator codes.
- Preserved edits in local page state and kept save/compile controls disabled until BE-09 operations are available.

## Contract boundary

The AI team confirms SkillSpec v0.2 is frozen; keep the checked-in schema aligned and do not edit AI examples. Backend confirms `/api/v1/specs/validate`, version creation/listing/comparison, and issue fields `path`, `code`, `message`, and `severity`. Errors block version creation; warnings do not. There is no endpoint to mutate an existing version, so saving edits must create a new version. The imported OpenAPI now provides the paths and request/response shapes; connect the form using generated types and clarify any schema-version behavior not stated by the contract.

AI PR #45 confirms the SkillSpec schema is unchanged and already defines root `sources[]`. Successful design output can include real source metadata when retrieved passages are cited; an empty knowledge index returns an empty array and a `knowledge_unavailable` warning. The schema-driven editor can render the existing array. Decide with AI whether generated source metadata and `knowledge_unavailable` / `knowledge_unused` warnings should be read-only or shown differently from Backend validation issues. Keep design repair codes (`copied_text`, `llm_output_invalid`, `injection-*`) internal; failed design should use the safe `user_message`, not expose those codes.

FE-11 is complete when the frozen AI-01 schema drives the editor, edits persist through BE-09, and live validation errors and warnings render beside the matching fields.
