# FE-07 â€” Account screens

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

