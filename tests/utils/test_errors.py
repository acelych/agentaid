import pytest

from agentaid.utils import ConnectionTimeoutError, NetworkError, ProtocolError


pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("error_type", "options", "retryable"),
    [
        pytest.param(ConnectionTimeoutError, {}, True, id="transport-timeout"),
        pytest.param(ProtocolError, {}, False, id="protocol-rejection"),
        pytest.param(ConnectionTimeoutError, {"retryable": False}, False, id="disable-timeout-retry"),
        pytest.param(ProtocolError, {"retryable": True}, True, id="enable-protocol-retry"),
    ],
)
def test_network_error_reports_retryability(error_type, options, retryable):
    error = error_type("send failed", details={"attempt": 1}, **options)

    with pytest.raises(NetworkError) as caught:
        raise error

    assert caught.value is error
    assert caught.value.retryable is retryable
    assert caught.value.details == {"attempt": 1}
