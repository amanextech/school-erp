# Authentication API security

Activities AUTH-022 to AUTH-025 (`AUTH-BATCH-001`). The machine-readable inventory is `backend/tests/auth_endpoint_inventory.py`; `test_auth_endpoint_inventory.py` fails when a route is missing from it or from this page.

## Sensitive operation matrix (AUTH-023)

Fresh verification means credential proof (sign-in, or reauthentication by password, email code or mobile code) at most 15 minutes old on the database clock. Refusal is `403 REAUTHENTICATION_REQUIRED` with nothing changed.

| Operation | Required proof |
|---|---|
| Add, replace or remove a verified email or mobile | Fresh verification (at request and at code verification); a new contact also needs its own code |
| Change password | Current password, or a `PASSWORD_CHANGE` code to a verified contact, in the request itself |
| End another of your sessions | Fresh verification |
| End your current session, sign out | Session only |
| Platform: operator recovery reset | Platform permission and fresh verification |
| Platform: impose emergency suspension | Session and platform permission only, so containment is never delayed |
| Platform: lift an emergency suspension (`RELEASE`) | Platform permission, independent reviewer and fresh verification |
| Platform: request, decide or execute a recovery case | Platform permission, separation of duties and fresh verification |
| Routine ERP actions | Session and RBAC only |

A step-up refusal on a platform operation is audited as `auth.step_up`.

## Emergency suspension

Imposing a suspension revokes every session, workspace token and pending recovery token of the account. Lifting it (review or recovery case) does the same again, so nothing issued earlier works; the user signs in afresh. This replaces the earlier `PLAT-034` behaviour.

## Mobile numbers (AUTH-022, approved 24 December 2026)

A mobile code proves possession of a number, not continuity of ownership. No reassignment or SIM-change signal is available.

- SMS codes and SMS recovery are off in `production` and `staging` (`mobile_otp_enabled`, not configurable).
- For an account with a verified email or a password: an SMS sign-in is not fresh verification, and SMS cannot reauthenticate or change the password (`403 STRONGER_PROOF_REQUIRED`).
- Recovery uses the channel asked for or nothing; SMS password recovery is not sent to any account, because number continuity cannot be shown.
- A number is never transferred or merged; removed numbers stop working.

**Before SMS may be enabled for existing accounts** (`AUTH-033`, `AUTH-034`, `AUTH-036`): a rule for SMS sign-in to accounts that have only a number, or also a password (today it is possession alone); independent acceptance of assisted recovery for accounts whose only contact is a number; a provider with, or an accepted substitute for, reassignment signals; independent acceptance.

## Contact conflicts

Linking a contact sends a code whether or not another account holds it. `409` with a generic message is returned only after the right code is given, and the code is then spent.

## Verification code purposes

`REGISTRATION` (bound to the registration intent), `LOGIN` (to the account), `REAUTH` and `PASSWORD_CHANGE` (to the account and the requesting session), and contact linking (its own table, bound to account and new contact). A code works only for its own purpose.

## Request rules (AUTH-025)

- Body limit 16 KiB on `/auth` and `/invitations` (`413 PAYLOAD_TOO_LARGE`); JSON only (`415 UNSUPPORTED_MEDIA_TYPE`); unknown fields rejected.
- No CORS headers are served: browsers reach the API same-origin only.
- CSRF: session requests need `X-CSRF-Token`; public sign-in and registration need the pre-authentication pair. Exceptions: `callback` (provider state and nonce), `username-availability` (read only), `invitations/check` (read only; session CSRF applies when a cookie is sent). A request marked `Sec-Fetch-Site: cross-site` is refused (`403 CROSS_SITE_REQUEST`) as an added layer.

## Endpoint inventory

