"""Custom exceptions for the Kiosker API."""


class KioskerException(Exception):
    """Base exception for Kiosker API errors."""

class ConnectionError(KioskerException):
    """Exception raised when connection to Kiosker device fails."""

class TimeoutError(ConnectionError):
    """Exception raised when the device doesn't answer within the timeout."""

class AuthenticationError(KioskerException):
    """Exception raised when authentication fails."""

class ForbiddenError(KioskerException):
    """Exception raised when the device doesn't allow the action, eg. because new tabs are turned off."""

class IPAuthenticationError(ForbiddenError):
    """Exception raised when ip-list authentication fails."""

class TLSVerificationError(KioskerException):
    """Exception raised when access is denied."""

class BadRequestError(KioskerException):
    """Exception raised when the request is invalid."""
    
class NotFoundError(KioskerException):
    """Exception raised when the requested object doesn't exist."""

class ConflictError(KioskerException):
    """Exception raised when the operation is blocked, eg. because the setting is managed by MDM or
    too many tabs are open."""

class NotSupportedError(KioskerException):
    """Exception raised when the app version on the device doesn't support the function."""

class PingError(KioskerException):
    """Exception raised when ping fails."""
