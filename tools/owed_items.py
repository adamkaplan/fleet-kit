"""Crash-safe store for undeliverable owed items (Action A).

Shared by `bin/cloud_floor.py` and `bin/fleet-switchboard` so there is one
implementation and zero silent loss:
- Never swallows write errors.
- Never silently treats an unreadable/corrupt file as empty.
- Never overwrites or deletes an unreadable/corrupt file.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

FILE_NAME = "owed-items.json"


class OwedItemsError(RuntimeError):
    """Raised when owed-items.json cannot be read, validated, or written."""


def owed_items_path(state_dir: str | os.PathLike[str]) -> Path:
    return Path(state_dir) / FILE_NAME


def _validate_store(raw: Any, path: Path) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        raise OwedItemsError(f"{path} is not a JSON object")
    out: dict[str, dict[str, Any]] = {}
    for key, rec in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise OwedItemsError(f"{path} has invalid key {key!r}")
        if not isinstance(rec, dict):
            raise OwedItemsError(f"{path} entry {key!r} is not a JSON object")
        post = rec.get("post")
        if not isinstance(post, str) or not post.strip():
            raise OwedItemsError(f"{path} entry {key!r} missing valid post")
        first_failed = rec.get("first_failed_at")
        if isinstance(first_failed, bool) or not isinstance(first_failed, (int, float)) or int(first_failed) < 0:
            raise OwedItemsError(f"{path} entry {key!r} has invalid first_failed_at")
        out[key] = dict(rec)
    return out


def load_strict(state_dir: str | os.PathLike[str]) -> dict[str, dict[str, Any]]:
    """Read owed-items.json strictly. Missing -> {}. Unreadable/corrupt -> raises OwedItemsError."""
    path = owed_items_path(state_dir)
    if not path.exists():
        return {}
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as err:
        raise OwedItemsError(f"{path} could not be read ({err})") from err
    try:
        doc = json.loads(raw_text)
    except ValueError as err:
        raise OwedItemsError(f"{path} is not valid JSON ({err})") from err
    return _validate_store(doc, path)


def _atomic_write_private(path: Path, data: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(f"{path}.{os.getpid()}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp), str(path))
    except Exception as err:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise OwedItemsError(f"failed to write {path} ({err})") from err


def record_owed_item(
    state_dir: str | os.PathLike[str],
    key: str,
    *,
    post: str,
    what: str,
    first_failed_at: int | float,
    repo: str | None = None,
    message: str | None = None,
    dedup_key: str | None = None,
    issue: int | None = None,
    kind: str = "finished_job",
) -> dict[str, Any]:
    """Record or update an owed item, preserving its original first_failed_at.

    Raises OwedItemsError on any read/schema/write failure (never overwrites a
    corrupt file and never silently swallows write errors).
    """
    if not isinstance(key, str) or not key.strip():
        raise OwedItemsError("owed item key must be a non-empty string")
    if not isinstance(post, str) or not post.strip():
        raise OwedItemsError("owed item post must be a non-empty string")
    items = load_strict(state_dir)
    prev = items.get(key)
    since_ts = int(prev["first_failed_at"]) if prev is not None else int(first_failed_at)
    entry: dict[str, Any] = {
        "post": post.strip(),
        "what": str(what or "owed item").strip()[:240],
        "first_failed_at": max(0, since_ts),
        "repo": str(repo).strip() if isinstance(repo, str) and repo.strip() else None,
        "kind": str(kind or "finished_job").strip(),
    }
    if isinstance(message, str) and message:
        entry["message"] = message
    elif prev is not None and isinstance(prev.get("message"), str) and prev["message"]:
        entry["message"] = prev["message"]
    if isinstance(dedup_key, str) and dedup_key.strip():
        entry["dedup_key"] = dedup_key.strip()
    elif prev is not None and isinstance(prev.get("dedup_key"), str) and prev["dedup_key"].strip():
        entry["dedup_key"] = prev["dedup_key"].strip()
    if isinstance(issue, int) and not isinstance(issue, bool):
        entry["issue"] = issue
    elif prev is not None and isinstance(prev.get("issue"), int) and not isinstance(prev.get("issue"), bool):
        entry["issue"] = prev["issue"]
    items[key] = entry
    _atomic_write_private(owed_items_path(state_dir), items)
    return entry


def clear_owed_item(state_dir: str | os.PathLike[str], key: str) -> bool:
    """Remove an owed item once delivered to its post. Raises OwedItemsError on read/write failure."""
    if not isinstance(key, str) or not key.strip():
        return False
    path = owed_items_path(state_dir)
    if not path.exists():
        return False
    items = load_strict(state_dir)
    if key not in items:
        return False
    items.pop(key, None)
    if not items:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as err:
            raise OwedItemsError(f"failed to remove empty {path} ({err})") from err
    else:
        _atomic_write_private(path, items)
    return True