| Endpoint | Access | CSRF | Turnstile | Rate limit | Input | Sensitive |
|---|---|---|---|---|---|---|
| `GET /auth/login` | PUBLIC | NONE | NONE | - | - | NONE |
| `POST /auth/callback` | PUBLIC | PROVIDER | NONE | - | AuthCallbackIn | SIGN_IN |
| `GET /auth/login/csrf` | PUBLIC | NONE | NONE | - | - | NONE |
| `POST /auth/login/password` | PUBLIC | PRE_AUTH | LOGIN | login_failure, login_target | PasswordLoginIn | SIGN_IN |
| `POST /auth/login/username` | PUBLIC | PRE_AUTH | LOGIN | login_failure, login_target | UsernameLoginIn | SIGN_IN |
| `POST /auth/login/mobile/otp` | PUBLIC | PRE_AUTH | LOGIN | mobile_otp_issue | MobileLoginOtpIn | CODE_DELIVERY |
| `POST /auth/login/mobile/verify` | PUBLIC | PRE_AUTH | NONE | mobile_otp_verify, login_failure, login_target | MobileLoginVerifyIn | SIGN_IN |
| `POST /auth/login/email/otp` | PUBLIC | PRE_AUTH | LOGIN | email_otp_issue | EmailLoginOtpIn | CODE_DELIVERY |
| `POST /auth/login/email/verify` | PUBLIC | PRE_AUTH | NONE | email_otp_verify, login_failure, login_target | EmailLoginVerifyIn | SIGN_IN |
| `POST /auth/username-availability` | PUBLIC | NONE | NONE | username_availability | UsernameAvailabilityIn | NONE |
| `POST /auth/register/username` | PUBLIC | PRE_AUTH | REGISTER | username_register | UsernameRegisterIn | ACCOUNT_CREATION |
| `POST /auth/register/mobile` | PUBLIC | PRE_AUTH | NONE | mobile_register | MobileRegisterIn | NONE |
| `POST /auth/register/mobile/otp` | PUBLIC | PRE_AUTH | REGISTER | mobile_otp_issue | MobileRegisterOtpIn | CODE_DELIVERY |
| `POST /auth/register/mobile/verify` | PUBLIC | PRE_AUTH | NONE | mobile_otp_verify | MobileRegisterVerifyIn | ACCOUNT_CREATION |
| `POST /auth/register/email` | PUBLIC | PRE_AUTH | NONE | email_register | EmailRegisterIn | NONE |
| `POST /auth/register/email/otp` | PUBLIC | PRE_AUTH | REGISTER | email_otp_issue | EmailRegisterOtpIn | CODE_DELIVERY |
| `POST /auth/register/email/verify` | PUBLIC | PRE_AUTH | NONE | email_otp_verify | EmailRegisterVerifyIn | ACCOUNT_CREATION |
| `POST /auth/password/forgot` | PUBLIC | PRE_AUTH | PASSWORD_RECOVERY | password_forgot | PasswordForgotIn | RECOVERY |
| `POST /auth/password/reset` | PUBLIC | PRE_AUTH | NONE | password_reset | PasswordResetIn | RECOVERY |
| `POST /auth/activation/start` | PUBLIC | PRE_AUTH | REGISTER | password_forgot | ActivationStartIn | CODE_DELIVERY |
| `POST /auth/activation/complete` | PUBLIC | PRE_AUTH | NONE | password_reset | ActivationCompleteIn | ACCOUNT_CREATION |
| `POST /auth/password/recovery/verify` | PUBLIC | PRE_AUTH | NONE | password_reset | RecoveryCodeVerifyIn | RECOVERY |
| `POST /auth/recovery/assisted/request` | PUBLIC | PRE_AUTH | PASSWORD_RECOVERY | password_forgot | AssistedRecoveryRequestIn | RECOVERY |
| `POST /auth/recovery/assisted/complete` | PUBLIC | PRE_AUTH | NONE | password_reset | AssistedRecoveryCompleteIn | RECOVERY |
| `POST /auth/recovery/assisted/discard` | PUBLIC | PRE_AUTH | NONE | password_reset | - | RECOVERY |
| `GET /auth/recovery/assisted/current` | PUBLIC | NONE | NONE | - | - | NONE |
| `GET /auth/capabilities` | PUBLIC | NONE | NONE | - | - | NONE |
| `GET /auth/session` | SESSION | NONE | NONE | - | - | NONE |
| `GET /auth/csrf` | SESSION | NONE | NONE | - | - | NONE |
| `GET /auth/me` | SESSION | NONE | NONE | - | - | NONE |
| `GET /auth/workspaces` | SESSION | NONE | NONE | - | - | NONE |
| `POST /auth/workspaces/select` | SESSION | SESSION | NONE | - | SelectWorkspaceIn | NONE |
| `POST /auth/logout` | SESSION | SESSION | NONE | - | - | SESSION_END |
| `GET /auth/contacts` | SESSION | NONE | NONE | - | - | NONE |
| `POST /auth/contacts/email/link` | SESSION | SESSION | NONE | contact_link | ContactLinkEmailIn | STEP_UP contact add/replace |
| `POST /auth/contacts/email/verify` | SESSION | SESSION | NONE | - | ContactLinkEmailVerifyIn | STEP_UP contact add/replace |
| `POST /auth/contacts/mobile/link` | SESSION | SESSION | NONE | contact_link | ContactLinkMobileIn | STEP_UP contact add/replace |
| `POST /auth/contacts/mobile/verify` | SESSION | SESSION | NONE | - | ContactLinkMobileVerifyIn | STEP_UP contact add/replace |
| `POST /auth/contacts/email/remove` | SESSION | SESSION | NONE | contact_link | - | STEP_UP contact removal |
| `POST /auth/contacts/mobile/remove` | SESSION | SESSION | NONE | contact_link | - | STEP_UP contact removal |
| `POST /auth/reauthenticate/otp` | SESSION | SESSION | NONE | contact_link | ReauthOtpIn | CODE_DELIVERY |
| `POST /auth/reauthenticate` | SESSION | SESSION | NONE | credential_ip, credential_account | ReauthenticateIn | STEP_UP proof |
| `POST /auth/password/change/otp` | SESSION | SESSION | NONE | contact_link | ReauthOtpIn | CODE_DELIVERY |
| `POST /auth/password/change` | SESSION | SESSION | NONE | credential_ip, credential_account | PasswordChangeIn | Password change (current password or dedicated code) |
| `GET /auth/sessions` | SESSION | NONE | NONE | - | - | NONE |
| `POST /auth/sessions/{session_id}/revoke` | SESSION | SESSION | NONE | - | - | STEP_UP for another session |
| `PATCH /auth/me/profile` | SESSION | SESSION | NONE | - | ProfileNameIn | NONE |
| `POST /invitations/check` | PUBLIC | SESSION_IF_COOKIE | NONE | invitation_check | InvitationTokenIn | NONE |
| `GET /invitations/mine` | SESSION | NONE | NONE | - | - | NONE |
| `POST /invitations/{invitation_id}/mobile-code` | SESSION | SESSION | NONE | contact_link | InvitationAcceptMineIn | MEMBERSHIP |
| `POST /invitations/{invitation_id}/accept` | SESSION | SESSION | NONE | - | - | MEMBERSHIP |
| `POST /invitations/accept` | SESSION | SESSION | NONE | - | InvitationTokenIn | MEMBERSHIP |
