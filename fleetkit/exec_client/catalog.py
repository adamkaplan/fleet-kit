"""Strict FleetKit role-to-capability catalog loader (`agents/role-catalog.json`).

Fails closed on missing, corrupt, unreadable, duplicate-key, or unknown-field catalogs.
Never falls back to legacy or wider authority.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from fleetkit.exec_client.codec import CodecError, parse_strict_json

_REPO = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG_PATH = _REPO / "agents" / "role-catalog.json"
MAX_CATALOG_BYTES = 256 * 1024
ROLE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

_CATALOG_KEYS = frozenset({"schema", "roles"})
_ROLE_KEYS = frozenset({"client_label", "description", "authority", "proof_requirement", "require_task_output", "default_limits"})
_AUTHORITY_KEYS = frozenset({"effect_class", "repo_access", "landing_policy", "preview_access", "egress_profile", "delegation"})
_AUTHORITY_OPTIONAL_KEYS = frozenset({"github_api_access"})
_AUTHORITY_ALL_KEYS = _AUTHORITY_KEYS | _AUTHORITY_OPTIONAL_KEYS
_DELEGATION_KEYS = frozenset({"allowed", "max_depth", "max_children"})
_DELEGATION_OPTIONAL_KEYS = frozenset({"delegatable_roles"})
_DELEGATION_ALL_KEYS = _DELEGATION_KEYS | _DELEGATION_OPTIONAL_KEYS
_LIMITS_KEYS = frozenset({"timeout_seconds", "max_seats", "max_brief_bytes"})
_EFFECT_ORDER = ("read_only", "artifact_only", "workspace_write", "land_gated")
_REPO_ACCESS_ORDER = ("read", "write")
_LANDING_ORDER = ("none", "verify_only", "branch_gated", "main_gated")
_PREVIEW_ORDER = ("none", "read")
_EGRESS_ORDER = ("read_only", "standard")
_GITHUB_API_ORDER = ("none", "read", "write")
_EFFECT_VALUES = frozenset(_EFFECT_ORDER)
_REPO_ACCESS_VALUES = frozenset(_REPO_ACCESS_ORDER)
_LANDING_VALUES = frozenset(_LANDING_ORDER)
_PREVIEW_VALUES = frozenset(_PREVIEW_ORDER)
_EGRESS_VALUES = frozenset(_EGRESS_ORDER)
_GITHUB_API_VALUES = frozenset(_GITHUB_API_ORDER)
_PROOF_VALUES = frozenset({"turn_evidence", "verify_verdict", "landed_commit"})


def _is_nat(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


class RoleCatalogError(Exception):
    """Raised when the FleetKit role catalog is missing, unreadable, invalid, or lacks a role."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _read_regular_bounded(path: Path, max_bytes: int) -> str:
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(str(path), flags)
    except OSError as err:
        raise RoleCatalogError("catalog_unreadable", f"role catalog unreadable ({type(err).__name__})") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise RoleCatalogError("catalog_unreadable", "role catalog is not a regular file")
        if st.st_size > max_bytes:
            raise RoleCatalogError("catalog_unreadable", "role catalog exceeds maximum byte limit")
        raw = os.read(fd, max_bytes + 1)
    except OSError as err:
        raise RoleCatalogError("catalog_unreadable", f"role catalog read failed ({type(err).__name__})") from None
    finally:
        os.close(fd)
    if len(raw) > max_bytes:
        raise RoleCatalogError("catalog_unreadable", "role catalog exceeds maximum byte limit")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise RoleCatalogError("catalog_corrupt", "role catalog is not valid UTF-8") from None


