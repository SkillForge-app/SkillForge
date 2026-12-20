# BE-04 Browser Authentication

Base path: /api/v1/auth

## Browser endpoints

- POST /browser/register: email, password, full_name.
- POST /browser/login: email, password.
- GET /session: restore current user and CSRF token.
- POST /logout: revoke browser session and clear cookie.
- GET /{provider}/login?browser=true: initiate browser OAuth.
- GET /{provider}/callback: complete OAuth and redirect.

Registration requires a password of 12-128 characters
and a full_name of 2-100 characters.

Login and registration accept an optional return_to query
parameter. Invalid destinations fall back to /skills/new.

Browser responses contain user, csrf_token, expires_in
and return_to. They do not expose JWT access tokens.

## Session security

- Same-origin frontend through the /api proxy.
- HttpOnly cookie: skillforge_browser_session.
- Secure cookie except explicit local HTTP development.
- SameSite=Lax, Path=/, host-only cookie.
- Redis-backed session with a fixed 1800-second lifetime.
- GET /session reports remaining session lifetime.
- Login and registration require the configured Origin.
- Cookie-authenticated mutations require X-CSRF-Token.
- Logout requires Origin and X-CSRF-Token.
- Missing or expired sessions return 401.
- Invalid CSRF tokens return 403.
- Redis failures return 503.

## Frontend integration

Use same-origin credentials for browser API requests.
Keep the CSRF token in memory and restore it using GET /session.
Do not store JWT or session cookies in localStorage.

On 401, clear frontend authentication state and redirect
to sign-in with a safe internal return_to destination.

SSE supports browser cookies and revalidates the session
and project access during streaming.

## Existing API clients

Existing /login and /register endpoints continue returning
JWT Bearer credentials. OAuth without browser=true retains
the existing JSON token response.

An explicit Authorization header takes precedence over
browser cookies on shared protected endpoints.

Browser logout does not revoke previously issued JWTs.

## Staging preview origins

Browser registration, login and logout accept the configured
PUBLIC_BASE_URL origin by default.

Staging deployments may additionally configure
PREVIEW_ALLOWED_ORIGIN_REGEX to allow trusted preview origins.

Example (placeholder domain only):

    APP_ENV=staging
    PREVIEW_ALLOWED_ORIGIN_REGEX=^https://pr-[0-9]+-skillforge-web-preview\.trusted-example\.workers\.dev$

Replace the placeholder with the exact trusted deployment domain.
Never use a wildcard covering unrelated workers.dev accounts.

- Preview matching uses fullmatch.
- Only HTTPS preview origins are accepted.
- Missing, duplicate and untrusted origins return 403.
- Invalid regular expressions prevent staging startup.
- Production requires PREVIEW_ALLOWED_ORIGIN_REGEX to be empty.
- Development and test environments do not allow preview origins.
- Existing cookie, CSRF, OAuth and CORS behavior is unchanged.
