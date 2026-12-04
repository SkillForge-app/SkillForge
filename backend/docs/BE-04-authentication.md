# BE-04: Authentication and OAuth

## Implemented Features

- Email registration and login.
- Argon2 password hashing.
- JWT access tokens.
- GitHub and Google OAuth.
- Verified OAuth email enforcement.
- Persistent OAuth identities.
- User and admin roles.
- Role-based access control.
- Disabled account protection.
- Duplicate account protection.

## API Endpoints

| Method | Endpoint |
|---|---|
| POST | /api/v1/auth/register |
| POST | /api/v1/auth/login |
| GET | /api/v1/auth/me |
| GET | /api/v1/auth/admin/check |
| GET | /api/v1/auth/{provider}/login |
| GET | /api/v1/auth/{provider}/callback |

Supported OAuth providers: github, google.

Protected endpoints require:
Authorization: Bearer <access_token>

## Environment Variables

- JWT_SECRET_KEY
- JWT_ACCESS_TOKEN_EXPIRE_MINUTES (default: 30)
- JWT_ISSUER (default: skillforge)
- JWT_AUDIENCE (default: skillforge-api)
- SESSION_SECRET_KEY
- GITHUB_CLIENT_ID
- GITHUB_CLIENT_SECRET
- GOOGLE_CLIENT_ID
- GOOGLE_CLIENT_SECRET

Secrets must not be committed.

## Local Verification

- Ruff: passed.
- Mypy: 50 source files passed.
- Authentication and security tests: 50 passed.
- Backend suite: 112 passed, 10 skipped.
- Subtests: 2 passed.
- BE-02 and BE-04 migration upgrade/downgrade: passed.
- JWT expiration and admin protection: tested.
- Unverified OAuth emails: rejected in tests.

## Pending Verification

- GitHub Actions full test suite.
- Real GitHub and Google OAuth integration.
- BE-02 dependency approval pending Mohannad's response.
- Final PR review and approval.

Status: locally verified; final acceptance pending.