def _validate_role_entry(name: str, entry: object) -> dict:
    if not isinstance(name, str) or not ROLE_NAME_RE.fullmatch(name):
        raise RoleCatalogError("catalog_corrupt", "invalid role name in role catalog")
    if not isinstance(entry, dict) or set(entry.keys()) != _ROLE_KEYS:
        raise RoleCatalogError("catalog_corrupt", "invalid role entry keys in role catalog")
    if entry.get("client_label") != name:
        raise RoleCatalogError("catalog_corrupt", "role client_label must match role key")
    if not isinstance(entry.get("description"), str) or not entry["description"].strip():
        raise RoleCatalogError("catalog_corrupt", "role description must be non-empty")
    if not isinstance(entry.get("require_task_output"), bool):
        raise RoleCatalogError("catalog_corrupt", "role require_task_output must be boolean")
    auth = entry.get("authority")
    if not isinstance(auth, dict) or not (_AUTHORITY_KEYS <= set(auth.keys()) <= _AUTHORITY_ALL_KEYS):
        raise RoleCatalogError("catalog_corrupt", "invalid authority keys in role catalog")
    if (
        auth.get("effect_class") not in _EFFECT_VALUES
        or auth.get("repo_access") not in _REPO_ACCESS_VALUES
        or auth.get("landing_policy") not in _LANDING_VALUES
        or auth.get("preview_access") not in _PREVIEW_VALUES
        or auth.get("egress_profile") not in _EGRESS_VALUES
        or ("github_api_access" in auth and auth.get("github_api_access") not in _GITHUB_API_VALUES)
        or entry.get("proof_requirement") not in _PROOF_VALUES
    ):
        raise RoleCatalogError("catalog_corrupt", "invalid authority or proof enum value in role catalog")
    deleg = auth.get("delegation")
    if not isinstance(deleg, dict) or not (_DELEGATION_KEYS <= set(deleg.keys()) <= _DELEGATION_ALL_KEYS):
        raise RoleCatalogError("catalog_corrupt", "invalid delegation keys in role catalog")
    if not (isinstance(deleg.get("allowed"), bool) and _is_nat(deleg.get("max_depth")) and _is_nat(deleg.get("max_children"))):
        raise RoleCatalogError("catalog_corrupt", "invalid delegation value types in role catalog")
    delegatable_roles = None
    if "delegatable_roles" in deleg:
        if not deleg["allowed"]:
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles requires delegation.allowed=true")
        raw_dr = deleg["delegatable_roles"]
        if not isinstance(raw_dr, list) or not all(isinstance(r, str) and ROLE_NAME_RE.fullmatch(r) for r in raw_dr):
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles must be a list of valid role names")
        if len(set(raw_dr)) != len(raw_dr):
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles must not contain duplicates")
        if name in raw_dr:
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles must not include self")
        delegatable_roles = list(raw_dr)
    limits = entry.get("default_limits")
    if not isinstance(limits, dict) or set(limits.keys()) != _LIMITS_KEYS:
        raise RoleCatalogError("catalog_corrupt", "invalid default_limits keys in role catalog")
    if not (_is_nat(limits.get("timeout_seconds")) and _is_nat(limits.get("max_seats")) and _is_nat(limits.get("max_brief_bytes"))):
        raise RoleCatalogError("catalog_corrupt", "invalid default_limits value types in role catalog")
    if limits["timeout_seconds"] == 0 or limits["max_seats"] == 0 or limits["max_brief_bytes"] == 0:
        raise RoleCatalogError("catalog_corrupt", "default_limits values must be positive")
    out_auth = {
        "effect_class": auth["effect_class"],
        "repo_access": auth["repo_access"],
        "landing_policy": auth["landing_policy"],
        "preview_access": auth["preview_access"],
        "egress_profile": auth["egress_profile"],
        "delegation": {
            "allowed": deleg["allowed"],
            "max_depth": deleg["max_depth"],
            "max_children": deleg["max_children"],
            **({"delegatable_roles": delegatable_roles} if delegatable_roles is not None else {}),
        },
    }
    if "github_api_access" in auth:
        out_auth["github_api_access"] = auth["github_api_access"]
    return {
        "client_label": name,
        "description": entry["description"],
        "authority": out_auth,
        "proof_requirement": entry["proof_requirement"],
        "require_task_output": entry["require_task_output"],
        "default_limits": {
            "timeout_seconds": limits["timeout_seconds"],
            "max_seats": limits["max_seats"],
            "max_brief_bytes": limits["max_brief_bytes"],
        },
    }


