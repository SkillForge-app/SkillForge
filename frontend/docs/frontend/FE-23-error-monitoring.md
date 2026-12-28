# FE-23 â€” Frontend error monitoring

**Status:** Frontend monitoring approach agreed with DevOps; staging log verification remains.

## Frontend groundwork

- Route and root error pages display Next.js's opaque `error.digest` when available. It can help correlate a user report with the matching server error without exposing the message or stack trace in the UI.
- The current production build keeps browser source maps disabled. Do not enable `productionBrowserSourceMaps` for a public deployment: Next.js serves generated maps alongside client JavaScript when that option is enabled.
- DevOps confirmed there is no approved Frontend error-tracking provider for this delivery. Do not add Sentry or upload source maps for the demo.
- Use the existing Next.js error boundaries for a clear user-facing message. Server errors go to the Next.js process output, which DevOps collects with the demo stack.
- OPS-10's Prometheus/Grafana/Telegram setup covers Backend and AI. It is not a browser error tracker; Prometheus keeps metrics for 8 days and Telegram alerts include alert names only.

## Demo verification still required

1. Start the Codespaces demo using DevOps' `bash devops/demo/demo.sh` instructions.
2. Trigger a controlled server-rendering error and confirm it appears in the collected server output.
3. Confirm the rendered error page shows only the generic message and opaque digest, never the exception message or stack.

## Safe event boundary

The Frontend does not send browser error events to a third-party provider. Do not add request bodies, query strings, headers, user-entered SkillSpecs, prompts, or account identifiers to any custom server log. The retention period for server error logs still needs confirmation from DevOps.

## Completion check

FE-23 is complete for the demo after a controlled server error is visible in the Codespaces-collected process output and the user-facing error page remains generic. Production monitoring is outside the current delivery scope.

