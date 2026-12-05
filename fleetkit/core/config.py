"""Settings read once from the environment; the token never appears in a repr or an error.

Consumers: see docs/architecture.md, "The fleetkit package (strangler target)".
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional
from urllib.parse import urlsplit

DEFAULT_STATE_DIR = "~/.local/state/fleet-switchboard"
DEFAULT_TIMEOUT_S = 10.0


class ConfigError(ValueError):
    """A setting is invalid; the message is one line and never holds the token."""


def _url(env: Mapping[str, str], name: str) -> Optional[str]:
    value = (env.get(name) or "").strip()
    if not value:
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        parts.port  # a non-numeric or out-of-range port raises ValueError
    except ValueError:
        raise ConfigError("%s is not a valid URL" % name) from None
    if parts.scheme not in ("http", "https") or not host:
        raise ConfigError("%s must be an http or https URL" % name)
    if "@" in parts.netloc:
        raise ConfigError("%s must not contain credentials" % name)
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise ConfigError("%s must not contain a query or fragment" % name)
    return value


def _timeout(env: Mapping[str, str]) -> float:
    raw = (env.get("FLEET_TIMEOUT_S") or "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError("FLEET_TIMEOUT_S must be a number") from None
    if not 0 < value < float("inf"):
        raise ConfigError("FLEET_TIMEOUT_S must be a positive number")
    return value


@dataclass(frozen=True)
class Settings:
    state_dir: Path
    floor_url: Optional[str] = None
    floor_acp_url: Optional[str] = None
    floor_acp_token: Optional[str] = field(default=None, repr=False)
    timeout_s: float = DEFAULT_TIMEOUT_S

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Settings":
        env = os.environ if env is None else env
        state = (env.get("FLEET_STATE_DIR") or "").strip() or DEFAULT_STATE_DIR
        return cls(
            state_dir=Path(state).expanduser(),
            floor_url=_url(env, "FLOOR_HTTP_URL"),
            floor_acp_url=_url(env, "FLOOR_ACP_URL"),
            floor_acp_token=(env.get("FLOOR_ACP_TOKEN") or None),
            timeout_s=_timeout(env),
        )
