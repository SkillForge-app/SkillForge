# FE-24 — Security headers and same-origin API proxy

**Status:** Frontend configuration prepared; Codespaces acceptance verification remains.

## Implemented

- Browser API requests use the same-origin `/api` path; `NEXT_PUBLIC_API_BASE_URL` may be empty.
- Next.js rewrites `/api/*` to the API service. The default target is `http://127.0.0.1:8000`
  during local development; Docker builds set `API_INTERNAL_URL=http://api:8000`.
- Responses set CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, HSTS, and
  Permissions-Policy headers. The development CSP allows the Next.js dev websocket and eval.
- The CSP limits scripts, styles, and network connections to the app origin (with inline script and
  style support required by the current Next.js rendering), blocks objects and framing, and limits
  forms and the base URL to the same origin.

## Codespaces acceptance still required

1. Start the demo with `bash devops/demo/demo.sh`.
2. Confirm the web service is healthy on port 3000 and the page opens through the Codespaces URL.
3. Confirm the security headers appear in the web response.
4. Confirm browser API requests use `/api/...`, succeed through the rewrite, and the API is not
   reachable directly from outside the Codespace.

The actual Codespaces URL is created for each Codespace and is not a fixed staging hostname.
