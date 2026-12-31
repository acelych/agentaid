"""Structured failures. Messages are for callers, never diagnostic output."""


class AgentAidError(Exception):
    code = 'runtime.failure'
    retryable = False

    def __init__(self, message='', *, details=None, retryable=None):
        super().__init__(message)
        self.code = type(self).code
        self.retryable = type(self).retryable if retryable is None else bool(retryable)
        self.details = dict(details or {})
        self._logged = False


class ConfigError(AgentAidError):
    code = 'config.error'


class InvalidConfigError(ConfigError):
    code = 'config.invalid'


class ValidationError(ConfigError):
    code = 'config.validation'


class SecurityError(AgentAidError):
    code = 'security.error'


class IdentityError(SecurityError):
    code = 'security.identity'


class AuthenticationError(SecurityError):
    code = 'security.authentication'


class PermissionDeniedError(SecurityError):
    code = 'security.permission_denied'


class ApprovalRequiredError(SecurityError):
    code = 'security.approval_required'


class NetworkError(AgentAidError):
    code = 'network.error'


class TransportError(NetworkError):
    code = 'network.transport'
    retryable = True


class ConnectionTimeoutError(TransportError):
    code = 'network.timeout'


class PeerUnreachableError(TransportError):
    code = 'network.peer_unreachable'


class ProtocolError(NetworkError):
    code = 'network.protocol'


class StateError(AgentAidError):
    code = 'state.error'


class ConflictError(StateError):
    code = 'state.conflict'


class NotFoundError(StateError):
    code = 'state.not_found'


class ClosedError(StateError):
    code = 'state.closed'