def load_role_catalog(path: str | Path | None = None) -> dict[str, dict]:
    """Load and strictly validate a FleetKit role catalog JSON file."""
    target = Path(path) if path is not None else DEFAULT_CATALOG_PATH
    text = _read_regular_bounded(target, MAX_CATALOG_BYTES)
    try:
        doc = parse_strict_json(text)
    except CodecError as err:
        raise RoleCatalogError("catalog_corrupt", f"role catalog JSON error ({err.code})") from None
    if not isinstance(doc, dict) or set(doc.keys()) != _CATALOG_KEYS:
        raise RoleCatalogError("catalog_corrupt", "role catalog top-level keys invalid")
    if doc.get("schema") != "fleetkit.role_catalog.v1":
        raise RoleCatalogError("invalid_schema_version", "unsupported role catalog schema")
    roles_raw = doc.get("roles")
    if not isinstance(roles_raw, dict) or not roles_raw:
        raise RoleCatalogError("catalog_corrupt", "role catalog roles map must be non-empty")
    roles = {name: _validate_role_entry(name, entry) for name, entry in roles_raw.items()}
    for name, role in roles.items():
        for child_role in role["authority"]["delegation"].get("delegatable_roles") or ():
            if child_role not in roles:
                raise RoleCatalogError("catalog_corrupt", "delegatable_roles references unknown role")
    # Refuse circular delegatable_roles graphs of ANY length (3-color DFS).
    color: dict[str, int] = {}

    def _dfs(node: str) -> None:
        color[node] = 1
        for nxt in roles[node]["authority"]["delegation"].get("delegatable_roles") or ():
            state = color.get(nxt, 0)
            if state == 1:
                raise RoleCatalogError("catalog_corrupt", "circular delegatable_roles cycle in role catalog")
            if state == 0:
                _dfs(nxt)
        color[node] = 2

    for rname in roles:
        if color.get(rname, 0) == 0:
            _dfs(rname)
    return roles


def _max_by_order(values, order: tuple[str, ...]) -> str:
    rank = {v: i for i, v in enumerate(order)}
    return max(values, key=lambda v: rank[v])


def _validate_landing_destinations(landing_destinations) -> list[str]:
    if landing_destinations is None:
        return []
    if not isinstance(landing_destinations, (list, tuple)):
        raise RoleCatalogError("catalog_corrupt", "allowed_landing_destinations must be a list of strings")
    if len(landing_destinations) > 32:
        raise RoleCatalogError("catalog_corrupt", "allowed_landing_destinations exceeds maximum count")
    dests: list[str] = []
    seen: set[str] = set()
    for d in landing_destinations:
        if (
            not isinstance(d, str)
            or not (1 <= len(d) <= 128)
            or ".." in d
            or any(ord(c) < 0x20 or ord(c) == 0x7f or c.isspace() for c in d)
            or d in seen
        ):
            raise RoleCatalogError("catalog_corrupt", "invalid or duplicate entry in allowed_landing_destinations")
        seen.add(d)
        dests.append(d)
    return dests


