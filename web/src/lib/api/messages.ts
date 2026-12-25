/**
 * Wording for the machine-readable codes the backend sends (docs/FOUNDATION-API-REFERENCE.md,
 * Parts I and II). Plain language; no account details are ever
 * revealed here, because the server deliberately does not reveal them either.
 */

const MESSAGES: Record<string, string> = {
  INVALID_CREDENTIALS: "The username or password is not correct.",
  INVALID_OTP: "That code is not correct, or it has expired. Check it, or ask for a new code.",
  INVALID_RECOVERY_TOKEN:
    "This reset link is not valid any more. It may have expired or already been used. Ask for a new one.",
  OTP_COOLDOWN: "A code was sent a moment ago. Please wait before asking for another.",
  RATE_LIMITED: "Too many attempts. Please wait a moment and try again.",
  RATE_LIMITER_UNAVAILABLE: "This service is temporarily unavailable. Please try again shortly.",
  SMS_PROVIDER_NOT_CONFIGURED:
    "Text messages are not set up on this system yet, so a code cannot be sent. Please contact your administrator.",
  EMAIL_PROVIDER_NOT_CONFIGURED:
    "Email is not set up on this system yet, so a code cannot be sent. Please contact your administrator.",
  RECOVERY_PROVIDER_NOT_CONFIGURED:
    "Password recovery is not set up on this system yet. Please contact your administrator.",
  SMS_DELIVERY_FAILED: "We could not send the text message. Please try again shortly.",
  EMAIL_DELIVERY_FAILED: "We could not send the email. Please try again shortly.",
  REAUTHENTICATION_REQUIRED: "For your security, confirm it is you before continuing.",
  REAUTH_CONTACT_UNAVAILABLE:
    "There is no verified email or mobile number on your account for that option.",
  REAUTH_PASSWORD_UNAVAILABLE:
    "Your account has no password. Confirm with a code sent to your email or mobile instead.",
  INVALID_REGISTRATION_INTENT:
    "This registration step has expired or is not valid. Please start again.",
  ORGANIZATION_INACTIVE: "This organization is inactive, so this cannot be done right now.",
  SELF_GRANT_FORBIDDEN: "Support access cannot be authorized by or for the same person.",
  CSRF_INVALID: "The security check failed, so nothing was changed. Reload the page and try again.",
  // SEC-BOT-001 (Cloudflare Turnstile). Nothing was done; the widget refreshes for a new try.
  BOT_CHECK_REQUIRED: "Complete the automated-access check, then submit again.",
  BOT_CHECK_FAILED:
    "The automated-access check did not succeed, so nothing was sent. Complete the check again, then submit.",
  BOT_CHECK_UNAVAILABLE:
    "The automated-access check is temporarily unavailable, so nothing was sent. Please try again shortly.",
  LEGAL_ACCEPTANCE_REQUIRED:
    "Please review and confirm all required legal notices and the Terms of Service before continuing.",
  LEGAL_VERSION_INVALID:
    "A selected legal document version is no longer valid. We have refreshed the current documents; please review and confirm again.",
  LEGAL_VERSION_OUTDATED:
    "A newer version of a legal document was published. Please review the updated document and confirm again.",
  LEGAL_PUBLICATION_PENDING:
    "Registration is temporarily unavailable while required legal documents are pending publication.",
  STRONGER_PROOF_REQUIRED:
    "This needs a stronger check than a text message code. Confirm with your password or an email code.",
  SERVICE_UNAVAILABLE: "This service is temporarily unavailable. Please try again shortly.",
  DELIVERY_UNAVAILABLE: "Messages cannot be sent right now. Please try again shortly.",
  CONTACT_REMOVAL_WOULD_LOCK_OUT:
    "You cannot remove this: it would leave you with no way to sign in or recover your account. Add another first.",
  INVALID_ACTIVATION:
    "This activation link or code is not valid. It may have expired, been withdrawn or already been used. Ask for new instructions.",
  INVITATION_UNAVAILABLE:
    "This invitation cannot be opened. The code may be wrong or expired, or the invitation may have been withdrawn.",
  PASSWORD_MISMATCH: "The two passwords do not match.",
  INVALID_RECOVERY_CASE:
    "This recovery request cannot be completed. It may not be approved yet, or it may have expired or been cancelled.",
  PLATFORM_APPROVAL_REQUIRED: "This case must be approved by Platform Administration.",
  RECOVERY_NOT_PERMITTED: "You cannot act on this recovery case.",
  RECOVERY_SUBJECT_MISMATCH: "That person does not match this recovery case.",
  SEPARATION_OF_DUTIES: "A different person must approve the case from the one who checked identity.",
  SELF_HANDLING: "You cannot handle your own privacy request.",
  SELF_APPROVAL_FORBIDDEN:
    "You cannot approve or reject a request that you submitted. Another authorised person must decide it.",
  // RBAC-FE-001: authorization, governance, delegation and entitlement codes.
  ACCESS_ADMIN_APPOINTMENT_REQUIRED:
    "This action changes protected permission-administration authority and requires an authorized Trust administrator holding access administration rights.",
  ADMINISTRATOR_ROLE:
    "This action affects a protected administrator role and cannot be completed through standard role editing.",
  APPROVAL_AUTHORITY_REQUIRED:
    "Governed approval permissions cannot be delegated as ordinary operational authority. Use an approval delegation tied to an active approval policy rule.",
  DELEGATION_CEILING:
    "You cannot grant or delegate permissions that you do not hold yourself in this scope.",
  GOVERNING_PRINCIPAL:
    "This change affects a governing Principal appointment and requires protected Trust governance authority.",
  MANDATORY_TRUST_POLICY:
    "A School-level action cannot override or weaken a mandatory Trust-level approval policy.",
  REDELEGATION_FORBIDDEN:
    "Onward re-delegation from delegated authority is not permitted. Only independent authority can be delegated.",
  PRINCIPAL_AUTHORITY:
    "The Principal does not hold this permission, so nobody can exercise it on their behalf.",
  RECORD_RESTRICTION_FAIL_CLOSED:
    "A record restriction applies to you, so this School-wide operation is not available.",
  SELF_GRANT: "You cannot change your own record access.",
  RESERVED_GOVERNANCE:
    "Reserved governance permissions cannot be granted, copied, or delegated through this workflow.",
  RESOURCE_RESTRICTION_FAIL_CLOSED:
    "Access was refused because the required resource-level restriction could not be safely verified.",
  SELF_ASSIGNMENT: "You cannot assign a role to yourself.",
  SELF_DELEGATION: "You cannot delegate permissions to yourself.",
  SELF_OVERRIDE: "You cannot grant or restrict your own individual permissions.",
  SELF_RESTRICTION_REVOKE: "You cannot revoke an explicit DENY restriction placed on your own account.",
  SELF_ROLE_WIDENING: "You cannot add permissions to a role that you currently hold yourself.",
  TEMPORARY_AUTHORITY:
    "Temporary authority cannot grant permanent access or extend past your own authority end date.",
  ENTITLEMENT_REQUIRED:
    "This module is not enabled for this institution or school. Contact your platform administrator to review module entitlements.",
  ENTITLEMENT_EXPIRED:
    "This module’s entitlement has expired. Authorized historical read-only access remains available, but new changes are blocked.",
  ENTITLEMENT_TIME_UNVERIFIED:
    "Module entitlement could not be verified because trusted authorization time is currently unavailable.",
  ENTITLEMENT_RESTRICTED:
    "Access to this module is currently restricted by platform governance. This is distinct from normal subscription expiry.",
  SOD_CONFLICT:
    "This change violates a mandatory separation-of-duties rule. Remove the conflicting permission before retrying.",
  CONCURRENT_UPDATE:
    "This record was changed by someone else. Reload the latest version to review it before saving again.",
  CONFLICT:
    "This change conflicts with the current record. Reload the latest version and review before retrying.",
};

export const messageForCode = (code: string | undefined): string | null =>
  (code && MESSAGES[code]) || null;
