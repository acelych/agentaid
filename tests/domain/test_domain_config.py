from collections.abc import Mapping
from pathlib import Path

import pytest

from agentaid import DomainConfig
from agentaid.domain import DomainConfig as DomainPackageConfig
from agentaid.utils import InvalidConfigError, ValidationError


pytestmark = pytest.mark.unit


def test_domain_config_exposes_defaults_and_public_fields(tmp_path):
    assert DomainConfig is DomainPackageConfig
    root = tmp_path / "personal"
    config = DomainConfig("personal", root, "localhost:8710")

    config.validate()

    assert config.domain_id == "personal"
    assert config.listen_endpoint == "localhost:8710"
    assert isinstance(config.root_dir, Path)
    assert config.root_dir == root
    assert config.workstations_dir == root / "workstations"
    assert config.memories_dir == root / "memories"
    assert isinstance(config.direct_routes, Mapping)
    assert not config.direct_routes


def test_domain_config_preserves_explicit_paths_and_routes(tmp_path):
    config = DomainConfig(
        domain_id="work",
        root_dir=tmp_path / "work",
        listen_endpoint="127.0.0.1:8711",
        workstations_dir=tmp_path / "desks",
        memories_dir=tmp_path / "archives",
        direct_routes={"build": "builder"},
    )

    config.validate()

    assert config.workstations_dir == tmp_path / "desks"
    assert config.memories_dir == tmp_path / "archives"
    assert config.direct_routes == {"build": "builder"}


def test_empty_domain_id_reports_the_invalid_field(tmp_path):
    config = DomainConfig("", tmp_path, "localhost:8710")

    with pytest.raises(InvalidConfigError) as failure:
        config.validate()

    assert failure.value.details == {"field": "domain_id"}


@pytest.mark.parametrize("port", ["-1", "65536", "not-a-port"])
def test_invalid_port_reports_the_endpoint_field(tmp_path, port):
    config = DomainConfig("work", tmp_path, f"localhost:{port}")

    with pytest.raises(ValidationError) as failure:
        config.validate()

    assert failure.value.details == {"field": "listen_endpoint"}