def compute_child_ceiling(
    role_name: str,
    catalog: dict[str, dict],
    landing_destinations: list[str] | tuple[str, ...] | None = None,
    delegatable_roles_override: list[str] | tuple[str, ...] | None = None,
) -> dict | None:
    """Compute the tightest `child_ceiling` capability object from a delegating role's `delegatable_roles`.

    - Landing is NEVER handed out by default: when `landing_destinations` is empty/omitted, any gated
      landing capability (`land_gated` / `main_gated` / `branch_gated`) is capped to `workspace_write`
      with `landing_policy="none"` and `allowed_landing_destinations=[]`.
    - Only when the launcher explicitly names `landing_destinations` does the ceiling include gated
      landing, and only to those exact destinations.
    - When `delegatable_roles_override` is supplied, it must be a subset of the role's catalog
      `delegatable_roles`; an empty list omits `child_ceiling`.
    - Returns `None` when the role lists no `delegatable_roles` (today's rule applies).
    - Never includes any role name in the returned object.
    """
    role = resolve_role(role_name, catalog=catalog)
    deleg = role["authority"]["delegation"]
    catalog_dr = deleg.get("delegatable_roles")
    dests = _validate_landing_destinations(landing_destinations)
    if delegatable_roles_override is not None:
        if not deleg.get("allowed"):
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles_override requires delegation.allowed=true")
        if not isinstance(delegatable_roles_override, (list, tuple)) or not all(
            isinstance(r, str) and ROLE_NAME_RE.fullmatch(r) for r in delegatable_roles_override
        ):
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles_override must be a list of valid role names")
        if len(set(delegatable_roles_override)) != len(delegatable_roles_override):
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles_override must not contain duplicates")
        allowed_set = set(catalog_dr or ())
        if any(r not in allowed_set for r in delegatable_roles_override):
            raise RoleCatalogError("catalog_corrupt", "delegatable_roles_override widens beyond catalog delegatable_roles")
        dr = list(delegatable_roles_override)
    else:
        dr = list(catalog_dr or ())
    if not dr:
        if dests:
            raise RoleCatalogError("catalog_corrupt", "allowed_landing_destinations requires delegatable roles")
        return None
    if not deleg.get("allowed"):
        raise RoleCatalogError("catalog_corrupt", "delegatable_roles requires delegation.allowed=true")
    child_auths = [resolve_role(child_name, catalog=catalog)["authority"] for child_name in dr]
    raw_effect = _max_by_order((a["effect_class"] for a in child_auths), _EFFECT_ORDER)
    raw_repo = _max_by_order((a["repo_access"] for a in child_auths), _REPO_ACCESS_ORDER)
    raw_landing = _max_by_order((a["landing_policy"] for a in child_auths), _LANDING_ORDER)
    is_gated = raw_landing in ("branch_gated", "main_gated")
    if dests and not is_gated:
        raise RoleCatalogError("catalog_corrupt", "allowed_landing_destinations cannot be set without a gated landing role")
    if is_gated and not dests:
        # Landing is never handed out by default: allow coding work without landing.
        effect_class = "workspace_write" if raw_effect == "land_gated" else raw_effect
        landing_policy = "none"
    else:
        effect_class = raw_effect
        landing_policy = raw_landing
    gh_api = _max_by_order((a.get("github_api_access", "none") for a in child_auths), _GITHUB_API_ORDER)
    return {
        "effect_class": effect_class,
        "repo_access": raw_repo,
        "landing_policy": landing_policy,
        "allowed_landing_destinations": dests,
        "preview_access": _max_by_order((a["preview_access"] for a in child_auths), _PREVIEW_ORDER),
        "egress_profile": _max_by_order((a["egress_profile"] for a in child_auths), _EGRESS_ORDER),
        "github_api_access": gh_api,
    }


def resolve_role(role_name: str, catalog: dict[str, dict] | None = None, path: str | Path | None = None) -> dict:
    """Resolve a FleetKit role by name; fails closed on unknown or invalid role names."""
    if not isinstance(role_name, str) or not ROLE_NAME_RE.fullmatch(role_name):
        raise RoleCatalogError("unknown_role", "invalid role name")
    loaded = load_role_catalog(path) if catalog is None else catalog
    if role_name not in loaded:
        raise RoleCatalogError("unknown_role", "role is not defined in the FleetKit role catalog")
    return loaded[role_name]
