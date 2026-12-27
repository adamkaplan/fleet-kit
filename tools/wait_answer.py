"""Smallest CLI entrypoint to answer a durable `workspec.wait.v1` question (`tools.wait_answer`).

Derives `is_production` strictly from the configured environment (`CW_FLOOR_ENVIRONMENT` / `-stg` URL)
inside `ExecSupervisorRunner.answer_wait` (never defaulting to False).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path


def main(argv: list[str] | None = None, *, exec_transport=None, env: dict | None = None) -> int:
    ap = argparse.ArgumentParser(description="Answer an open workspec.wait.v1 governance question.")
    ap.add_argument("--state-dir", required=True, help="Switchboard state directory holding exec-wait-governance.json")
    ap.add_argument("--wait-id", required=True, help="Target wait_id (wait_<16hex>)")
    ap.add_argument("--disposition", required=True, choices=["retry", "cancel", "reject", "dated_not_now", "clarify"])
    ap.add_argument("--carrier", required=True, choices=["person", "requester"])
    ap.add_argument("--answer-id", default="", help="Optional deterministic answer_id (default generated)")
    ap.add_argument("--wake-at", type=int, default=0, help="New wake_at epoch seconds for dated_not_now")
    ap.add_argument("--simulated", action="store_true", help="Label answer as simulated (staging only)")
    args = ap.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    if str(repo_root / "bin") not in sys.path:
        sys.path.insert(0, str(repo_root / "bin"))

    import cloud_floor

    eff_env = dict(os.environ if env is None else env)
    runner = cloud_floor.ExecSupervisorRunner(args.state_dir, env=eff_env)
    payload = {"wake_at": int(args.wake_at)} if args.disposition == "dated_not_now" else {}
    ans_id = args.answer_id.strip() or f"ans_{uuid.uuid4().hex[:16]}"
    res = runner.answer_wait(
        args.wait_id,
        disposition=args.disposition,
        carrier=args.carrier,
        answer_id=ans_id,
        simulated=bool(args.simulated),
        payload=payload,
        exec_transport=exec_transport,
    )
    print(json.dumps(res, sort_keys=True))
    return 0 if res.get("accepted") else 1


if __name__ == "__main__":
    raise SystemExit(main())
