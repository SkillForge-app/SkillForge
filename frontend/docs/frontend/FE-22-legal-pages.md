# FE-22 â€” Legal pages and cookie consent

**Status:** Legal pages and consent interaction are implemented. The privacy page remains an internal draft and is not approved for publication.

## Frontend work present

- `/terms`, `/privacy`, and `/source-policy` use a shared responsive legal-page layout with cross-links and a route back to the application.
- A consent banner lets the user accept or reject optional cookies and stores the choice in browser storage.
- The privacy page lets the user reopen the consent banner and revise the stored choice.
- If browser storage is unavailable, the banner remains usable for the current page session.
- Metadata is provided for each legal route.

## Privacy facts and qualifications

- The delivery/demo environment is GitHub Codespaces; there is no production environment in the current setup.
- User request text is sent to OpenRouter, which passes it to Anthropic models. Backend stores it in `design_runs.request_text`. No retention period or deletion behavior has been agreed. Backend must decide the retention duration and whether deleting an account or project deletes the associated request text and design runs.
- AI application logs contain timing, cost, and error metadata, not request text.
- DE tables contain public web content. The five analytics events and anonymous `actor_key` are a design only; they are not implemented or tested. The event contract and retention/deletion policy are not approved. Do not describe them as an active collection practice or make a retention promise.
- Raw HTML has a 30-day retention target from upload, with a lifecycle that can reach 35 days. Restoring a file may reset its age. Old document rows have a 90-day target. The cleanup command exists but has no scheduled job, so these are targets rather than guaranteed deletion dates.
- DevOps confirmed Prometheus keeps operational metrics for 8 days or 1 GB, whichever comes first; the metrics contain operational numbers without user data. Telegram alerts contain the alert name, severity, summary, service/role, and runbook link, with no user data or request content. Telegram retains messages under its own policy.
- Web logs are not centrally collected. Docker keeps them on the same machine with rotation at 10 MB Ã— 3 files per service. In Codespaces, logs are removed when the Codespace is deleted.
- Public-page removal scope, requester, response time, and contact channel are still undecided. Do not promise a removal process or publish contact instructions yet.
- Account cookies, account-data retention, and user deletion remain pending Backend confirmation. Do not promise account deletion before the agreed flow exists.

## Confirmations required before publication

| Owner             | Still needed                                                                                                                                                          |
| ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Backend           | Retention duration and deletion behavior for `design_runs.request_text`; account cookies/data and deletion; event actor-key linkage/deletion; project deletion scope. |
| Data Engineering  | Final DE-12 contract, analytics retention/deletion, and an actually scheduled cleanup job before stating deletion dates as guarantees.                                |
| Product / Backend | Owner, scope, contact channel, and response time for requests to remove a public page.                                                                                |

These are review items, not promises to users. Keep the privacy page marked as a draft until the relevant teams confirm both wording and implementation.

