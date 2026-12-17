"""Failures callers are expected to handle."""


class ServiceError(Exception):
    """``reason`` is a short, safe classification recorded with a refusal."""

    default_reason = "REFUSED"

    def __init__(self, message: str = "", *, reason: str | None = None):
        super().__init__(message)
        self.reason = reason or self.default_reason


class AccessDenied(ServiceError):
    """The context is missing, of the wrong kind, or not allowed to do this."""

    default_reason = "NOT_PERMITTED"


class NotFound(ServiceError):
    """No such record within the caller's scope.

    Deliberately the same answer for "does not exist" and "belongs to someone else".
    """

    default_reason = "NOT_FOUND_IN_SCOPE"


class InvalidInput(ServiceError):
    default_reason = "INVALID_INPUT"


class Conflict(ServiceError):
    """A duplicate, an overlap, or a disallowed state change."""

    default_reason = "CONFLICT"


class CodedConflict(Conflict):
    """A conflict the caller can act on: ``reason`` is a stable public code (for example
    ``REGISTER_DECISION_REQUIRED``) returned as the error ``code``."""


class LastAdministrator(Conflict):
    """The change would leave an organization or the platform without an administrator."""

    default_reason = "LAST_ADMINISTRATOR"


class ConcurrentUpdate(Conflict):
    """Someone else changed the data first. Reload and try again."""


class TransientConflict(ConcurrentUpdate):
    """Transient database concurrency conflict (1020, 1205, 1213) safe for whole-transaction retry."""


class LegalRequirement(ServiceError):
    """A legal-document requirement was not met. ``reason`` is the public error code:
    ``LEGAL_ACCEPTANCE_REQUIRED``, ``LEGAL_VERSION_INVALID``, ``LEGAL_VERSION_OUTDATED``
    or ``LEGAL_PUBLICATION_PENDING``."""

    default_reason = "LEGAL_ACCEPTANCE_REQUIRED"
