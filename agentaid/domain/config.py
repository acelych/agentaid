from collections.abc import Mapping
from pathlib import Path
from re import fullmatch
from types import MappingProxyType

from agentaid.utils import InvalidConfigError, Log, ValidationError


class DomainConfig:
    domain_id: str
    root_dir: Path
    listen_endpoint: str
    workstations_dir: Path
    memories_dir: Path
    direct_routes: Mapping[str, str]

    def __init__(
        self,
        domain_id: str,
        root_dir: Path | str,
        listen_endpoint: str,
        workstations_dir: Path | str | None = None,
        memories_dir: Path | str | None = None,
        direct_routes: Mapping[str, str] = MappingProxyType({}),
    ) -> None:
        self.domain_id = domain_id
        self.listen_endpoint = listen_endpoint
        for field, path in (
            ("root_dir", root_dir),
            ("workstations_dir", workstations_dir),
            ("memories_dir", memories_dir),
        ):
            if path is None and field != "root_dir":
                continue
            if not isinstance(path, (str, Path)) or not str(path).strip() or "\x00" in str(path):
                err = InvalidConfigError("Invalid directory", details={"field": field})
                raise Log.error(err, action="config.validate")

        self.root_dir = Path(root_dir)
        self.workstations_dir = (
            self.root_dir / "workstations" if workstations_dir is None else Path(workstations_dir)
        )
        self.memories_dir = self.root_dir / "memories" if memories_dir is None else Path(memories_dir)
        self.direct_routes = dict(direct_routes) if isinstance(direct_routes, Mapping) else direct_routes

    def validate(self) -> None:
        for field in ("domain_id", "listen_endpoint"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                err = InvalidConfigError("Missing configuration value", details={"field": field})
                raise Log.error(err, action="config.validate")

        for field in ("root_dir", "workstations_dir", "memories_dir"):
            path = getattr(self, field)
            if not isinstance(path, Path) or not str(path).strip() or "\x00" in str(path):
                err = InvalidConfigError("Invalid directory", details={"field": field})
                raise Log.error(err, action="config.validate")

        endpoint = fullmatch(r"[^\s:/?#@]+:([0-9]{1,5})", self.listen_endpoint)
        if endpoint is None or not 1 <= int(endpoint[1]) <= 65535:
            err = ValidationError("Invalid host or port", details={"field": "listen_endpoint"})
            raise Log.error(err, action="config.validate")

        if not isinstance(self.direct_routes, Mapping) or any(
            not isinstance(identifier, str) or not identifier.strip()
            for route in self.direct_routes.items()
            for identifier in route
        ):
            err = ValidationError("Invalid direct route", details={"field": "direct_routes"})
            raise Log.error(err, action="config.validate")
