"""Bearer-token authentication for the cloud switchboard: a token table of `name:sha256hex` pairs.

Reused: the digest-then-hmac.compare_digest approach of bin/cloud_hub.py (make_secrets_reviewer); that helper lives in a
bin script the layer rule keeps fleetkit from importing, so the few lines are restated here, once, for this package.
New: hash_token, TokenStore (from_env, authenticate). A token is never logged, never in exception text or a repr.
"""
import hashlib
import hmac
from typing import Iterable, Mapping, Optional, Tuple

ENV_NAME = "FLEET_SWITCHBOARD_TOKENS"
_SCHEME = "bearer"


def hash_token(token: str) -> str:
    """The sha256 hex digest of a token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _parse_pair(pair: str) -> Tuple[str, str]:
    name, sep, digest = pair.partition(":")
    name, digest = name.strip(), digest.strip().lower()
    ok = len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
    if not sep or not name or not ok:
        raise ValueError("malformed %s entry (want name:sha256hex)" % ENV_NAME)
    return name, digest


def _bearer_token(headers: Mapping[str, str]) -> Optional[str]:
    value = None
    for key in headers:
        if str(key).lower() == "authorization":
            value = headers[key]
    if not isinstance(value, str):
        return None
    scheme, _, token = value.strip().partition(" ")
    token = token.strip()
    if scheme.lower() != _SCHEME or not token:
        return None
    return token


class TokenStore(object):
    """Maps token digests to principal names."""

    def __init__(self, entries: Iterable[Tuple[str, str]]) -> None:
        self._entries = [_parse_pair("%s:%s" % (n, d)) for n, d in entries]

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "TokenStore":
        raw = env.get(ENV_NAME, "") or ""
        return cls(_parse_pair(p) for p in raw.split(",") if p.strip())

    def authenticate(self, headers: Mapping[str, str]) -> Optional[str]:
        token = _bearer_token(headers)
        if token is None:
            return None
        digest = hash_token(token).encode("ascii")
        found = None  # type: Optional[str]
        for name, wanted in self._entries:
            if hmac.compare_digest(digest, wanted.encode("utf-8", "replace")):
                found = name
        return found

    def __repr__(self) -> str:
        return "TokenStore(%d entries)" % len(self._entries)

    __str__ = __repr__
