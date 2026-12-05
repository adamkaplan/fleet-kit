"""A directory of small private JSON files: validated names, tolerant bounded reads, atomic 0600 writes.

Consumers: see docs/architecture.md, "The fleetkit package (strangler target)".
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from fleetkit.core import safe_io

_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
MAX_BYTES = 1 << 20


class StateStore:
    def __init__(self, state_dir) -> None:
        self.state_dir = Path(state_dir)

    def path(self, name: str) -> Path:
        if not isinstance(name, str) or not _NAME.match(name) or name in (".", ".."):
            raise ValueError("invalid state name")
        return self.state_dir / name

    def exists(self, name: str) -> bool:
        return self.path(name).is_file()

    def read_json(self, name: str, default: Any = None) -> Any:
        """The parsed file, or `default` when it is missing, unreadable, corrupt or of another JSON type."""
        try:
            value = json.loads(safe_io.read_text(self.path(name), MAX_BYTES))
        except (OSError, ValueError):
            return default
        if default is not None and not isinstance(value, type(default)):
            return default
        return value

    def write_json(self, name: str, obj: Any) -> None:
        target = self.path(name)
        os.makedirs(str(self.state_dir), mode=0o700, exist_ok=True)
        self._keep_corrupt(target)
        safe_io.atomic_write(target, json.dumps(obj, sort_keys=True), 0o600)

    def _keep_corrupt(self, target: Path) -> None:
        """A present but unparseable file is moved to a free `<name>.corrupt[.N]`, never overwritten.

        A present file that cannot be read raises (SafeIOError), so it is not replaced either."""
        if not os.path.lexists(str(target)):
            return
        try:
            json.loads(safe_io.read_text(target, MAX_BYTES))
        except ValueError:
            n, keep = 0, str(target) + ".corrupt"
            while os.path.lexists(keep):
                n += 1
                keep = "%s.corrupt.%d" % (target, n)
            os.replace(str(target), keep)
