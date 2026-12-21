"""Errors raised by the findings service. The API maps them to HTTP status codes."""


class FindingServiceError(Exception):
    """Base class."""


class FindingNotFound(FindingServiceError):
    """Unknown id OR not visible to the caller (the two are deliberately indistinguishable)."""


class AccessDenied(FindingServiceError):
    """The caller lacks a permission required for the action."""


class InvalidTransition(FindingServiceError):
    """The requested state change is not allowed from the current state."""


class CaseLocked(FindingServiceError):
    """New findings cannot be added to a locked case."""


class ConcurrentModification(FindingServiceError):
    """Another transaction changed or locked the finding first; retry."""


class ValidationFailure(FindingServiceError):
    """The input is invalid or violates a finding rule."""


class IntegrityFailure(FindingServiceError):
    """Stored content or evidence no longer matches its SHA-256 hash."""
