# FE-07 — Account screens

**Status:** Sign-in and sign-up UI implemented; BE-04 confirms JWT auth operations. Browser session integration and OAuth redirect details remain pending
**Routes:** `/auth/sign-in`, `/auth/sign-up`

## Frontend work completed

- Added responsive, Arabic-first sign-in and sign-up screens using the shared theme tokens.
- Added email/password fields, native required/email validation, password visibility control, and
  links between the two account screens.
- Added GitHub and Google OAuth buttons as visibly unavailable until their provider flow is wired.
- Linked the home shell's account area to sign in.

## API boundary

Backend confirms Register, Login, OAuth, and Me operations are available and use JWT authentication.
The proposed browser integration is an HttpOnly Cookie session: logout invalidates the session,
expired sessions return 401, and protected pages redirect to sign-in. The UI is not wired to this
flow yet. Frontend confirms using the existing same-origin `/api` rewrite for browser requests.

The OpenAPI snapshot lists `/api/v1/auth/{provider}/login` and
`/api/v1/auth/{provider}/callback`, but does not specify whether login redirects the browser, how
the callback sets the HttpOnly cookie, or the safe post-login return-path behavior. Backend must
confirm those details before OAuth integration.

FE-07 is complete when those flows use BE-04 and protected pages redirect correctly when the user
is signed out.

## P1-1 sign-in limits and P2-6 account delete

**Routes:** `/account` (linked from the home header once signed in, and from the My Skills header)

- Sign-in and sign-up show the Backend's limits through `lib/api/errors.ts`, in English and Arabic:
  a 429 `rate_limited` names the wait from `Retry-After`, and a 503 `auth_limiter_unavailable` says
  the account service is paused. Other failures keep their earlier text.
- `/account` loads `GET /auth/me` and shows the name, email and join date. A 401 clears the token
  and goes to sign-in.
- "Delete my account" sends `DELETE /auth/me` with `password`, or with `confirm_email` for an
  account that signs in only with GitHub or Google. The user ticks that the delete can't be undone.
  If the Backend answers that the account confirms the other way (`confirmation_mismatch` after a
  password, `password_incorrect` after an email), the form switches the field and says why.
- The page says what is deleted, and that published skills stay in the library marked "author
  deleted". On 204 it clears the token and shows a status panel with a link home.
- 409 `project_busy` and `last_admin`, 429 and 503 each get their own text. `/account` is in the
  robots disallow list.
